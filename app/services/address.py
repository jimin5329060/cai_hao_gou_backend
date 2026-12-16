"""
收货地址业务逻辑层
==================

职责：
    1. 地址的增删改查（按用户隔离）
    2. 默认地址唯一性：一个用户至多一条默认地址
    3. 删除默认地址后自动补位

默认地址规则（主流 App 通用做法）：
    - 新增第一条地址：自动设为默认；
    - 新增/编辑时指定 is_default=True：先清空该用户其他地址的默认标记，再设置目标；
    - 手动取消某地址的默认标记：允许（该用户可能暂时没有默认地址）；
    - 删除默认地址：若还有剩余地址，把最新一条自动设为默认。

所有涉及默认标记的写操作都在同一事务内完成，避免出现多条默认或没有默认。
"""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud import address as crud_address
from app.models.address import Address
from app.schemas.address import AddressCreate, AddressUpdate


async def list_addresses(db: AsyncSession, user_id: int) -> list[Address]:
    """查询当前用户的全部地址（默认优先）。"""
    return await crud_address.list_addresses(db, user_id)


async def create_address(
    db: AsyncSession, user_id: int, payload: AddressCreate
) -> Address:
    """
    新增收货地址。

    处理流程：
        1. 若指定为默认，或该用户当前没有任何地址（第一条），先把该用户其他地址取消默认；
        2. 创建地址并落库。

    Args:
        db: 数据库会话
        user_id: 用户 id
        payload: 新增地址请求

    Returns:
        Address: 新建地址
    """
    # 判断是否为第一条地址：第一条无论客户端是否指定都自动设为默认
    existing = await crud_address.list_addresses(db, user_id)
    is_first = len(existing) == 0
    want_default = payload.is_default or is_first

    # 设默认前先清空该用户其他地址的默认标记，保证唯一性
    if want_default:
        for addr in existing:
            if addr.is_default:
                addr.is_default = False

    address = Address(
        user_id=user_id,
        receiver=payload.receiver,
        phone=payload.phone,
        province=payload.province,
        city=payload.city,
        district=payload.district,
        detail=payload.detail,
        tag=payload.tag,
        is_default=want_default,
    )
    db.add(address)
    await db.commit()
    await db.refresh(address)
    return address


async def update_address(
    db: AsyncSession, user_id: int, address_id: int, payload: AddressUpdate
) -> Address:
    """
    编辑收货地址。

    只更新请求中传入的字段（Pydantic exclude_unset）。若把本地址设为默认，
    先清空其他地址的默认标记。

    Args:
        db: 数据库会话
        user_id: 用户 id
        address_id: 地址 id
        payload: 编辑请求（字段可选）

    Returns:
        Address: 更新后的地址

    Raises:
        HTTPException: 404 地址不存在
    """
    address = await crud_address.get_address(db, user_id, address_id)
    if address is None:
        raise HTTPException(status_code=404, detail="地址不存在")

    # 用 exclude_unset 只取显式传入的字段，避免把未传字段覆盖成 None
    changes = payload.model_dump(exclude_unset=True)
    want_default = changes.pop("is_default", None)

    for field, value in changes.items():
        setattr(address, field, value)

    # 显式设为默认时，先清空其他地址的默认标记
    if want_default is True:
        for addr in await crud_address.list_addresses(db, user_id):
            if addr.id != address_id and addr.is_default:
                addr.is_default = False
        address.is_default = True

    await db.commit()
    await db.refresh(address)
    return address


async def set_default(
    db: AsyncSession, user_id: int, address_id: int
) -> Address:
    """
    把指定地址设为默认（独立的便捷接口）。

    Args:
        db: 数据库会话
        user_id: 用户 id
        address_id: 地址 id

    Returns:
        Address: 设为默认后的地址

    Raises:
        HTTPException: 404 地址不存在
    """
    address = await crud_address.get_address(db, user_id, address_id)
    if address is None:
        raise HTTPException(status_code=404, detail="地址不存在")

    # 清空其他地址的默认标记
    for addr in await crud_address.list_addresses(db, user_id):
        if addr.id != address_id and addr.is_default:
            addr.is_default = False
    address.is_default = True

    await db.commit()
    await db.refresh(address)
    return address


async def delete_address(db: AsyncSession, user_id: int, address_id: int) -> None:
    """
    删除收货地址。

    若删除的是默认地址且还有剩余地址，把最新一条自动设为默认，
    避免用户删除默认地址后没有可用默认地址。

    Args:
        db: 数据库会话
        user_id: 用户 id
        address_id: 地址 id

    Raises:
        HTTPException: 404 地址不存在
    """
    address = await crud_address.get_address(db, user_id, address_id)
    if address is None:
        raise HTTPException(status_code=404, detail="地址不存在")

    was_default = address.is_default
    await db.delete(address)
    await db.flush()

    # 删除默认地址后，从剩余地址里挑最新一条补位为默认
    if was_default:
        remaining = await crud_address.list_addresses(db, user_id)
        if remaining and not any(a.is_default for a in remaining):
            remaining[0].is_default = True

    await db.commit()
