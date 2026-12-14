"""
用户端菜品接口（API 路由）
==========================

提供：
    GET /api/v1/dishes   菜品列表（仅返回已上架菜品）

说明：
    菜品列表允许未登录访问（浏览菜单不强制登录），
    因此不挂鉴权依赖。若后续要求必须登录才能看菜，加 Depends(get_current_user) 即可。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.crud import dish as crud_dish
from app.schemas.dish import DishOut

router = APIRouter(prefix="/dishes", tags=["用户端-菜品"])


@router.get("", response_model=list[DishOut], summary="菜品列表")
async def list_dishes(db: AsyncSession = Depends(get_db)) -> list[DishOut]:
    """
    获取全部已上架菜品，按上架时间倒序。

    用户端 App 收到 MQTT 的 dish/update 消息后会重新调用本接口刷新列表。

    Args:
        db: 数据库会话

    Returns:
        list[DishOut]: 已上架菜品列表
    """
    return await crud_dish.list_dishes(db, only_active=True)
