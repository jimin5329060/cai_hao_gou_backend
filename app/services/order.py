"""
订单业务逻辑层
==============

职责：
    1. place_order   —— 下单：校验菜品、生成明细快照、计算总价、落库
    2. change_status —— 管理端修改订单状态：状态机校验、落库、MQTT 通知用户

为什么状态流转要放这里：
    状态是否允许流转属于业务规则，应集中管理，接口层不应关心这些细节。
"""

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.crud import address as crud_address
from app.crud import order as crud_order
from app.core.mqtt import notify_dish, notify_order_status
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


def _beijing_order_date() -> str:
    """返回北京时间当天日期字符串 YYYYMMDD，用于生成订单号前缀。"""
    return (datetime.now(timezone.utc) + timedelta(hours=8)).strftime("%Y%m%d")


async def _next_order_no(db: AsyncSession, day: str) -> str:
    """
    生成当天下一个订单号：日期前缀 + 当日序号（4 位起，超过 9999 自然变 5 位）。

    数据库中 created_at 存 UTC，订单号日期统一按北京时间计算（与前端展示一致）。
    查询同日已有订单号的最大序号后加 1；按长度倒序避免 10000（5 位）
    被 9999（4 位）的字符串排序覆盖。order_no 上有唯一索引兜底。

    Args:
        db: 数据库会话
        day: 北京时间当天日期字符串 YYYYMMDD

    Returns:
        str: 形如 202612160001 的订单号
    """
    result = await db.execute(
        select(Order.order_no)
        .where(Order.order_no.like(f"{day}%"))
        .order_by(func.length(Order.order_no).desc(), Order.order_no.desc())
        .limit(1)
    )
    latest = result.scalar_one_or_none()
    sequence = 0
    if latest and len(latest) > 8 and latest[8:].isdigit():
        sequence = int(latest[8:])
    # :04d 在序号超过 9999 时不会截断，自然得到 2026121610000
    return f"{day}{sequence + 1:04d}"


async def place_order(
    db: AsyncSession,
    user_id: int,
    payload: OrderCreate,
    *,
    commit: bool = True,
) -> Order:
    """
    用户下单。

    处理流程：
        1. 按 payload.address_id 查收货地址，必须存在且属于当前用户 -> 否则 400
        2. 一次性查出所有下单菜品，且必须处于「上架」状态
        3. 若有菜品不存在或已下架 -> 400
        4. 逐条生成订单明细快照（名称、单价、数量），累加总价；
           对限库存菜品校验余量并扣减库存，同时在明细上标记是否扣过库存
        5. 按北京时间当天日期生成订单号（如 202612160001），把收货人/电话/完整
           地址落成快照写入订单，生成订单并落库

    库存规则：
        - dish.stock 为 None 表示不限库存：不校验、不扣减，明细标记 False；
        - dish.stock 为整数表示限库存：数量必须 <= 库存，否则 400；
          校验通过后扣减 stock，明细标记 True，供取消订单时精确回补。
        - 同一菜品在一次下单中重复出现时，循环内逐条扣减，库存余量实时递减，
          因此第二条可能触发库存不足，符合预期。

    Args:
        db: 数据库会话
        user_id: 下单用户 id（来自 JWT）
        payload: 下单请求（菜品明细、送达时间、备注）
        commit: 是否立即提交。默认 True 保持原调用方行为；
                购物车结算传 False，由上层把「生成订单 + 清空购物车」一起提交。
                只有 commit=True 时本函数才在提交后发布库存变更通知；
                commit=False 时由上层 checkout 提交后统一发布，避免 App 拉到旧库存。

    Returns:
        Order: 新建订单（含明细）

    Raises:
        HTTPException: 400 收货地址无效/存在无效菜品/库存不足
    """
    # 校验收货地址：必须存在且属于当前用户，防止越权使用他人地址或伪造 address_id。
    # 校验通过后立即把收货信息读成快照，后续用户即使改/删地址也不影响这张订单。
    address = await crud_address.get_address(db, user_id, payload.address_id)
    if address is None:
        raise HTTPException(status_code=400, detail="收货地址不存在或不属于当前用户")
    shipping_receiver = address.receiver
    shipping_phone = address.phone
    # 完整地址 = 省 + 市 + 区 + 详细地址，与地址返回体 full_address 口径一致
    shipping_address = (
        f"{address.province}{address.city}{address.district}{address.detail}"
    )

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
        order_no=await _next_order_no(db, _beijing_order_date()),
        user_id=user_id,
        delivery_time=payload.delivery_time,
        remark=payload.remark,
        # 收货地址快照：下单瞬间从地址复制，与地址后续变更解耦
        shipping_receiver=shipping_receiver,
        shipping_phone=shipping_phone,
        shipping_address=shipping_address,
        total_amount=0.0,
        status="PENDING",
        pay_status="UNPAID",
    )

    # 生成明细快照、累加总价，并扣减限库存菜品的库存
    total = 0.0
    # 记录本次实际扣减过库存的菜品 id（去重），提交后据此通知 App 刷新库存。
    # 用 set 去重：同一下单里同一菜品出现多条时只发一条通知即可。
    deducted_dish_ids: set[int] = set()
    for item in payload.items:
        dish = dishes[item.dish_id]
        total += dish.price * item.quantity

        # 库存处理：None 表示不限库存，不扣减；否则先校验余量再扣减。
        # 扣减与否记录到明细 stock_deducted，取消订单时据此精确回补。
        stock_deducted = False
        if dish.stock is not None:
            if item.quantity > dish.stock:
                raise HTTPException(
                    status_code=400,
                    detail=(
                        f"{dish.name} 库存仅剩 {dish.stock}，"
                        f"无法下单 {item.quantity}"
                    ),
                )
            dish.stock -= item.quantity
            stock_deducted = True
            deducted_dish_ids.add(dish.id)

        order.items.append(
            OrderItem(
                dish_id=dish.id,
                dish_name=dish.name,      # 冗余快照：下单时名称
                unit_price=dish.price,    # 冗余快照：下单时单价
                quantity=item.quantity,
                stock_deducted=stock_deducted,
            )
        )

    # 金额保留两位小数
    order.total_amount = round(total, 2)

    db.add(order)
    if commit:
        # 先提交，确保库存扣减落库后，App 收到通知再拉取时能读到最新库存
        await db.commit()
    else:
        # 购物车结算场景：先 flush 拿到自增 id，最终由上层统一 commit
        await db.flush()
    # 刷新并预加载明细，确保返回对象包含 items
    await db.refresh(order, attribute_names=["items"])

    # 仅在本次自行提交（commit=True，即直接下单）时发布库存变更通知。
    # commit=False 的购物车结算由 checkout 提交后统一发布，避免过早通知。
    # MQTT 未启用或发布失败都不影响下单主流程。
    if commit:
        for dish_id in deducted_dish_ids:
            await notify_dish("updated", dish_id)
    return order


