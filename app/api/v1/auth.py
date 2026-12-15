"""
认证接口（API 路由）
====================

提供：
    POST  /api/v1/auth/register     注册
    POST  /api/v1/auth/login        登录
    GET   /api/v1/auth/me           获取当前登录用户信息（用于验证 token 是否有效）
    PATCH /api/v1/auth/me           修改当前登录用户资料（昵称）
    POST  /api/v1/auth/me/avatar    上传当前登录用户头像

说明：
    接口只负责接收请求、调用 service、返回响应；
    业务逻辑放在 services/auth.py，保持接口层轻量。
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_user
from app.core.storage import upload_image
from app.models.user import User
from app.schemas.auth import (
    LoginIn,
    ProfileUpdateIn,
    RegisterIn,
    TokenOut,
    UserOut,
)
from app.services import auth as auth_service

logger = logging.getLogger(__name__)

# 头像大小上限：5MB，避免上传超大原图占用带宽与存储
_MAX_AVATAR_BYTES = 5 * 1024 * 1024

# 允许的头像文件后缀（统一小写比较）
_ALLOWED_AVATAR_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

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


@router.patch("/me", response_model=UserOut, summary="修改当前用户资料")
async def update_me(
    payload: ProfileUpdateIn,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    修改当前登录用户的个人资料（当前仅支持昵称）。

    Args:
        payload: 个人资料修改入参（昵称）
        current_user: 由鉴权依赖解析出的当前用户
        db: 数据库会话（依赖注入）

    Returns:
        UserOut: 更新后的用户信息
    """
    return await auth_service.update_profile(db, current_user, payload)


@router.post("/me/avatar", response_model=UserOut, summary="上传当前用户头像")
async def upload_me_avatar(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    上传当前登录用户的头像到对象存储，并更新用户头像地址。

    流程：
        1. 校验文件类型必须是图片，且大小不超过 5MB
        2. 校验文件后缀在白名单内（jpg/jpeg/png/webp/gif）
        3. 上传到对象存储 avatars/ 目录拿到可访问 URL
        4. 把 URL 写入当前用户记录并返回最新用户信息

    Args:
        file: 上传的头像文件（multipart/form-data，字段名 file）
        current_user: 由鉴权依赖解析出的当前用户
        db: 数据库会话（依赖注入）

    Returns:
        UserOut: 更新头像后的用户信息

    Raises:
        HTTPException: 400 文件类型/大小/后缀不合法，502 对象存储上传失败
    """
    # 校验：必须是图片类型
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="只允许上传图片文件")

    # 读取文件内容并校验大小（先读入内存，头像已由客户端压缩，5MB 足够）
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > _MAX_AVATAR_BYTES:
        raise HTTPException(status_code=400, detail="图片大小不能超过 5MB")

    # 从原始文件名提取后缀，未带后缀时按 jpg 处理
    suffix = ".jpg"
    if file.filename and "." in file.filename:
        suffix = "." + file.filename.rsplit(".", 1)[-1].lower()
    if suffix not in _ALLOWED_AVATAR_SUFFIXES:
        raise HTTPException(
            status_code=400, detail="仅支持 jpg、png、webp、gif 格式图片"
        )

    # 上传到对象存储的 avatars 目录；失败时返回明确错误，避免笼统 500
    try:
        url = upload_image(
            data,
            content_type=file.content_type,
            suffix=suffix,
            folder="avatars",
        )
    except Exception as exc:  # noqa: BLE001  存储层异常统一转成 502
        logger.exception("头像上传失败")
        raise HTTPException(
            status_code=502,
            detail="头像上传失败，请检查对象存储配置（地址/密钥/存储桶）",
        ) from exc

    return await auth_service.update_avatar(db, current_user, url)
