"""
用户端购物车接口（API 路由）
============================

提供（均需登录，用户身份从 JWT 解析）：
    GET    /api/v1/cart                 查询我的购物车（含实时价格对账）
    POST   /api/v1/cart/items           加入购物车（同菜品累加数量）
    PATCH  /api/v1/cart/items/{dish_id} 修改某菜品数量
    DELETE /api/v1/cart/items/{dish_id} 移除某菜品
    DELETE /api/v1/cart                 清空购物车
    POST   /api/v1/cart/checkout        从购物车结算下单（成功后清空购物车）

接口层只做参数传递与响应包装；库存/上下架校验、金额计算等规则在 service 层。
"""

from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.cart import (
    CartCheckoutCreate,
    CartItemCreate,
    CartItemUpdate,
    CartOut,
)
from app.schemas.order import OrderOut
from app.services import cart as cart_service

router = APIRouter(prefix="/cart", tags=["用户端-购物车"])


@router.get("", response_model=CartOut, summary="我的购物车")
async def get_cart(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartOut:
    """查询当前用户购物车，价格与上下架状态以服务端实时数据为准。"""
    return await cart_service.get_cart(db, current_user.id)


@router.post("/items", response_model=CartOut, summary="加入购物车")
async def add_cart_item(
    payload: CartItemCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartOut:
    """加入购物车；同一菜品累加数量，超过库存会返回 400。"""
    return await cart_service.add_item(
        db, current_user.id, payload.dish_id, payload.quantity
    )


@router.patch("/items/{dish_id}", response_model=CartOut, summary="修改购物车数量")
async def update_cart_item(
    dish_id: int,
    payload: CartItemUpdate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartOut:
    """覆盖式设置某菜品数量（用于步进器），不是累加。"""
    return await cart_service.set_quantity(
        db, current_user.id, dish_id, payload.quantity
    )


@router.delete("/items/{dish_id}", response_model=CartOut, summary="移除购物车菜品")
async def remove_cart_item(
    dish_id: int,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartOut:
    """移除某菜品；已下架菜品也用这个接口清理。"""
    return await cart_service.remove_item(db, current_user.id, dish_id)


@router.delete("", response_model=CartOut, summary="清空购物车")
async def clear_cart(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> CartOut:
    """清空当前用户购物车（只清本人，不影响其他账号）。"""
    return await cart_service.clear_cart(db, current_user.id)


@router.post(
    "/checkout",
    response_model=OrderOut,
    status_code=status.HTTP_201_CREATED,
    summary="从购物车结算下单",
)
async def checkout_cart(
    payload: CartCheckoutCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> OrderOut:
    """
    从购物车下单：服务端重新校验菜品与价格，生成订单后清空当前账号购物车。

    Args:
        payload: 送达时间 + 备注（备注最多 300 字）
        current_user: 当前登录用户
        db: 数据库会话

    Returns:
        OrderOut: 新建订单（含下单时的菜品名称与单价快照）
    """
    return await cart_service.checkout(db, current_user.id, payload)
