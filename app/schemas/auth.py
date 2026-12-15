"""
认证相关的请求/响应模型（Pydantic Schemas）
==========================================

职责：
    定义注册、登录接口的入参结构，以及返回给客户端的用户信息、
    Token 数据结构。Pydantic 会自动做类型校验，入参不合法时
    FastAPI 直接返回 422，无需在业务代码里手写校验。

约定：
    - 以 `In` 结尾：请求入参模型（客户端提交的数据）
    - 以 `Out` 结尾：响应模型（返回给客户端的数据）
    - 响应模型中绝不包含密码哈希等敏感字段
"""

from pydantic import BaseModel, ConfigDict, Field


class RegisterIn(BaseModel):
    """注册请求体。"""

    # 手机号：限定 11~20 位，作为登录账号
    phone: str = Field(min_length=11, max_length=20, description="手机号")
    # 密码：最少 6 位；实际存储的是其哈希值
    password: str = Field(min_length=6, max_length=128, description="密码")
    # 昵称：可选
    nickname: str | None = Field(default=None, max_length=50, description="昵称")


class LoginIn(BaseModel):
    """登录请求体。"""

    phone: str = Field(description="手机号")
    password: str = Field(description="密码")


class TokenOut(BaseModel):
    """登录/注册成功后的返回体，包含 JWT。"""

    access_token: str = Field(description="JWT 访问令牌")
    token_type: str = Field(default="bearer", description="令牌类型，固定 bearer")


class ProfileUpdateIn(BaseModel):
    """修改当前用户个人资料的请求体。"""

    # 昵称：必填，去除首尾空白后长度 1~50 个字符（与数据库 nickname 字段上限一致）
    nickname: str = Field(min_length=1, max_length=50, description="昵称")


class UserOut(BaseModel):
    """
    用户信息返回体（不含密码哈希）。

    model_config 的 from_attributes=True 允许直接从 ORM 对象
    （User 实例）转换成本模型，省去手动逐字段赋值。
    """

    model_config = ConfigDict(from_attributes=True)

    id: int
    phone: str
    nickname: str | None
    avatar: str | None = None
    role: str
