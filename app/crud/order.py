"""
订单数据访问层（CRUD）
======================

封装订单的查询操作。写入（下单、改状态）放在 service 层,
因为涉及跨表校验、算价、通知等业务逻辑。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.order import Order


async def list_orders(db: AsyncSession, status: str | None = None) -> list[Order]:
    """
    查询订单列表（管理端），按创建时间倒序。

    Args:
        db: 数据库会话
        status: 可选，按状态筛选；为空则返回全部

    Returns:
        list[Order]: 订单列表（已预加载明细 items）
    """
    # selectinload 一次性把关联的明细查出来，避免逐条查询（N+1 问题）
    stmt = select(Order).options(selectinload(Order.items))
    if status:
        stmt = stmt.where(Order.status == status)
    stmt = stmt.order_by(Order.created_at.desc())

    result = await db.execute(stmt)
    return list(result.scalars().all())


async def list_orders_by_user(
    db: AsyncSession,
    user_id: int,
    limit: int | None = None,
    offset: int = 0,
) -> list[Order]:
    """
    查询某个用户的订单列表（用户端「我的订单」）。

    Args:
        db: 数据库会话
        user_id: 用户 id
        limit: 可选，本页最多返回的条数；为空则返回该用户全部订单（兼容旧版 App）
        offset: 可选，跳过的条数（从 0 开始），配合 limit 实现分页

    Returns:
        list[Order]: 该用户的订单列表（含明细，按创建时间倒序）
    """
    stmt = (
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.user_id == user_id)
        .order_by(Order.created_at.desc(), Order.id.desc())
    )
    # 传入 limit 才启用分页；offset 单独传入也生效，用于跳过已加载的条数
    if limit is not None:
        stmt = stmt.limit(limit).offset(offset)
    elif offset > 0:
        stmt = stmt.offset(offset)
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def get_order(db: AsyncSession, order_id: int) -> Order | None:
    """
    按 id 查询单个订单（含明细）。

    Args:
        db: 数据库会话
        order_id: 订单 id

    Returns:
        Order | None: 找到返回订单，否则 None
    """
    result = await db.execute(
        select(Order).options(selectinload(Order.items)).where(Order.id == order_id)
    )
    return result.scalar_one_or_none()
