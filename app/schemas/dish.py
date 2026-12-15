"""
菜品相关的请求/响应模型（Pydantic Schemas）
==========================================

约定同认证模块：
    - 以 In 结尾：请求入参
    - 以 Out 结尾：响应出参
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DishCreate(BaseModel):
    """上架菜品请求体。"""

    # 菜品名称，必填
    name: str = Field(max_length=100, description="菜品名称")
    # 图片 URL，可选（可先上架后补图）
    image: str | None = Field(default=None, max_length=500, description="图片地址")
    # 价格，必须大于 0
    price: float = Field(gt=0, description="价格（元）")
    # 售卖单位，默认「份」；不限制固定枚举，便于管理端自定义单位（如 把/提）
    unit: str = Field(default="份", min_length=1, max_length=10, description="售卖单位（如斤/份/盒）")
    # 每单位净含量（克），可选；单位为「斤」时 CRUD 会固定写成 500
    weight_g: int | None = Field(
        default=None, ge=1, le=99999, description="每单位净含量（克）"
    )
    # 分类，可选
    category: str | None = Field(default=None, max_length=50, description="分类")
    # 描述，可选
    description: str | None = Field(default=None, description="描述")
    # 库存，可选
    stock: int | None = Field(default=None, ge=0, description="库存")

    @field_validator("unit")
    @classmethod
    def _strip_unit(cls, value: str) -> str:
        """
        去除售卖单位首尾空白并拒绝纯空白值。

        管理端通过输入框自定义单位时可能带入空格，
        统一在入参阶段清洗，避免「 斤 」与「斤」被当成两个单位。
        """
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("单位不能为空")
        return cleaned


class DishUpdate(BaseModel):
    """
    编辑菜品请求体。

    所有字段均为可选：客户端只传需要修改的字段，
    未传的字段保持原值（配合 model_dump(exclude_unset=True) 使用）。
    """

    name: str | None = Field(default=None, max_length=100)
    image: str | None = Field(default=None, max_length=500)
    price: float | None = Field(default=None, gt=0)
    # 售卖单位：可选；显式传 null 或空白视为非法（传了就必须有值）
    unit: str | None = Field(default=None, min_length=1, max_length=10)
    # 每单位净含量（克）：可选；显式传 null 表示清空克重
    weight_g: int | None = Field(default=None, ge=1, le=99999)
    category: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None)
    stock: int | None = Field(default=None, ge=0)

    @field_validator("unit")
    @classmethod
    def _strip_optional_unit(cls, value: str | None) -> str | None:
        """
        编辑时清洗单位并拒绝 null/纯空白。

        未传 unit 时该字段不会进入校验；一旦显式传入，
        就必须是去空白后的非空字符串，防止把数据库非空列写成 null。
        """
        if value is None:
            raise ValueError("单位不能为空")
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("单位不能为空")
        return cleaned


class DishOut(DishCreate):
    """
    菜品返回体。

    继承 DishCreate 的字段，再补充 id、is_active、时间等只读字段。
    from_attributes=True 允许直接从 ORM 对象转换。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class DishStatusUpdate(BaseModel):
    """上下架状态更新请求体。"""

    # 是否上架：True 表示上架（含下架后重新上架），False 表示下架
    is_active: bool = Field(description="是否上架")
