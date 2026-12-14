"""
订单相关的请求/响应模型（Pydantic Schemas）
==========================================

包含：
    - OrderStatus  : 订单 6 态的字面量类型，供校验与文档展示
    - OrderItemCreate : 下单时单个菜品明细（菜品 id + 数量）
    - OrderCreate     : 下单请求体
    - OrderStatusUpdate : 管理端修改状态请求体
    - OrderItemOut / OrderOut : 订单返回体
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# 订单 6 态（顺序即正常流转顺序）
OrderStatus = Literal[
    "PENDING",      # 待处理
    "ACCEPTED",     # 已接单
    "PREPARING",    # 备货中
    "DELIVERING",   # 配送中
    "COMPLETED",    # 已完成
    "CANCELLED",    # 已取消
]


class OrderItemCreate(BaseModel):
    """下单请求中的单个菜品明细。"""

    dish_id: int = Field(description="菜品 id")
    quantity: int = Field(gt=0, description="数量，必须大于 0")


class OrderCreate(BaseModel):
    """
    下单请求体。

    注意：不含 user_id —— 下单用户从 JWT 中解析，防止越权替他人下单。
    """

    # 至少包含一个菜品
    items: list[OrderItemCreate] = Field(min_length=1, description="菜品明细列表")
    delivery_time: str = Field(max_length=64, description="送达时间/时段")
    remark: str | None = Field(default=None, description="备注")


class OrderStatusUpdate(BaseModel):
    """管理端修改订单状态请求体。"""

    status: OrderStatus = Field(description="目标状态")


class OrderItemOut(BaseModel):
    """订单明细返回体。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    dish_id: int
    dish_name: str
    unit_price: float
    quantity: int


class OrderOut(BaseModel):
    """订单返回体（含明细列表）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    total_amount: float
    delivery_time: str
    remark: str | None
    status: str
    pay_status: str
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemOut]
