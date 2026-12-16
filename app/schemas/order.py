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

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

# 北京时间相对 UTC 的偏移：后端 SQLite 的 func.now()/CURRENT_TIMESTAMP 写入的是 UTC 时间，
# 而服务器与用户都在中国（UTC+8），展示层又把返回的时间当本地时间直接显示，
# 两位相加导致 App/管理端看到的时间比实际早 8 小时。故在返回层统一 +8 小时换算成北京时间。
BEIJING_OFFSET = timedelta(hours=8)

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
    注意：不含收货信息文本 —— 收货地址只传 address_id，服务端按 id 查库并校验归属，
          再把收货人/电话/完整地址落成快照写入订单，防止客户端伪造收货信息。
    """

    # 至少包含一个菜品
    items: list[OrderItemCreate] = Field(min_length=1, description="菜品明细列表")
    delivery_time: str = Field(max_length=64, description="送达时间/时段")
    remark: str | None = Field(default=None, description="备注")
    # 收货地址 id：必填，且必须属于当前下单用户（由 service 层校验）
    address_id: int = Field(gt=0, description="收货地址 id（必填，须为当前用户的地址）")


class OrderStatusUpdate(BaseModel):
    """
    管理端修改订单状态请求体。

    字段说明：
        - status：目标状态（6 态枚举）。
        - cancel_reason：拒单/取消原因，仅当 status 为 CANCELLED 时必填；
          其他状态可忽略。后端会在业务层进一步校验非空，并对内容做 strip 去空格。
          该字段独立于用户下单备注 remark，不会覆盖用户填写的送达备注。
    """

    status: OrderStatus = Field(description="目标状态")
    # 取消/拒单原因：默认 None，长度上限 200，防止超长文本写入
    cancel_reason: str | None = Field(
        default=None, max_length=200, description="取消/拒单原因，status=CANCELLED 时必填"
    )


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

    # 订单号：按北京时间当天日期 + 当日序号生成，如 202612160001。
    # 旧库回填前可能为空，前端按兜底展示自增 id。
    order_no: str | None = None
    id: int
    user_id: int
    total_amount: float
    delivery_time: str
    remark: str | None
    # 取消/拒单原因：仅 CANCELLED 订单有值，App/管理端据此展示给用户
    cancel_reason: str | None
    # 收货信息快照：下单时从地址复制而来，后续地址改动/删除不影响历史订单。
    # 历史订单这些字段可能为空串，前端需按空串兜底展示。
    shipping_receiver: str = ""
    shipping_phone: str = ""
    shipping_address: str = ""
    status: str
    pay_status: str
    created_at: datetime
    updated_at: datetime
    items: list[OrderItemOut]

    @field_serializer("created_at", "updated_at")
    def to_beijing_time(self, value: datetime) -> datetime:
        """
        把 UTC 时间换算成北京时间后再返回给前端。

        背景：数据库中 created_at / updated_at 由 func.now() 写入，SQLite 存的是 UTC 时间；
        服务器本地时区为北京时间（UTC+8），App 与管理端都把返回的时间当本地时间直接展示，
        因此不加处理会显示得比实际早 8 小时。

        这里在返回层统一 +8 小时：
        - 只影响对外返回值，不改数据库里已存的时间戳，历史/新数据一视同仁；
        - 用 field_serializer 而非在 service 里改，保证所有返回 OrderOut 的接口
          （用户订单列表、下单、结算、管理端列表/详情/改状态）自动一致；
        - 字段为非空 datetime，value 理论上不会是 None，仍做兜底避免异常。

        Args:
            value: 数据库读出的 UTC 时间

        Returns:
            datetime: 加 8 小时后的北京时间（仍为 naive datetime，格式不变）
        """
        if value is None:
            return value
        return value + BEIJING_OFFSET
