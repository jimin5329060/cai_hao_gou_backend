"""
用户数据模型
============

对应数据库表 users，存储注册用户的账号信息。

字段说明：
    id           主键，自增
    phone        手机号，唯一，作为登录账号
    password_hash 密码哈希（bcrypt 加密后的密文，绝不存明文）
    nickname     昵称，可选
    avatar       头像地址，对象存储返回的可访问 URL，可选
    role         角色：普通用户 user / 管理员 admin
    is_active    是否启用，禁用后无法登录（逻辑删除/封禁）
    created_at   创建时间，由数据库自动填充
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, String, func
from sqlalchemy.orm import Mapped, mapped_column

# 所有模型都继承统一声明的 Base
from app.core.database import Base


class User(Base):
    """用户表模型。"""

    # 数据库中的表名
    __tablename__ = "users"

    # 主键：自增整数
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 手机号：登录账号，唯一且加索引，便于按手机号快速查询
    phone: Mapped[str] = mapped_column(
        String(20), unique=True, nullable=False, index=True
    )

    # 密码哈希：存 bcrypt 密文，长度给到 200 足够（bcrypt 输出约 60 字符）
    password_hash: Mapped[str] = mapped_column(String(200), nullable=False)

    # 昵称：可空
    nickname: Mapped[str | None] = mapped_column(String(50))

    # 头像地址：存放对象存储返回的公开访问 URL；未上传头像时为空
    avatar: Mapped[str | None] = mapped_column(String(500))

    # 角色：默认普通用户；管理员由初始化脚本创建
    role: Mapped[str] = mapped_column(String(10), default="user", nullable=False)

    # 是否启用：默认启用；设为 False 表示封禁，登录时会被拦截
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # 创建时间：由数据库在插入时自动填充当前时间
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
