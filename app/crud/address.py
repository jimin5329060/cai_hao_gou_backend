"""
收货地址数据库操作（CRUD）
==========================

只封装查询与简单的写操作，涉及默认地址唯一性的业务逻辑放 service 层。

约定：所有查询都带 user_id 条件，按用户隔离，防止越权访问他人地址。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.address import Address


async def list_addresses(db: AsyncSession, user_id: int) -> list[Address]:
    """
    查询某用户的全部地址。

    排序规则：默认地址优先，其次按创建时间倒序（最近添加的在前）。

    Args:
        db: 数据库会话
        user_id: 用户 id

    Returns:
        list[Address]: 该用户的地址列表
    """
    result = await db.execute(
        select(Address)
        .where(Address.user_id == user_id)
        .order_by(Address.is_default.desc(), Address.created_at.desc())
    )
    return list(result.scalars().all())


async def get_address(db: AsyncSession, user_id: int, address_id: int) -> Address | None:
    """
    按 id 查询某用户的单个地址。

    Args:
        db: 数据库会话
        user_id: 用户 id（用于隔离）
        address_id: 地址 id

    Returns:
        Address | None: 找到返回地址，否则 None
    """
    result = await db.execute(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def get_default_address(db: AsyncSession, user_id: int) -> Address | None:
    """
    查询某用户的默认地址。

    Args:
        db: 数据库会话
        user_id: 用户 id

    Returns:
        Address | None: 默认地址，没有则 None
    """
    result = await db.execute(
        select(Address).where(
            Address.user_id == user_id, Address.is_default.is_(True)
        )
    )
    return result.scalar_one_or_none()
