"""
认证接口（API 路由）
====================

提供：
    POST /api/v1/auth/register   注册
    POST /api/v1/auth/login      登录
    GET  /api/v1/auth/me         获取当前登录用户信息（用于验证 token 是否有效）

说明：
    接口只负责接收请求、调用 service、返回响应；
    业务逻辑放在 services/auth.py，保持接口层轻量。
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.auth import LoginIn, RegisterIn, TokenOut, UserOut
from app.services import auth as auth_service

# 统一前缀 /auth，标签用于 Swagger 文档分组
router = APIRouter(prefix="/auth", tags=["认证"])


@router.post("/register", response_model=TokenOut, summary="用户注册")
async def register(
    payload: RegisterIn,
    db: AsyncSession = Depends(get_db),
) -> TokenOut:
    """
    注册新用户，成功后直接返回 JWT，客户端可视为已登录。

    Args:
        payload: 注册参数（手机号、密码、昵称）
        db: 数据库会话（依赖注入）

    Returns:
        TokenOut: access_token 等
    """
    return await auth_service.register(db, payload)


@router.post("/login", response_model=TokenOut, summary="用户登录")
async def login(
    payload: LoginIn,
    db: AsyncSession = Depends(get_db),
) -> TokenOut:
    """
    账号密码登录，成功后返回 JWT。

    Args:
        payload: 登录参数（手机号、密码）
        db: 数据库会话（依赖注入）

    Returns:
        TokenOut: access_token 等
    """
    return await auth_service.login(db, payload)


@router.get("/me", response_model=UserOut, summary="获取当前登录用户")
async def read_me(current_user: User = Depends(get_current_user)) -> User:
    """
    返回当前 token 对应的用户信息。

    该接口需要携带 Authorization: Bearer <token>，
    主要用于前端验证登录态是否有效，也可用于展示个人资料。

    Args:
        current_user: 由鉴权依赖解析出的当前用户

    Returns:
        UserOut: 当前用户信息（不含密码）
    """
    return current_user
