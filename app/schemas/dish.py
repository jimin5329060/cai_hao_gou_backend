"""
菜品相关的请求/响应模型（Pydantic Schemas）
==========================================

约定同认证模块：
    - 以 In 结尾：请求入参
    - 以 Out 结尾：响应出参
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class DishCreate(BaseModel):
    """上架菜品请求体。"""

    # 菜品名称，必填
    name: str = Field(max_length=100, description="菜品名称")
    # 图片 URL，可选（可先上架后补图）
    image: str | None = Field(default=None, max_length=500, description="图片地址")
    # 价格，必须大于 0
    price: float = Field(gt=0, description="价格（元）")
    # 分类，可选
    category: str | None = Field(default=None, max_length=50, description="分类")
    # 描述，可选
    description: str | None = Field(default=None, description="描述")
    # 库存，可选
    stock: int | None = Field(default=None, ge=0, description="库存")


class DishUpdate(BaseModel):
    """
    编辑菜品请求体。

    所有字段均为可选：客户端只传需要修改的字段，
    未传的字段保持原值（配合 model_dump(exclude_unset=True) 使用）。
    """

    name: str | None = Field(default=None, max_length=100)
    image: str | None = Field(default=None, max_length=500)
    price: float | None = Field(default=None, gt=0)
    category: str | None = Field(default=None, max_length=50)
    description: str | None = Field(default=None)
    stock: int | None = Field(default=None, ge=0)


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
