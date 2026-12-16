"""
安全与认证核心模块
==================

职责：
    1. 密码哈希与校验（使用 bcrypt，绝不存明文密码）
    2. JWT 的签发与解析（使用 PyJWT）
    3. 提供 FastAPI 鉴权依赖：
       - get_current_user：解析 token 得到当前登录用户
       - get_current_admin：在登录用户基础上要求管理员角色

设计说明：
    - 直接使用 bcrypt 库而非 passlib，因为 passlib 在新版 Python 上依赖的
      crypt 模块已被移除，容易出兼容问题；bcrypt 库稳定、跨版本可靠。
    - 使用 PyJWT（import jwt）而非 python-jose，轻量且维护活跃。
    - Token 载荷（payload）只放必要信息：用户 id(sub) 与角色(role)，
      不放手机号等敏感信息，减小泄露风险。
"""

from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.crud import user as crud_user
from app.models.user import User


# HTTP Bearer 认证方案：
# 它会让 Swagger 文档出现「Authorize」按钮，并在请求头要求：
#   Authorization: Bearer <token>
# auto_error=False 表示未携带 token 时不立即报错，由我们自己的依赖逻辑统一处理，
# 便于返回中文错误提示。
bearer_scheme = HTTPBearer(auto_error=False)


def _password_bytes(password: str) -> bytes:
    """
    把明文密码转成 bcrypt 可处理的字节串。

    注意：bcrypt 算法只使用前 72 字节。为兼容新旧版本 bcrypt 库
    （新版对超长输入会直接抛异常），这里统一截断到 72 字节，
    保证「加密」与「校验」时处理的是同一段数据。

    Args:
        password: 用户输入的明文密码

    Returns:
        bytes: 截断到 72 字节的 UTF-8 编码字节串
    """
    return password.encode("utf-8")[:72]


def hash_password(password: str) -> str:
    """
    对明文密码做 bcrypt 哈希，返回可存入数据库的字符串。

    Args:
        password: 明文密码

    Returns:
        str: bcrypt 哈希后的密文（形如 $2b$12$...）
    """
    # gensalt() 生成随机盐；hashpw 返回字节串，decode 后存字符串
    hashed: bytes = bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt())
    return hashed.decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """
    校验明文密码与数据库中的哈希是否匹配。

    Args:
        plain_password: 用户本次输入的明文密码
        password_hash: 数据库中存储的哈希密文

    Returns:
        bool: 匹配返回 True，否则 False
    """
    try:
        return bcrypt.checkpw(_password_bytes(plain_password), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        # 哈希格式非法等异常情况下按校验失败处理，避免抛错泄露细节
        return False


def create_access_token(user_id: int, role: str) -> str:
    """
    为用户签发 JWT 访问令牌。

    Args:
        user_id: 用户主键 id
        role:    用户角色（user / admin）

    Returns:
        str: 编码后的 JWT 字符串
    """
    # 过期时间 = 当前 UTC 时间 + 配置的有效期
    expire = datetime.now(timezone.utc) + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),  # sub 按 JWT 规范存放主体标识，这里用用户 id
        "role": role,         # 角色，便于快速鉴权（仍会以数据库为准）
        "exp": expire,        # 过期时间，PyJWT 解析时会自动校验
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def _credentials_error() -> HTTPException:
    """构造统一的 401 未授权异常，避免各处重复写相同提示。"""
    return HTTPException(
        status_code=401,
        detail="未登录或登录已失效，请重新登录",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    FastAPI 鉴权依赖：从请求头 Authorization: Bearer <token> 解析出当前用户。

    处理流程：
        1. 未携带 token -> 401
        2. 解析 token 失败/过期 -> 401
        3. 根据 token 中的 user_id 查库，用户不存在或被禁用 -> 401
        4. 校验通过，返回用户 ORM 对象

    Args:
        credentials: HTTPBearer 解析出的凭证对象（可能为 None）
        db: 数据库会话

    Returns:
        User: 当前登录用户对象

    Raises:
        HTTPException: 401 未授权
    """
    if credentials is None or not credentials.credentials:
        raise _credentials_error()

    try:
        # 解析并校验签名与过期时间；任何问题（过期、签名错）都会抛异常
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        user_id = int(payload.get("sub", ""))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise _credentials_error()

    # 以数据库为准查询用户，避免 token 中信息被伪造或用户已被删除
    user = await crud_user.get_user_by_id(db, user_id)
    if user is None or not user.is_active:
        raise _credentials_error()

    return user


async def get_current_admin(current_user: User = Depends(get_current_user)) -> User:
    """
    FastAPI 鉴权依赖：在当前登录用户基础上，要求其角色为管理员。

    用于管理端接口（菜品管理、订单管理等）。

    Args:
        current_user: 由 get_current_user 解析出的当前用户

    Returns:
        User: 当前管理员用户对象

    Raises:
        HTTPException: 403 非管理员
    """
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return current_user


# 客服 WebSocket 短时票据用途标识：与普通登录 access_token 隔离，不能互相冒用
CS_WS_TICKET_PURPOSE = "customer_service_ws"

# 客服 WebSocket 票据有效期（秒）：连接前临时签发，短时有效降低泄露风险
CS_WS_TICKET_EXPIRE_SECONDS = 60


def create_cs_ws_ticket(user_id: int, role: str) -> str:
    """
    签发客服 WebSocket 短时连接票据。

    浏览器 WebSocket 无法自定义 Authorization 请求头；为避免把长期有效的登录 token
    放进 URL 查询串被日志记录，客户端先通过带鉴权头的 REST 接口领取一个 60 秒有效的
    短时票据，再用于建立 WebSocket 连接。票据载荷带 purpose 字段，只能在客服 WS
    握手时校验通过，不能当作普通接口的 access_token 使用。

    Args:
        user_id: 当前登录用户（或管理员）主键 id
        role: 用户角色：user / admin

    Returns:
        str: 编码后的短时 JWT 票据
    """
    expire = datetime.now(timezone.utc) + timedelta(
        seconds=CS_WS_TICKET_EXPIRE_SECONDS
    )
    payload = {
        "sub": str(user_id),
        "role": role,
        "purpose": CS_WS_TICKET_PURPOSE,
        "exp": expire,
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_cs_ws_ticket(ticket: str) -> tuple[int, str] | None:
    """
    校验并解析客服 WebSocket 短时票据。

    Args:
        ticket: 客户端连接 WS 时携带的票据字符串

    Returns:
        tuple[int, str] | None: 校验通过返回 (user_id, role)，失败返回 None
    """
    if not ticket:
        return None
    try:
        payload = jwt.decode(
            ticket,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
        )
        # 必须带正确的 purpose，防止普通 access_token 直接当 WS 票据使用
        if payload.get("purpose") != CS_WS_TICKET_PURPOSE:
            return None
        user_id = int(payload.get("sub", ""))
        role = str(payload.get("role", ""))
        if role not in {"user", "admin"}:
            return None
        return user_id, role
    except (jwt.PyJWTError, ValueError, TypeError):
        return None
