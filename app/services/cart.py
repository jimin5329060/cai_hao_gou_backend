"""
购物车业务逻辑层
================

职责：
    1. get_cart       —— 查询购物车，并用实时菜品数据做价格/上下架对账
    2. add_item       —— 加购（同菜品累加数量，校验库存）
    3. set_quantity   —— 修改数量（覆盖式，校验库存）
    4. remove_item    —— 移除单条
    5. clear_cart     —— 清空当前账号购物车
    6. checkout       —— 从购物车下单：重新校验菜品与价格，生成订单后清空购物车

为什么价格不落到购物车表：
    菜品可能涨价/掉价/下架，购物车只存 dish_id + quantity，
    展示与结算都即时读取 dishes 表，避免出现「购物车价」与「实际下单价」不一致。
"""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.mqtt import notify_dish
from app.crud import cart as crud_cart
from app.models.dish import Dish
from app.models.order import Order
from app.schemas.cart import CartCheckoutCreate, CartItemOut, CartOut
from app.schemas.order import OrderCreate, OrderItemCreate
from app.services.order import place_order


async def _get_available_dish(db: AsyncSession, dish_id: int) -> Dish:
    """
    查询允许加购/改数量的菜品：必须存在且处于上架状态。

    Args:
        db: 数据库会话
        dish_id: 菜品 id

    Returns:
        Dish: 上架菜品

    Raises:
        HTTPException: 400 菜品不存在或已下架
    """
    dish = await db.get(Dish, dish_id)
    if dish is None or not dish.is_active:
        raise HTTPException(status_code=400, detail="菜品不存在或已下架")
    return dish


def _check_stock(dish: Dish, quantity: int) -> int:
    """
    校验数量是否超过库存（stock 为 None 表示不限库存）。

    Args:
        dish: 菜品对象
        quantity: 期望数量

    Returns:
        int: 校验通过的数量

    Raises:
        HTTPException: 400 售罄或超过库存
    """
    stock = dish.stock
    if stock is None:
        return quantity
    if stock <= 0:
        raise HTTPException(status_code=400, detail=f"{dish.name} 已售罄")
    if quantity > stock:
        raise HTTPException(
            status_code=400, detail=f"{dish.name} 库存仅剩 {stock}，无法加购更多"
        )
    return quantity


async def get_cart(db: AsyncSession, user_id: int) -> CartOut:
    """
    查询当前用户购物车，并实时对账菜品信息。

    对账规则：
        - 菜品存在且上架：展示实时名称/图片/单价/单位，小计 = 单价 × 数量；
        - 菜品已下架：标记为 invalid，文案「菜品已下架」，小计按 0；
        - 菜品被物理删除：标记为 invalid，文案「菜品已不存在」，小计按 0。
    汇总金额与件数只统计有效菜品，失效条目通过 invalid_count 告知 App 提示用户移除。

    Args:
        db: 数据库会话
        user_id: 用户 id（来自 JWT）

    Returns:
        CartOut: 含实时菜品信息的购物车
    """
    records = await crud_cart.list_items(db, user_id)
    if not records:
        return CartOut(items=[], total_quantity=0, total_amount=0.0, invalid_count=0)

    # 一次性查出购物车涉及的所有菜品，避免逐条查询（N+1）
    dish_ids = [record.dish_id for record in records]
    result = await db.execute(select(Dish).where(Dish.id.in_(dish_ids)))
    dishes = {dish.id: dish for dish in result.scalars().all()}

    items: list[CartItemOut] = []
    total_quantity = 0
    total_amount = 0.0
    invalid_count = 0

    for record in records:
        dish = dishes.get(record.dish_id)
        if dish is None:
            # 菜品被物理删除：无实时信息可展示（购物车本身也不存快照）
            items.append(
                CartItemOut(
                    dish_id=record.dish_id,
                    quantity=record.quantity,
                    dish=None,
                    invalid=True,
                    invalid_reason="菜品已不存在",
                    line_total=0.0,
                )
            )
            invalid_count += 1
            continue

        if not dish.is_active:
            # 下架菜品保留在购物车里让用户看到并自行移除，不允许结算
            items.append(
                CartItemOut(
                    dish_id=record.dish_id,
                    quantity=record.quantity,
                    dish=None,
                    invalid=True,
                    invalid_reason="菜品已下架",
                    line_total=0.0,
                )
            )
            invalid_count += 1
            continue

        line_total = round(dish.price * record.quantity, 2)
        items.append(
            CartItemOut(
                dish_id=record.dish_id,
                quantity=record.quantity,
                dish=dish,
                invalid=False,
                invalid_reason=None,
                line_total=line_total,
            )
        )
        total_quantity += record.quantity
        total_amount += line_total

    return CartOut(
        items=items,
        total_quantity=total_quantity,
        total_amount=round(total_amount, 2),
        invalid_count=invalid_count,
    )


async def add_item(
    db: AsyncSession, user_id: int, dish_id: int, quantity: int
) -> CartOut:
    """
    加入购物车：同一菜品累加数量。

    Args:
        db: 数据库会话
        user_id: 用户 id
        dish_id: 菜品 id
        quantity: 本次加购数量

    Returns:
        CartOut: 更新后的购物车

    Raises:
        HTTPException: 400 菜品失效或超过库存
    """
    dish = await _get_available_dish(db, dish_id)
    existing = await crud_cart.get_item(db, user_id, dish_id)
    desired = quantity if existing is None else existing.quantity + quantity
    desired = _check_stock(dish, desired)
    await crud_cart.upsert_item(db, user_id, dish_id, desired)
    return await get_cart(db, user_id)


