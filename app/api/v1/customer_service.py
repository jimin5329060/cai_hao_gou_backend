"""
客服即时通信接口（API 路由）
============================

用户端（需登录，管理员 token 也可调用公共上传接口）：
    GET   /api/v1/customer-service/conversation          查询当前用户长期会话
    GET   /api/v1/customer-service/messages              历史消息分页
    POST  /api/v1/customer-service/messages              发送文本/图片/语音/订单卡片消息
    POST  /api/v1/customer-service/read                  标记当前会话已读
    POST  /api/v1/customer-service/ws-ticket             领取 WebSocket 短时连接票据
    POST  /api/v1/customer-service/upload                上传聊天图片
    POST  /api/v1/customer-service/upload-voice          上传聊天语音

管理端（需管理员权限，可查看与回复全部用户会话）：
    GET   /api/v1/admin/customer-service/conversations                     全部会话列表
    GET   /api/v1/admin/customer-service/conversations/{id}/messages       指定会话历史消息
    POST  /api/v1/admin/customer-service/conversations/{id}/messages       管理员回复消息
    POST  /api/v1/admin/customer-service/conversations/{id}/read           标记会话已读
    PATCH /api/v1/admin/customer-service/conversations/{id}/status         关闭/重新打开会话
    GET   /api/v1/admin/customer-service/users/{user_id}/orders            用户最近订单（侧栏展示）
"""

import logging

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import get_current_admin, get_current_user
from app.core.storage import upload_image, upload_voice
from app.models.user import User
from app.schemas.customer_service import (
    ConversationEnvelope,
    ConversationOut,
    ConversationStatusUpdate,
    MessageCreate,
    MessageOut,
    MessagePage,
    UploadOut,
    WsTicketOut,
)
from app.schemas.order import OrderOut
from app.services import customer_service as cs_service

logger = logging.getLogger(__name__)

# 聊天图片大小上限：5MB
_MAX_CHAT_IMAGE_BYTES = 5 * 1024 * 1024

# 允许的聊天图片后缀（统一小写比较）
_ALLOWED_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}

# 聊天语音大小上限：5MB（60 秒压缩语音远小于此值，留足余量）
_MAX_CHAT_VOICE_BYTES = 5 * 1024 * 1024

# 允许的聊天语音后缀（统一小写比较）
# 覆盖鸿蒙/Android/iOS 录音插件常见输出格式：AAC-M4A、MP3、WAV、OGG、WebM
_ALLOWED_VOICE_SUFFIXES = {".m4a", ".mp3", ".aac", ".wav", ".ogg", ".webm"}

# 语音后缀 → 存储时统一使用的 MIME，保证后缀与 Content-Type 一致，避免播放端解析失败
_VOICE_CONTENT_TYPE_BY_SUFFIX = {
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".aac": "audio/aac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".webm": "audio/webm",
}

# 个别客户端上传不带文件名时，按 MIME 推断后缀；键为常见的音频 MIME 别名
_VOICE_SUFFIX_BY_MIME = {
    "audio/mp4": ".m4a",
    "audio/x-m4a": ".m4a",
    "audio/mpeg": ".mp3",
    "audio/mp3": ".mp3",
    "audio/aac": ".aac",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/webm": ".webm",
}

# 用户端/公共客服路由
router = APIRouter(prefix="/customer-service", tags=["客服"])

# 管理端客服路由：整个路由挂管理员鉴权依赖
admin_router = APIRouter(
    prefix="/admin/customer-service",
    tags=["管理端-客服"],
    dependencies=[Depends(get_current_admin)],
)


