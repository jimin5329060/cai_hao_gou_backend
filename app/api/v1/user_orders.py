"""
用户端订单接口（API 路由）
==========================

提供（均需登录）：
    POST /api/v1/orders   提交订单
    GET  /api/v1/orders   我的订单列表

下单用户从 JWT 解析（current_user），不接受客户端传入 user_id，防止越权。
"""

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.crud import order as crud_order
from app.models.user import User
from app.schemas.order import OrderCreate, OrderOut
from app.services.order import place_order

router = APIRouter(prefix="/orders", tags=["用户端-订单"])


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED, summary="提交订单")
async def create_order(
    payload: OrderCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrderOut:
    """
    提交订单。

    Args:
        payload: 下单请求（菜品明细、送达时间、备注）
        current_user: 当前登录用户（依赖注入，从 JWT 解析）
        db: 数据库会话

    Returns:
        OrderOut: 新建订单（含明细）
    """
    return await place_order(db, current_user.id, payload)


@router.get("", response_model=list[OrderOut], summary="我的订单")
async def my_orders(
    limit: int | None = Query(
        default=None,
        ge=1,
        le=100,
        description="每页条数，不传则返回全部订单（兼容旧版 App）",
    ),
    offset: int = Query(default=0, ge=0, description="跳过条数，从 0 开始"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> list[OrderOut]:
    """
    查询当前登录用户的订单列表（支持可选分页，按创建时间倒序）。

    Args:
        limit: 每页条数（1~100）；不传时返回全部，兼容旧版 App
        offset: 跳过的条数，配合 limit 实现上拉加载更多
        current_user: 当前登录用户
        db: 数据库会话

    Returns:
        list[OrderOut]: 该用户的订单列表（按时间倒序，最多 limit 条）
    """
    return await crud_order.list_orders_by_user(
        db,
        current_user.id,
        limit=limit,
        offset=offset,
    )
