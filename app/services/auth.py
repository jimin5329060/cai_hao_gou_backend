"""
认证业务逻辑层
==============

职责：
    实现注册、登录的业务规则（如手机号查重、密码校验、禁用判断），
    API 层只做参数接收与返回，具体逻辑集中在这里，便于测试与复用。
"""

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_access_token, hash_password, verify_password
from app.crud import user as crud_user
from app.models.user import User
from app.schemas.auth import LoginIn, ProfileUpdateIn, RegisterIn, TokenOut


async def register(db: AsyncSession, payload: RegisterIn) -> TokenOut:
    """
    用户注册。

    流程：
        1. 检查手机号是否已被注册，已注册则报错
        2. 对密码做哈希
        3. 创建用户
        4. 直接签发 token 返回，注册后即处于登录态

    Args:
        db: 数据库会话
        payload: 注册入参（手机号、密码、昵称）

    Returns:
        TokenOut: 含 access_token 的响应

    Raises:
        HTTPException: 400 手机号已注册
    """
    # 查重：手机号唯一
    if await crud_user.get_user_by_phone(db, payload.phone) is not None:
        raise HTTPException(status_code=400, detail="该手机号已注册")

    # 哈希密码后创建用户
    user = await crud_user.create_user(
        db,
        phone=payload.phone,
        password_hash=hash_password(payload.password),
        nickname=payload.nickname,
    )
    # 注册成功直接返回 token
    return TokenOut(access_token=create_access_token(user.id, user.role))


async def login(db: AsyncSession, payload: LoginIn) -> TokenOut:
    """
    用户登录。

    流程：
        1. 按手机号查用户，不存在则统一提示账号或密码错误（不暴露账号是否存在）
        2. 校验密码
        3. 检查账号是否被禁用
        4. 签发 token

    Args:
        db: 数据库会话
        payload: 登录入参（手机号、密码）

    Returns:
        TokenOut: 含 access_token 的响应

    Raises:
        HTTPException: 401 账号或密码错误；403 账号被禁用
    """
    user = await crud_user.get_user_by_phone(db, payload.phone)

    # 用户不存在或密码错误时返回同样的提示，避免被用来探测手机号是否注册
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(status_code=401, detail="手机号或密码错误")

    if not user.is_active:
        raise HTTPException(status_code=403, detail="账号已被禁用")

    return TokenOut(access_token=create_access_token(user.id, user.role))


async def update_profile(
    db: AsyncSession, user: User, payload: ProfileUpdateIn
) -> User:
    """
    修改当前用户的个人资料（当前仅支持昵称）。

    流程：
        1. 去掉昵称首尾空白，避免保存纯空格昵称
        2. 校验去除空白后不能为空
        3. 更新数据库并返回最新用户信息

    Args:
        db: 数据库会话
        user: 当前登录用户（由鉴权依赖解析）
        payload: 个人资料修改入参

    Returns:
        User: 更新后的用户对象

    Raises:
        HTTPException: 400 昵称为空
    """
    nickname = payload.nickname.strip()
    if not nickname:
        raise HTTPException(status_code=400, detail="昵称不能为空")
    return await crud_user.update_nickname(db, user, nickname)


async def update_avatar(db: AsyncSession, user: User, avatar_url: str) -> User:
    """
    保存用户的新头像地址。

    图片文件本身由接口层校验并上传到对象存储，这里只负责把返回的 URL
    写入用户记录，保持业务层与存储细节解耦。

    Args:
        db: 数据库会话
        user: 当前登录用户（由鉴权依赖解析）
        avatar_url: 对象存储返回的头像公开访问 URL

    Returns:
        User: 更新后的用户对象
    """
    return await crud_user.update_avatar(db, user, avatar_url)
