"""
收货地址相关请求/响应模型（Pydantic Schemas）
============================================

包含：
    - AddressCreate : 新增地址请求体
    - AddressUpdate : 编辑地址请求体（全部字段可选，只更新传入的字段）
    - AddressOut    : 地址返回体

约定：
    - user_id 不接受客户端传入，从 JWT 解析，防止越权操作他人地址；
    - is_default 可由客户端在新增/编辑时指定，业务层保证一个用户至多一条默认；
    - 手机号做基本格式校验（中国大陆 11 位），tag 限制在常见标签内。
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

# 允许的地址标签（主流 App 常见标签）
ALLOWED_TAGS = {"家", "公司", "学校", "其他"}


class AddressCreate(BaseModel):
    """新增收货地址请求体。"""

    receiver: str = Field(min_length=1, max_length=50, description="收货人姓名")
    phone: str = Field(min_length=11, max_length=20, description="收货人手机号")
    province: str = Field(min_length=1, max_length=50, description="省/直辖市")
    city: str = Field(min_length=1, max_length=50, description="城市")
    district: str = Field(min_length=1, max_length=50, description="区/县")
    detail: str = Field(min_length=1, max_length=200, description="详细地址")
    tag: str | None = Field(default=None, max_length=20, description="地址标签")
    is_default: bool = Field(default=False, description="是否设为默认地址")

    @field_validator("receiver", "detail", "province", "city", "district")
    @classmethod
    def strip_text(cls, value: str) -> str:
        """去除首尾空白，避免全是空格的有效载荷写入数据库。"""
        return value.strip()

    @field_validator("tag")
    @classmethod
    def normalize_tag(cls, value: str | None) -> str | None:
        """标签去空格；空串视为 None；非约定标签统一归为「其他」。"""
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        return value if value in ALLOWED_TAGS else "其他"

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str) -> str:
        """手机号去空格并做大陆 11 位数字的基本校验。"""
        value = value.strip()
        if len(value) != 11 or not value.isdigit():
            raise ValueError("收货人手机号必须是 11 位数字")
        return value


class AddressUpdate(BaseModel):
    """编辑收货地址请求体（字段可选，只更新传入项）。"""

    receiver: str | None = Field(default=None, min_length=1, max_length=50)
    phone: str | None = Field(default=None, min_length=11, max_length=20)
    province: str | None = Field(default=None, min_length=1, max_length=50)
    city: str | None = Field(default=None, min_length=1, max_length=50)
    district: str | None = Field(default=None, min_length=1, max_length=50)
    detail: str | None = Field(default=None, min_length=1, max_length=200)
    tag: str | None = Field(default=None, max_length=20)
    is_default: bool | None = Field(default=None)

    @field_validator("receiver", "detail", "province", "city", "district")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        """去首尾空白；空串视为未提供，避免写入空值。"""
        if value is None:
            return None
        value = value.strip()
        return value or None

    @field_validator("phone")
    @classmethod
    def normalize_phone(cls, value: str | None) -> str | None:
        """手机号去空格并校验 11 位数字。"""
        if value is None:
            return None
        value = value.strip()
        if len(value) != 11 or not value.isdigit():
            raise ValueError("收货人手机号必须是 11 位数字")
        return value

    @field_validator("tag")
    @classmethod
    def normalize_tag(cls, value: str | None) -> str | None:
        """标签归一化，规则同 AddressCreate。"""
        if value is None:
            return None
        value = value.strip()
        if not value:
            return None
        return value if value in ALLOWED_TAGS else "其他"


class AddressOut(BaseModel):
    """收货地址返回体。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    receiver: str
    phone: str
    province: str
    city: str
    district: str
    detail: str
    tag: str | None
    is_default: bool
    created_at: datetime
    updated_at: datetime

    @property
    def full_address(self) -> str:
        """省市区 + 详细地址拼接的完整地址文本（供展示）。"""
        return f"{self.province}{self.city}{self.district}{self.detail}"
