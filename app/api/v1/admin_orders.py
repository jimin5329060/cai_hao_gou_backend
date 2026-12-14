"""
管理端订单接口（API 路由）
==========================

提供（均需管理员权限）：
    GET   /api/v1/admin/orders               订单列表（可按状态筛选）
    GET   /api/v1/admin/orders/{id}          订单详情
    PATCH /api/v1/admin/orders/{id}/status   修改订单状态

状态变更会经过状态机校验，并通过 MQTT 通知下单用户。
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_admin
from app.crud import order as crud_order
from app.schemas.order import OrderOut, OrderStatusUpdate
from app.services.order import change_status

# 整个路由挂管理员鉴权依赖
router = APIRouter(
    prefix="/admin/orders",
    tags=["管理端-订单"],
    dependencies=[Depends(get_current_admin)],
)


@router.get("", response_model=list[OrderOut], summary="订单列表")
async def list_orders(
    status: str | None = None, db: AsyncSession = Depends(get_db)
) -> list[OrderOut]:
    """
    查询订单列表。

    Args:
        status: 可选，按状态筛选（PENDING/ACCEPTED/...）
        db: 数据库会话

    Returns:
        list[OrderOut]: 订单列表（含明细）
    """
    return await crud_order.list_orders(db, status)


@router.get("/{order_id}", response_model=OrderOut, summary="订单详情")
async def get_order_detail(
    order_id: int, db: AsyncSession = Depends(get_db)
) -> OrderOut:
    """
    查询单个订单详情。

    Args:
        order_id: 订单 id
        db: 数据库会话

    Returns:
        OrderOut: 订单详情

    Raises:
        HTTPException: 404 订单不存在
    """
    order = await crud_order.get_order(db, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")
    return order


@router.patch("/{order_id}/status", response_model=OrderOut, summary="修改订单状态")
async def update_order_status(
    order_id: int, payload: OrderStatusUpdate, db: AsyncSession = Depends(get_db)
) -> OrderOut:
    """
    修改订单状态（6 态状态机校验 + MQTT 通知用户）。

    Args:
        order_id: 订单 id
        payload: 目标状态
        db: 数据库会话

    Returns:
        OrderOut: 更新后的订单
    """
    return await change_status(db, order_id, payload)
