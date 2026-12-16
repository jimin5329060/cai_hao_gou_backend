"""
订单数据模型
============

两张表：
    orders       订单主表（一个订单一条记录）
    order_items  订单明细表（一个订单包含多条菜品明细）

设计要点：
    - 订单项冗余保存 dish_name 与 unit_price（下单时的快照），
      这样即使菜品后续改名/改价，历史订单展示的仍是下单时的信息。
    - status 使用 6 态：PENDING/ACCEPTED/PREPARING/DELIVERING/COMPLETED/CANCELLED
    - pay_status / payment_method 为支付占位字段：本期不接支付，
      默认 UNPAID，后续接入支付时直接使用。
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base


class Order(Base):
    """订单主表。"""

    __tablename__ = "orders"

    # 主键
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 订单号：按北京时间当天日期 + 4 位当日序号生成，如 202612160001；
    # 当日序号超过 9999 时自然扩展为 5 位（2026121610000）。
    # 单独持久化而不由自增 id 推导，保证跨用户/跨删单时序号仍按当天连续。
    # 旧库先补列并回填，因此允许为空；历史数据回填后与新订单一致。
    order_no: Mapped[str | None] = mapped_column(
        String(20), nullable=True, index=True, unique=True
    )

    # 下单用户 id，外键关联 users.id，加索引便于按用户查订单
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )

    # 订单总金额（元）
    total_amount: Mapped[float] = mapped_column(Float, nullable=False)

    # 送达时间（用户选择的时段字符串，如 "2026-12-15 18:00-19:00"）
    delivery_time: Mapped[str] = mapped_column(String(64), nullable=False)

    # 备注（可选）：用户下单时填写的送达备注，管理端取消订单时不修改此字段
    remark: Mapped[str | None] = mapped_column(Text)

    # 取消/拒单原因（可选）：管理端取消订单时填写，会展示给用户；
    # 只有 CANCELLED 状态的订单会有值，其他状态为 None
    cancel_reason: Mapped[str | None] = mapped_column(Text)

    # ---- 收货地址快照（下单时冗余保存，地址后续修改/删除不影响历史订单）----
    # 收货人、电话、完整地址文本（省市区+详细地址拼接后的展示文本）
    shipping_receiver: Mapped[str] = mapped_column(
        String(50), nullable=False, default="", server_default=""
    )
    shipping_phone: Mapped[str] = mapped_column(
        String(20), nullable=False, default="", server_default=""
    )
    shipping_address: Mapped[str] = mapped_column(
        Text, nullable=False, default="", server_default=""
    )

    # 订单状态，默认待处理，加索引便于按状态筛选
    status: Mapped[str] = mapped_column(String(20), default="PENDING", index=True)

    # ---- 支付占位字段（本期不接支付）----
    # 支付状态：UNPAID 未支付 / PAID 已支付 / REFUNDED 已退款
    pay_status: Mapped[str] = mapped_column(String(20), default="UNPAID")
    # 支付方式：可空，后续接入时存 wxpay/alipay 等
    payment_method: Mapped[str | None] = mapped_column(String(20))

    # 创建 / 更新时间
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )

    # 订单明细：级联删除，删除订单时一并删除明细
    items: Mapped[list["OrderItem"]] = relationship(
        back_populates="order", cascade="all, delete-orphan"
    )


class OrderItem(Base):
    """订单明细表（下单时对菜品的快照）。"""

    __tablename__ = "order_items"

    # 主键
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 所属订单 id
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), nullable=False)

    # 菜品 id（仅作引用，不做外键约束，避免菜品被删/下架影响历史订单）
    dish_id: Mapped[int] = mapped_column(Integer, nullable=False)

    # 菜品名称快照（下单时的名称）
    dish_name: Mapped[str] = mapped_column(String(100), nullable=False)

    # 下单时的单价快照
    unit_price: Mapped[float] = mapped_column(Float, nullable=False)

    # 数量
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    # 下单时是否扣减了库存（True=扣过，取消订单时据此精确回补）。
    # - 限库存菜品（stock 非 None）：下单成功时扣减，记为 True；
    # - 不限库存菜品（stock 为 None）：不扣减，记为 False；
    # - 历史订单迁移后默认 False：不会在取消时被错误回补库存。
    stock_deducted: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("0")
    )

    # 反向引用订单
    order: Mapped["Order"] = relationship(back_populates="items")
