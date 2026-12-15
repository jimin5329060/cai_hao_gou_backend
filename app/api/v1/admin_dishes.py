"""
管理端菜品接口（API 路由）
==========================

提供（均需管理员权限）：
    GET    /api/v1/admin/dishes            菜品列表（含已下架）
    POST   /api/v1/admin/dishes            上架菜品
    PATCH  /api/v1/admin/dishes/{id}/status 上架/下架（含重新上架）
    PUT    /api/v1/admin/dishes/{id}       编辑菜品
    DELETE /api/v1/admin/dishes/{id}       下架菜品（逻辑下架）
    POST   /api/v1/admin/dishes/upload     上传菜品图片，返回图片 URL

说明：
    上架/编辑/下架成功后都会调用 MQTT 通知，让已订阅的 App 刷新菜品列表。
    通知在 MQTT 未启用时会被安全跳过，不影响接口本身。
"""

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.mqtt import notify_dish
from app.core.security import get_current_admin
from app.core.storage import upload_image
from app.crud import dish as crud_dish
from app.schemas.dish import DishCreate, DishOut, DishStatusUpdate, DishUpdate

# 日志器：用于记录上传失败等异常
import logging

logger = logging.getLogger(__name__)

# 整个路由挂管理员鉴权依赖：未登录或非管理员直接 401/403
router = APIRouter(
    prefix="/admin/dishes",
    tags=["管理端-菜品1"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=list[DishOut], summary="菜品列表（管理端）")
async def list_dishes(db: AsyncSession = Depends(get_db)) -> list[DishOut]:
    """
    获取全部菜品（含已下架），按上架时间倒序。

    管理端需要看到已下架的菜品以便核对与管理，
    这里复用 CRUD 的 list_dishes(only_active=False) 返回全部记录。

    Args:
        db: 数据库会话

    Returns:
        list[DishOut]: 全部菜品列表
    """
    return await crud_dish.list_dishes(db, only_active=False)


@router.post("", response_model=DishOut, status_code=status.HTTP_201_CREATED, summary="上架菜品")
async def create_dish(payload: DishCreate, db: AsyncSession = Depends(get_db)) -> DishOut:
    """
    上架一个新菜品。

    Args:
        payload: 菜品信息
        db: 数据库会话

    Returns:
        DishOut: 新建的菜品
    """
    dish = await crud_dish.create_dish(db, payload)
    # 落库成功后再发通知（确保数据已持久化）
    await notify_dish("published", dish.id)
    return dish


@router.put("/{dish_id}", response_model=DishOut, summary="编辑菜品")
async def update_dish(
    dish_id: int, payload: DishUpdate, db: AsyncSession = Depends(get_db)
) -> DishOut:
    """
    编辑菜品信息（只更新传入的字段）。

    Args:
        dish_id: 菜品 id
        payload: 需要修改的字段
        db: 数据库会话

    Returns:
        DishOut: 更新后的菜品

    Raises:
        HTTPException: 404 菜品不存在
    """
    dish = await crud_dish.get_dish(db, dish_id)
    if dish is None:
        raise HTTPException(status_code=404, detail="菜品不存在")

    dish = await crud_dish.update_dish(db, dish, payload)
    await notify_dish("updated", dish.id)
    return dish


@router.delete("/{dish_id}", response_model=DishOut, summary="下架菜品")
async def remove_dish(dish_id: int, db: AsyncSession = Depends(get_db)) -> DishOut:
    """
    下架菜品（逻辑下架：is_active 置 False，不删除数据）。

    Args:
        dish_id: 菜品 id
        db: 数据库会话

    Returns:
        DishOut: 下架后的菜品

    Raises:
        HTTPException: 404 菜品不存在
    """
    dish = await crud_dish.get_dish(db, dish_id)
    if dish is None:
        raise HTTPException(status_code=404, detail="菜品不存在")

    dish = await crud_dish.set_active(db, dish, False)
    await notify_dish("removed", dish.id)
    return dish


@router.post("/upload", summary="上传菜品图片")
async def upload_dish_image(file: UploadFile = File(...)) -> dict[str, str]:
    """
    接收上传的图片文件，存入对象存储，返回可访问的 URL。

    调用方（管理端）拿到 url 后，再把它作为菜品 image 字段提交。

    Args:
        file: 上传的图片文件（multipart/form-data）

    Returns:
        dict: {"url": 图片访问地址}

    Raises:
        HTTPException: 400 文件为空或类型不是图片
    """
    # 校验：必须是图片类型
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="只允许上传图片文件")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")

    # 从原始文件名中提取后缀（如 .png），没有则默认 .jpg
    suffix = ".jpg"
    if file.filename and "." in file.filename:
        suffix = "." + file.filename.rsplit(".", 1)[-1].lower()

    # 上传到对象存储；失败时给出明确错误（而不是笼统的 500），
    # 方便排查是地址、密钥还是桶权限的问题。
    try:
        url = upload_image(data, content_type=file.content_type, suffix=suffix)
    except Exception as exc:  # noqa: BLE001  存储层异常统一转成 502
        logger.exception("图片上传失败")
        raise HTTPException(
            status_code=502,
            detail="图片上传失败，请检查对象存储配置（地址/密钥/存储桶）",
        ) from exc

    return {"url": url}


@router.patch("/{dish_id}/status", response_model=DishOut, summary="上架/下架菜品")
async def update_dish_status(
    dish_id: int, payload: DishStatusUpdate, db: AsyncSession = Depends(get_db)
) -> DishOut:
    """
    修改菜品上下架状态（支持下架后重新上架）。

    上架时发布 published 通知、下架时发布 removed 通知，
    便于已订阅的 App 刷新菜品列表；MQTT 未启用时通知会被安全跳过。

    Args:
        dish_id: 菜品 id
        payload: 目标状态（is_active=True 上架 / False 下架）
        db: 数据库会话

    Returns:
        DishOut: 更新后的菜品

    Raises:
        HTTPException: 404 菜品不存在
    """
    dish = await crud_dish.get_dish(db, dish_id)
    if dish is None:
        raise HTTPException(status_code=404, detail="菜品不存在")

    dish = await crud_dish.set_active(db, dish, payload.is_active)
    # 上架（含重新上架）视为 published，下架视为 removed
    await notify_dish("published" if payload.is_active else "removed", dish.id)
    return dish
