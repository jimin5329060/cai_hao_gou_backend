"""
菜品数据访问层（CRUD）
======================

封装对 Dish 表的查询与写入，业务/接口层只调用这里的函数。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.dish import Dish
from app.schemas.dish import DishCreate, DishUpdate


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
    dish = Dish(**payload.model_dump())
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
    for field, value in payload.model_dump(exclude_unset=True).items():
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
