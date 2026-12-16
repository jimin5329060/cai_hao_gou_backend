"""
用户端收货地址接口（API 路由）
==============================

提供（均需登录，用户身份从 JWT 解析）：
    GET    /api/v1/addresses             地址列表（默认优先）
    POST   /api/v1/addresses             新增地址
    PUT    /api/v1/addresses/{id}        编辑地址
    DELETE /api/v1/addresses/{id}        删除地址
    PATCH  /api/v1/addresses/{id}/default 设为默认

接口层只做参数传递与响应包装；默认地址唯一性等规则在 service 层。
用户身份从 JWT 解析，不接受客户端传 user_id，防止越权操作他人地址。
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.address import AddressCreate, AddressOut, AddressUpdate
from app.services import address as address_service

router = APIRouter(prefix="/addresses", tags=["用户端-收货地址"])


@router.get("", response_model=list[AddressOut], summary="地址列表")
async def list_addresses(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[AddressOut]:
    """查询当前用户的全部收货地址（默认地址排在最前）。"""
    return await address_service.list_addresses(db, current_user.id)


@router.post(
    "",
    response_model=AddressOut,
    status_code=status.HTTP_201_CREATED,
    summary="新增地址",
)
async def create_address(
    payload: AddressCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AddressOut:
    """新增收货地址；第一条自动设为默认。"""
    return await address_service.create_address(db, current_user.id, payload)


@router.put("/{address_id}", response_model=AddressOut, summary="编辑地址")
async def update_address(
    address_id: int,
    payload: AddressUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AddressOut:
    """编辑收货地址，只更新传入的字段。"""
    return await address_service.update_address(db, current_user.id, address_id, payload)


@router.patch(
    "/{address_id}/default", response_model=AddressOut, summary="设为默认地址"
)
async def set_default_address(
    address_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> AddressOut:
    """把指定地址设为默认，自动取消该用户其他地址的默认标记。"""
    return await address_service.set_default(db, current_user.id, address_id)


@router.delete("/{address_id}", status_code=status.HTTP_204_NO_CONTENT, summary="删除地址")
async def delete_address(
    address_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    """删除收货地址；删除默认地址后自动把最新一条补位为默认。"""
    await address_service.delete_address(db, current_user.id, address_id)
