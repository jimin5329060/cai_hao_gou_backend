"""
菜品数据访问层（CRUD）
======================

封装对 Dish 表的查询与写入，业务/接口层只调用这里的函数。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dish import Dish
from app.schemas.dish import DishCreate, DishUpdate

# 「斤」的固定换算：1 斤 = 500 克（中国大陆市斤标准）
JIN_UNIT = "斤"
JIN_WEIGHT_G = 500


def _normalize_weight_g(unit: str, weight_g: int | None) -> int | None:
    """
    按售卖单位规范化每单位净含量（克）。

    业务规则：
        - 单位为「斤」时固定返回 500，因为 1 斤恒等于 500 克，
          不允许出现「1 斤 = 300 克」这类自相矛盾的数据；
        - 其他单位（份/盒/袋/把/个/瓶/箱等）按传入值保存，
          None 表示未填写克重，App 端不展示克重信息。

    Args:
        unit: 售卖单位
        weight_g: 调用方传入的净含量（克），可为空

    Returns:
        int | None: 规范化后的净含量（克）
    """
    if unit == JIN_UNIT:
        return JIN_WEIGHT_G
    return weight_g


async def list_dishes(db: AsyncSession, only_active: bool = True) -> list[Dish]:
    """
    查询菜品列表，按创建时间倒序（最新上架在前）。

    Args:
        db: 数据库会话
        only_active: True 只返回已上架菜品（用户端用）；False 返回全部（管理端用）

    Returns:
        list[Dish]: 菜品列表
    """
    stmt = select(Dish)
    if only_active:
        stmt = stmt.where(Dish.is_active.is_(True))
    stmt = stmt.order_by(Dish.created_at.desc())

    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_dish(db: AsyncSession, dish_id: int) -> Dish | None:
    """
    按 id 查询单个菜品。

    Args:
        db: 数据库会话
        dish_id: 菜品 id

    Returns:
        Dish | None: 找到返回菜品，否则 None
    """
    return await db.get(Dish, dish_id)


async def create_dish(db: AsyncSession, payload: DishCreate) -> Dish:
    """
    上架（创建）菜品。

    Args:
        db: 数据库会话
        payload: 菜品信息

    Returns:
        Dish: 新建并刷新后的菜品对象
    """
    data = payload.model_dump()
    # 单位为「斤」时强制按 500 克落库，保证前端拿到的克重与单位一致
    data["weight_g"] = _normalize_weight_g(data["unit"], data.get("weight_g"))
    dish = Dish(**data)
    db.add(dish)
    await db.commit()
    await db.refresh(dish)
    return dish


async def update_dish(db: AsyncSession, dish: Dish, payload: DishUpdate) -> Dish:
    """
    编辑菜品，只更新客户端实际传入的字段。

    Args:
        db: 数据库会话
        dish: 待更新的菜品 ORM 对象
        payload: 需要修改的字段

    Returns:
        Dish: 更新后的菜品对象
    """
    # exclude_unset=True：只取客户端显式传入的字段，未传字段不覆盖
    updates = payload.model_dump(exclude_unset=True)
    # 合并后的最终单位：本次传了 unit 就用新值，否则沿用数据库中的旧值
    final_unit = updates.get("unit", dish.unit)

    if final_unit == JIN_UNIT:
        # 最终单位是「斤」：无论调用方是否传 weight_g，都固定为 500 克
        updates["weight_g"] = JIN_WEIGHT_G
    elif (
        "unit" in updates
        and dish.unit == JIN_UNIT
        and "weight_g" not in updates
    ):
        # 从「斤」改成其他单位且未显式传 weight_g：清掉原先强制写入的 500g，
        # 避免「改成份后还默认显示约 500g/份」造成误解
        updates["weight_g"] = None

    for field, value in updates.items():
        setattr(dish, field, value)
    await db.commit()
    await db.refresh(dish)
    return dish


async def set_active(db: AsyncSession, dish: Dish, active: bool) -> Dish:
    """
    设置菜品上架/下架状态（逻辑删除）。

    Args:
        db: 数据库会话
        dish: 菜品对象
        active: True 上架、False 下架

    Returns:
        Dish: 更新后的菜品对象
    """
    dish.is_active = active
    await db.commit()
    await db.refresh(dish)
    return dish
