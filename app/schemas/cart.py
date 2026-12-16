"""
购物车相关请求/响应模型（Pydantic Schemas）
==========================================

约定：
    - In / Create / Update 结尾为请求入参
    - Out 结尾为响应出参

重要说明：
    购物车本身只存 dish_id + quantity，但返回给 App 时会附带实时菜品信息，
    这样价格变动、下架、删除都能在购物车页直接体现，无需 App 自己缓存价格。
"""

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.dish import DishOut

# 单条购物车数量上限，避免误操作输入超大数字
MAX_CART_QUANTITY = 999
# 结算备注上限（与 App 输入框 maxLength 保持一致）
MAX_REMARK_LENGTH = 300


class CartItemCreate(BaseModel):
    """加入购物车请求体。"""

    dish_id: int = Field(gt=0, description="菜品 id")
    # 默认加 1 份；服务端会与已有数量累加后再校验库存
    quantity: int = Field(default=1, gt=0, le=MAX_CART_QUANTITY, description="加购数量")


class CartItemUpdate(BaseModel):
    """修改购物车数量请求体（覆盖式设置，不是累加）。"""

    quantity: int = Field(gt=0, le=MAX_CART_QUANTITY, description="目标数量")


class CartItemOut(BaseModel):
    """购物车条目返回体（菜品信息为实时数据）。"""

    model_config = ConfigDict(from_attributes=True)

    dish_id: int
    quantity: int
    # 菜品正常时为实时菜品详情；已下架/已删除时为 None
    dish: DishOut | None = None
    # 菜品失效标记：App 展示为「已下架/已不存在」，并禁止随单结算
    invalid: bool = False
    invalid_reason: str | None = None
    # 小计 = 实时单价 × 数量；失效条目按 0 计算
    line_total: float = 0.0


class CartOut(BaseModel):
    """整个购物车的返回体（含汇总金额）。"""

    items: list[CartItemOut]
    # 只统计有效菜品的总件数
    total_quantity: int = 0
    # 只统计有效菜品的合计金额
    total_amount: float = 0.0
    # 失效条目数（下架或删除），> 0 时 App 应提示用户先移除
    invalid_count: int = 0


class CartCheckoutCreate(BaseModel):
    """从购物车结算下单请求体。"""

    delivery_time: str = Field(max_length=64, description="送达时间/时段")
    # 备注最多 300 字，与 App 输入框及服务层校验一致
    remark: str | None = Field(default=None, max_length=MAX_REMARK_LENGTH, description="备注")
    # 收货地址 id：必填，且必须属于当前结算用户（由 service 层校验并落快照）
    address_id: int = Field(gt=0, description="收货地址 id（必填，须为当前用户的地址）")
