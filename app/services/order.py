"""
订单业务逻辑层
==============

职责：
    1. place_order   —— 下单：校验菜品、生成明细快照、计算总价、落库
    2. change_status —— 管理端修改订单状态：状态机校验、落库、MQTT 通知用户

为什么状态流转要放这里：
    状态是否允许流转属于业务规则，应集中管理，接口层不应关心这些细节。
"""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud import order as crud_order
from app.core.mqtt import notify_order_status
from app.models.dish import Dish
from app.models.order import Order, OrderItem
from app.schemas.order import OrderCreate, OrderStatusUpdate

# ---------------------------------------------------------------------------
# 6 态订单状态机：定义每个状态允许流转到的下一状态集合
# ---------------------------------------------------------------------------
# 正常链路：PENDING -> ACCEPTED -> PREPARING -> DELIVERING -> COMPLETED
# 取消：前 3 个阶段（未开始配送前）都可转到 CANCELLED
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "PENDING": {"ACCEPTED", "CANCELLED"},
    "ACCEPTED": {"PREPARING", "CANCELLED"},
    "PREPARING": {"DELIVERING", "CANCELLED"},
    "DELIVERING": {"COMPLETED"},
    "COMPLETED": set(),   # 终态，不可再变
    "CANCELLED": set(),   # 终态，不可再变
}


async def place_order(db: AsyncSession, user_id: int, payload: OrderCreate) -> Order:
    """
    用户下单。

    处理流程：
        1. 一次性查出所有下单菜品，且必须处于「上架」状态
        2. 若有菜品不存在或已下架 -> 400
        3. 逐条生成订单明细快照（名称、单价、数量），累加总价
        4. 生成订单并落库

    Args:
        db: 数据库会话
        user_id: 下单用户 id（来自 JWT）
        payload: 下单请求（菜品明细、送达时间、备注）

    Returns:
        Order: 新建订单（含明细）

    Raises:
        HTTPException: 400 存在无效菜品
    """
    # 提取所有菜品 id
    dish_ids = [item.dish_id for item in payload.items]

    # 只查询「上架」的菜品；下架菜品不允许下单
    result = await db.execute(
        select(Dish).where(Dish.id.in_(dish_ids), Dish.is_active.is_(True))
    )
    dishes = {dish.id: dish for dish in result.scalars().all()}

    # 求差集，找出不存在或已下架的菜品
    missing = set(dish_ids) - dishes.keys()
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"以下菜品不存在或已下架: {sorted(missing)}",
        )

    # 创建订单主记录（状态默认 PENDING，支付默认 UNPAID）
    order = Order(
        user_id=user_id,
        delivery_time=payload.delivery_time,
        remark=payload.remark,
        total_amount=0.0,
        status="PENDING",
        pay_status="UNPAID",
    )

    # 生成明细快照并累加总价
    total = 0.0
    for item in payload.items:
        dish = dishes[item.dish_id]
        total += dish.price * item.quantity
        order.items.append(
            OrderItem(
                dish_id=dish.id,
                dish_name=dish.name,      # 冗余快照：下单时名称
                unit_price=dish.price,    # 冗余快照：下单时单价
                quantity=item.quantity,
            )
        )

    # 金额保留两位小数
    order.total_amount = round(total, 2)

    db.add(order)
    await db.commit()
    # 刷新并预加载明细，确保返回对象包含 items
    await db.refresh(order, attribute_names=["items"])
    return order


async def change_status(
    db: AsyncSession, order_id: int, payload: OrderStatusUpdate
) -> Order:
    """
    管理端修改订单状态。

    处理流程：
        1. 查询订单，不存在 -> 404
        2. 校验状态流转是否合法（依据 ALLOWED_TRANSITIONS）
        3. 更新并落库
        4. 通过 MQTT 把新状态通知给下单用户

    Args:
        db: 数据库会话
        order_id: 订单 id
        payload: 目标状态

    Returns:
        Order: 更新后的订单

    Raises:
        HTTPException: 404 订单不存在；400 非法状态流转
    """
    order = await crud_order.get_order(db, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")

    # 检查当前状态是否允许流转到目标状态
    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if payload.status not in allowed:
        raise HTTPException(
            status_code=400,
            detail=f"不允许将订单从 {order.status} 变更为 {payload.status}",
        )

    order.status = payload.status
    await db.commit()
    await db.refresh(order)

    # 状态落库后再通知用户（MQTT 未启用或失败都不影响主流程）
    await notify_order_status(order.user_id, order.id, order.status)
    return order