async def set_quantity(
    db: AsyncSession, user_id: int, dish_id: int, quantity: int
) -> CartOut:
    """
    覆盖式设置购物车中某菜品的数量（App 步进器直接传最终值）。

    Args:
        db: 数据库会话
        user_id: 用户 id
        dish_id: 菜品 id
        quantity: 目标数量

    Returns:
        CartOut: 更新后的购物车

    Raises:
        HTTPException: 404 购物车中无该菜品；400 菜品失效或超过库存
    """
    existing = await crud_cart.get_item(db, user_id, dish_id)
    if existing is None:
        raise HTTPException(status_code=404, detail="购物车中没有该菜品")
    # 数量减到 0 的动作由 App 调 remove_item，这里只接受 > 0 的目标值
    dish = await _get_available_dish(db, dish_id)
    _check_stock(dish, quantity)
    await crud_cart.upsert_item(db, user_id, dish_id, quantity)
    return await get_cart(db, user_id)


async def remove_item(db: AsyncSession, user_id: int, dish_id: int) -> CartOut:
    """
    移除购物车中的指定菜品（下架/失效菜品也通过此接口清理）。

    Args:
        db: 数据库会话
        user_id: 用户 id
        dish_id: 菜品 id

    Returns:
        CartOut: 更新后的购物车

    Raises:
        HTTPException: 404 购物车中无该菜品
    """
    removed = await crud_cart.delete_item(db, user_id, dish_id)
    if not removed:
        raise HTTPException(status_code=404, detail="购物车中没有该菜品")
    return await get_cart(db, user_id)


async def clear_cart(db: AsyncSession, user_id: int) -> CartOut:
    """
    清空当前用户购物车（手动清空入口；结算走 checkout 内部的事务版本）。

    Args:
        db: 数据库会话
        user_id: 用户 id

    Returns:
        CartOut: 空购物车
    """
    await crud_cart.clear_items(db, user_id)
    return await get_cart(db, user_id)


async def checkout(
    db: AsyncSession, user_id: int, payload: CartCheckoutCreate
) -> Order:
    """
    从购物车结算下单。

    流程：
        1. 读取购物车并实时对账，空车或含失效菜品直接拒绝
        2. 清洗送达时间与备注（备注最长 300 字）
        3. 透传收货地址 id：由下单服务校验收货地址归属并落成快照
        4. 调用现有下单服务生成订单快照并算价（commit=False，不单独提交）
        5. 在同一事务里清空当前账号购物车，最后统一 commit
        6. 提交后对扣过库存的菜品发布变更通知，让 App 刷新实时库存

    这样下单和清空购物车要么同时成功，要么同时回滚，不会出现重复下单风险。
    通知必须放在统一 commit 之后：place_order 在 commit=False 时不发通知，
    由本函数在库存落库后发布，避免 App 收到通知却拉到旧库存。

    Args:
        db: 数据库会话
        user_id: 用户 id（来自 JWT）
        payload: 收货地址 id + 送达时间 + 备注

    Returns:
        Order: 新建订单（含下单时菜品名称/单价快照与收货地址快照）

    Raises:
        HTTPException: 400 地址无效/空车/含失效菜品/送达时间为空/备注超长
    """
    cart = await get_cart(db, user_id)
    if not cart.items:
        raise HTTPException(status_code=400, detail="购物车为空，请先加购菜品")
    if cart.invalid_count > 0:
        raise HTTPException(status_code=400, detail="购物车中有失效菜品，请先移除")

    delivery_time = payload.delivery_time.strip()
    if not delivery_time:
        raise HTTPException(status_code=400, detail="请选择送达时间")

    remark = payload.remark.strip() if payload.remark is not None else None
    if remark is not None and len(remark) > 300:
        raise HTTPException(status_code=400, detail="备注最多 300 字")

    # 用实时购物车内容构造下单请求；价格由 place_order 再查一次 dishes 表计算。
    # address_id 原样透传，收货地址的存在性与归属校验统一由 place_order 完成。
    order_payload = OrderCreate(
        items=[
            OrderItemCreate(dish_id=item.dish_id, quantity=item.quantity)
            for item in cart.items
        ],
        delivery_time=delivery_time,
        remark=remark,
        address_id=payload.address_id,
    )

    # 订单与清空购物车共用同一事务：place_order 只 flush，不 commit
    order = await place_order(db, user_id, order_payload, commit=False)
    await crud_cart.clear_items(db, user_id, commit=False)
    # 统一提交：库存扣减、订单、清空购物车要么一起成功，要么一起回滚
    await db.commit()

    # 提交后再发布库存变更通知：只对本次确实扣过库存的明细对应的菜品发一条，
    # 保证 App 收到通知后拉取到的是已落库的最新库存。MQTT 失败不影响下单结果。
    deducted_dish_ids = {line.dish_id for line in order.items if line.stock_deducted}
    for dish_id in deducted_dish_ids:
        await notify_dish("updated", dish_id)
    return order
