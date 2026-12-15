"""
购物车数据访问层（CRUD）
========================

只负责 cart_items 表的读写，不含库存/上下架校验（那些在 services/cart.py）。

commit 参数说明：
    默认 True，每个操作自己提交事务；
    结算下单时需要「生成订单 + 清空购物车」同事务提交，会传 commit=False，
    由 service 层在最后统一 commit，避免下单成功但购物车没清空。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cart import CartItem


async def list_items(db: AsyncSession, user_id: int) -> list[CartItem]:
    """
    查询某用户购物车全部条目，按加入时间正序（早加的在前）。

    Args:
        db: 数据库会话
        user_id: 用户 id

    Returns:
        list[CartItem]: 购物车条目列表
    """
    stmt = (
        select(CartItem)
        .where(CartItem.user_id == user_id)
        .order_by(CartItem.created_at.asc())
    )
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_item(db: AsyncSession, user_id: int, dish_id: int) -> CartItem | None:
    """
    查询某用户购物车中指定菜品的条目。

    Args:
        db: 数据库会话
        user_id: 用户 id
        dish_id: 菜品 id

    Returns:
        CartItem | None: 找到返回条目，否则 None
    """
    result = await db.execute(
        select(CartItem).where(
            CartItem.user_id == user_id, CartItem.dish_id == dish_id
        )
    )
    return result.scalar_one_or_none()


async def upsert_item(
    db: AsyncSession,
    user_id: int,
    dish_id: int,
    quantity: int,
    *,
    commit: bool = True,
) -> CartItem:
    """
    新增或覆盖某用户购物车中指定菜品的数量。

    Args:
        db: 数据库会话
        user_id: 用户 id
        dish_id: 菜品 id
        quantity: 最终数量（由 service 层算好，不是在这里累加）
        commit: 是否立即提交事务

    Returns:
        CartItem: 新增或更新后的购物车条目
    """
    item = await get_item(db, user_id, dish_id)
    if item is None:
        item = CartItem(user_id=user_id, dish_id=dish_id, quantity=quantity)
        db.add(item)
    else:
        item.quantity = quantity
    if commit:
        await db.commit()
    await db.refresh(item)
    return item


async def delete_item(
    db: AsyncSession,
    user_id: int,
    dish_id: int,
    *,
    commit: bool = True,
) -> bool:
    """
    删除某用户购物车中的指定菜品。

    Args:
        db: 数据库会话
        user_id: 用户 id
        dish_id: 菜品 id
        commit: 是否立即提交事务

    Returns:
        bool: 删除成功 True；条目不存在 False
    """
    item = await get_item(db, user_id, dish_id)
    if item is None:
        return False
    await db.delete(item)
    if commit:
        await db.commit()
    return True


async def clear_items(
    db: AsyncSession,
    user_id: int,
    *,
    commit: bool = True,
) -> int:
    """
    清空某用户购物车。

    Args:
        db: 数据库会话
        user_id: 用户 id
        commit: 是否立即提交事务；结算时由上层统一提交

    Returns:
        int: 被删除的条目数量
    """
    items = await list_items(db, user_id)
    for item in items:
        await db.delete(item)
    if commit:
        await db.commit()
    return len(items)
