"""
用户数据访问层（CRUD）
======================

职责：
    封装所有针对 User 表的数据库操作，业务层（services）与接口层（api）
    只调用这里的函数，不直接写 SQL/查询语句，便于复用与维护。

约定：
    每个函数都显式接收 AsyncSession，不持有全局会话，
    保证会话生命周期由调用方（依赖注入的 get_db）管理。
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User


async def get_user_by_id(db: AsyncSession, user_id: int) -> User | None:
    """
    按主键 id 查询用户。

    Args:
        db: 数据库会话
        user_id: 用户主键

    Returns:
        User | None: 找到返回用户对象，否则返回 None
    """
    # db.get 按主键查询，效率高且语法最简
    return await db.get(User, user_id)


async def get_user_by_phone(db: AsyncSession, phone: str) -> User | None:
    """
    按手机号查询用户（登录、注册查重时使用）。

    Args:
        db: 数据库会话
        phone: 手机号

    Returns:
        User | None: 找到返回用户对象，否则返回 None
    """
    result = await db.execute(select(User).where(User.phone == phone))
    # scalar_one_or_none：最多返回一条，没有则 None
    return result.scalar_one_or_none()


async def create_user(
    db: AsyncSession,
    phone: str,
    password_hash: str,
    nickname: str | None = None,
    role: str = "user",
) -> User:
    """
    创建新用户并落库。

    Args:
        db: 数据库会话
        phone: 手机号
        password_hash: 已哈希的密码（由 security.hash_password 生成）
        nickname: 昵称，可选
        role: 角色，默认普通用户；初始化管理员时传 "admin"

    Returns:
        User: 新建并已刷新（含自增 id、创建时间）的用户对象
    """
    user = User(
        phone=phone,
        password_hash=password_hash,
        nickname=nickname,
        role=role,
    )
    db.add(user)
    await db.commit()
    # 提交后刷新，拿到数据库生成的 id、created_at 等字段
    await db.refresh(user)
    return user


async def update_nickname(db: AsyncSession, user: User, nickname: str) -> User:
    """
    更新用户昵称并落库。

    Args:
        db: 数据库会话
        user: 已从数据库查出的用户 ORM 对象（由鉴权依赖提供）
        nickname: 已经过去除首尾空白的昵称

    Returns:
        User: 更新并刷新后的用户对象
    """
    user.nickname = nickname
    await db.commit()
    await db.refresh(user)
    return user


async def update_avatar(db: AsyncSession, user: User, avatar: str) -> User:
    """
    更新用户头像地址并落库。

    Args:
        db: 数据库会话
        user: 已从数据库查出的用户 ORM 对象（由鉴权依赖提供）
        avatar: 对象存储返回的头像公开访问 URL

    Returns:
        User: 更新并刷新后的用户对象
    """
    user.avatar = avatar
    await db.commit()
    await db.refresh(user)
    return user