async def change_status(
    db: AsyncSession, order_id: int, payload: OrderStatusUpdate
) -> Order:
    """
    管理端修改订单状态。

    处理流程：
        1. 查询订单，不存在 -> 404
        2. 校验状态流转是否合法（依据 ALLOWED_TRANSITIONS）
        3. 若目标状态为 CANCELLED，校验并保存取消/拒单原因，并回补下单时扣减的库存；
           其他状态不写原因字段、不动库存
        4. 更新并落库
        5. 通过 MQTT 把新状态通知给下单用户

    关于取消原因：
        - 原因写入独立字段 order.cancel_reason，不覆盖用户下单备注 remark；
        - 目标为 CANCELLED 时原因必填（去空格后不能为空），否则 400；
        - 已转 CANCELLED 的订单是终态，不能再次流转，故不存在原因被清空的场景。

    关于库存回补：
        - 仅对明细 stock_deducted=True 的菜品回补（即下单时确实扣过库存的）；
        - 不限库存菜品（下单时未扣）与历史订单（迁移默认 False）不会被错误加库存；
        - 菜品若已被物理删除则跳过，不影响取消主流程。

    Args:
        db: 数据库会话
        order_id: 订单 id
        payload: 目标状态 + 可选的取消/拒单原因

    Returns:
        Order: 更新后的订单

    Raises:
        HTTPException: 404 订单不存在；400 非法状态流转或取消时未填原因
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

    # 仅当目标状态为「已取消」时处理拒单原因：去空格后必须非空，否则拒绝该请求。
    # 长度上限已在 schemas.OrderStatusUpdate 中通过 Field(max_length=200) 校验。
    if payload.status == "CANCELLED":
        reason = (payload.cancel_reason or "").strip()
        if not reason:
            raise HTTPException(status_code=400, detail="取消订单时必须填写拒单原因")
        # 保存去空格后的原因到独立字段，不影响用户下单备注 remark
        order.cancel_reason = reason

        # 回补库存：只回补下单时确实扣过库存的明细，精确对应扣减数量。
        # 逐条按 dish_id 查回菜品；若菜品已被删除则跳过，避免取消流程失败。
        # 同时记录实际回补过的菜品 id（去重），提交后通知 App 刷新库存。
        restored_dish_ids: set[int] = set()
        for line in order.items:
            if not line.stock_deducted:
                continue
            dish = await db.get(Dish, line.dish_id)
            if dish is not None:
                dish.stock = (dish.stock or 0) + line.quantity
                restored_dish_ids.add(line.dish_id)

    order.status = payload.status
    # 先提交，确保库存回补与状态变更落库后，App 拉取时读到最新数据
    await db.commit()
    await db.refresh(order)

    # 状态落库后再通知用户（MQTT 未启用或失败都不影响主流程）
    await notify_order_status(order.user_id, order.id, order.status)

    # 取消且确实回补了库存时，逐个通知 App 刷新对应菜品的库存展示
    if payload.status == "CANCELLED":
        for dish_id in restored_dish_ids:
            await notify_dish("updated", dish_id)
    return order