@router.get(
    "/conversation",
    response_model=ConversationEnvelope,
    summary="查询当前用户客服会话",
)
async def get_my_conversation(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationEnvelope:
    """
    查询当前登录用户的长期客服会话。

    参数:
        current_user: 当前登录用户
        db: 数据库会话

    返回:
        ConversationEnvelope: 会话不存在时 conversation 为 null
    """
    return await cs_service.get_user_conversation(db, current_user)


@router.get("/messages", response_model=MessagePage, summary="当前用户客服历史消息")
async def get_my_messages(
    before_id: int | None = Query(
        default=None, ge=1, description="游标：只返回 id 小于该值的更早消息"
    ),
    limit: int = Query(default=20, ge=1, le=50, description="每页条数"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessagePage:
    """
    分页查询当前用户的客服历史消息（按时间正序返回）。

    参数:
        before_id: 可选游标，配合上拉加载更早消息
        limit: 每页条数（1~50）
        current_user: 当前登录用户
        db: 数据库会话

    返回:
        MessagePage: 消息列表与是否还有更早消息
    """
    return await cs_service.get_user_messages(
        db, current_user, before_id=before_id, limit=limit
    )


@router.post("/messages", response_model=MessageOut, summary="用户发送客服消息")
async def send_my_message(
    payload: MessageCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> MessageOut:
    """
    用户发送客服消息（文本 / 图片 / 语音 / 订单卡片）。

    首次发送时后端自动创建用户长期会话并写入系统欢迎语；
    消息落库后会通过 WebSocket 实时推送给在线管理员。

    参数:
        payload: 消息请求体
        current_user: 当前登录用户
        db: 数据库会话

    返回:
        MessageOut: 新建或幂等命中的消息
    """
    return await cs_service.send_user_message(db, current_user, payload)


@router.post("/read", response_model=ConversationOut, summary="用户标记客服消息已读")
async def mark_my_read(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    """
    用户进入客服页或收到新消息后标记当前会话已读。

    参数:
        current_user: 当前登录用户
        db: 数据库会话

    返回:
        ConversationOut: 更新后的会话
    """
    return await cs_service.mark_user_read(db, current_user)


@router.post("/ws-ticket", response_model=WsTicketOut, summary="领取客服 WebSocket 票据")
async def create_ws_ticket(
    current_user: User = Depends(get_current_user),
) -> WsTicketOut:
    """
    为当前登录用户/管理员签发 60 秒有效的客服 WebSocket 连接票据。

    参数:
        current_user: 当前登录用户（含管理员）

    返回:
        WsTicketOut: 短时 WS 票据
    """
    return cs_service.issue_ws_ticket(current_user)


@router.post("/upload", response_model=UploadOut, summary="上传客服聊天图片")
async def upload_chat_image(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> UploadOut:
    """
    上传聊天图片到对象存储，返回可访问 URL，供后续发送图片消息使用。

    用户与管理员共用此接口（管理员 token 同样通过 get_current_user 校验）。

    参数:
        file: 上传的图片文件（multipart/form-data，字段名 file）
        current_user: 当前登录用户

    返回:
        UploadOut: 图片公网访问地址

    异常:
        HTTPException: 400 类型/大小/后缀非法，502 对象存储上传失败
    """
    # 校验类型必须是图片
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="只允许上传图片文件")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > _MAX_CHAT_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail="图片大小不能超过 5MB")

    # 解析后缀，缺失时按 jpg 兜底
    suffix = ".jpg"
    if file.filename and "." in file.filename:
        suffix = "." + file.filename.rsplit(".", 1)[-1].lower()
    if suffix not in _ALLOWED_IMAGE_SUFFIXES:
        raise HTTPException(
            status_code=400, detail="仅支持 jpg、png、webp、gif 格式图片"
        )

    try:
        url = upload_image(
            data,
            content_type=file.content_type,
            suffix=suffix,
            folder="customer-service",
        )
    except Exception as exc:  # noqa: BLE001 存储层异常统一转成 502
        logger.exception("客服聊天图片上传失败")
        raise HTTPException(
            status_code=502,
            detail="图片上传失败，请检查对象存储配置（地址/密钥/存储桶）",
        ) from exc
    return UploadOut(url=url)


@router.post("/upload-voice", response_model=UploadOut, summary="上传客服聊天语音")
async def upload_chat_voice(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
) -> UploadOut:
    """
    上传聊天语音到对象存储，返回可访问 URL，供后续发送语音消息使用。

    用户与管理员共用此接口（管理员 token 同样通过 get_current_user 校验）。
    前端流程：长按录音 → 得到音频文件 → 调本接口拿 URL → 发送 msg_type=voice 消息，
    消息体需带 voice_url 与 voice_duration（秒）。

    参数:
        file: 上传的音频文件（multipart/form-data，字段名 file）
        current_user: 当前登录用户

    返回:
        UploadOut: 语音公网访问地址

    异常:
        HTTPException: 400 类型/大小/后缀非法，502 对象存储上传失败
    """
    # 校验类型必须是音频；部分客户端对 m4a/aac 会回退成 application/octet-stream，
    # 这类情况不直接拒绝，改由下面的后缀白名单把关
    content_type = (file.content_type or "").lower()
    if not (
        content_type.startswith("audio/")
        or content_type == "application/octet-stream"
    ):
        raise HTTPException(status_code=400, detail="只允许上传音频文件")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > _MAX_CHAT_VOICE_BYTES:
        raise HTTPException(status_code=400, detail="语音大小不能超过 5MB")

    # 优先按文件名后缀判断；文件名无后缀时按 MIME 推断，兼容个别客户端
    suffix = ""
    if file.filename and "." in file.filename:
        suffix = "." + file.filename.rsplit(".", 1)[-1].lower()
    if not suffix:
        suffix = _VOICE_SUFFIX_BY_MIME.get(content_type, "")
    if suffix not in _ALLOWED_VOICE_SUFFIXES:
        raise HTTPException(
            status_code=400, detail="仅支持 m4a、mp3、aac、wav、ogg、webm 格式语音"
        )

    # 用后缀对应的规范 MIME 覆盖客户端上报值，避免后缀与 Content-Type 不一致导致播放失败
    stored_content_type = _VOICE_CONTENT_TYPE_BY_SUFFIX[suffix]

    try:
        url = upload_voice(
            data,
            content_type=stored_content_type,
            suffix=suffix,
            folder="customer-service-voice",
        )
    except Exception as exc:  # noqa: BLE001 存储层异常统一转成 502
        logger.exception("客服聊天语音上传失败")
        raise HTTPException(
            status_code=502,
            detail="语音上传失败，请检查对象存储配置（地址/密钥/存储桶）",
        ) from exc
    return UploadOut(url=url)


@admin_router.get(
    "/conversations",
    response_model=list[ConversationOut],
    summary="全部客服会话列表",
)
async def list_conversations(
    db: AsyncSession = Depends(get_db),
) -> list[ConversationOut]:
    """
    查询全部用户的客服会话（管理员有权限查看所有用户聊天记录）。

    参数:
        db: 数据库会话

    返回:
        list[ConversationOut]: 按最近消息时间倒序的会话列表
    """
    return await cs_service.list_admin_conversations(db)


@admin_router.get(
    "/conversations/{conversation_id}/messages",
    response_model=MessagePage,
    summary="管理端查询会话历史消息",
)
async def list_conversation_messages(
    conversation_id: int,
    before_id: int | None = Query(
        default=None, ge=1, description="游标：只返回 id 小于该值的更早消息"
    ),
    limit: int = Query(default=20, ge=1, le=50, description="每页条数"),
    db: AsyncSession = Depends(get_db),
) -> MessagePage:
    """
    管理端分页查询指定会话的历史消息。

    参数:
        conversation_id: 会话 id
        before_id: 可选游标
        limit: 每页条数
        db: 数据库会话

    返回:
        MessagePage: 时间正序的消息列表与是否还有更早消息
    """
    return await cs_service.get_admin_messages(
        db, conversation_id, before_id=before_id, limit=limit
    )


@admin_router.post(
    "/conversations/{conversation_id}/messages",
    response_model=MessageOut,
    summary="管理员回复客服消息",
)
async def send_conversation_message(
    conversation_id: int,
    payload: MessageCreate,
    current_admin: User = Depends(get_current_admin),
    db: AsyncSession = Depends(get_db),
) -> MessageOut:
    """
    管理员向指定会话发送回复（文本 / 图片 / 语音 / 订单卡片）。

    参数:
        conversation_id: 会话 id
        payload: 消息请求体
        current_admin: 当前管理员
        db: 数据库会话

    返回:
        MessageOut: 新建或幂等命中的消息
    """
    return await cs_service.send_admin_message(
        db, current_admin, conversation_id, payload
    )


@admin_router.post(
    "/conversations/{conversation_id}/read",
    response_model=ConversationOut,
    summary="管理员标记会话已读",
)
async def mark_conversation_read(
    conversation_id: int,
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    """
    管理员查看会话后标记已读，清空管理端未读并回写用户消息已读时间。

    参数:
        conversation_id: 会话 id
        db: 数据库会话

    返回:
        ConversationOut: 更新后的会话
    """
    return await cs_service.mark_admin_read(db, conversation_id)


@admin_router.patch(
    "/conversations/{conversation_id}/status",
    response_model=ConversationOut,
    summary="关闭或重新打开会话",
)
async def change_conversation_status(
    conversation_id: int,
    payload: ConversationStatusUpdate,
    db: AsyncSession = Depends(get_db),
) -> ConversationOut:
    """
    管理员关闭或重新打开会话（用户再次发言或客服回复时自动恢复 OPEN）。

    参数:
        conversation_id: 会话 id
        payload: 目标状态
        db: 数据库会话

    返回:
        ConversationOut: 更新后的会话
    """
    return await cs_service.update_admin_conversation_status(
        db, conversation_id, payload.status
    )


@admin_router.get(
    "/users/{user_id}/orders",
    response_model=list[OrderOut],
    summary="管理端查看用户最近订单",
)
async def list_user_orders(
    user_id: int,
    limit: int = Query(default=10, ge=1, le=50, description="最多返回条数"),
    db: AsyncSession = Depends(get_db),
) -> list[OrderOut]:
    """
    查询指定用户的最近订单，供客服工作台右侧订单信息栏展示。

    参数:
        user_id: 用户 id
        limit: 最多返回条数（1~50）
        db: 数据库会话

    返回:
        list[OrderOut]: 按创建时间倒序的订单列表
    """
    return await cs_service.get_admin_user_orders(db, user_id, limit=limit)
