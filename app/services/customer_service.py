"""
客服即时通信业务服务
====================

职责：
    1. 用户端会话查询、历史消息分页、发送文本/图片/语音/订单卡片、标记已读；
    2. 管理端全部会话列表、历史消息、回复消息、关闭/重新打开会话；
    3. 消息落库后更新会话摘要与未读数，并通过 ws_manager 实时推送给对端；
    4. 组装带用户资料的会话返回体与带订单详情的消息返回体。

设计约定：
    - 每个用户只有一条长期会话（Conversation.user_id 唯一）；
    - 用户首次发送消息时创建会话并写入一条系统欢迎语；
    - 客服回复或用户再次发言时，已关闭的会话自动恢复 OPEN；
    - 消息以数据库为准，WebSocket 只做实时通知，断线不影响消息持久化。
"""

import json
import logging
import random
from datetime import datetime
from typing import Any

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import create_cs_ws_ticket
from app.crud import customer_service as crud_cs
from app.crud import order as crud_order
from app.models.customer_service import Conversation, Message, utcnow
from app.models.user import User
from app.schemas.customer_service import (
    ConversationEnvelope,
    ConversationOut,
    MessageCreate,
    MessageOut,
    MessagePage,
    WsTicketOut,
)
from app.schemas.order import OrderOut
from app.services.customer_service_ws import ws_manager

logger = logging.getLogger(__name__)

# 用户首次创建会话时写入的系统欢迎语
WELCOME_MESSAGE = "您好，欢迎咨询菜好购客服，请问有什么可以帮您？"

# 会话列表最近消息预览截断长度
PREVIEW_MAX_LENGTH = 80


def _preview_text(payload: MessageCreate) -> str:
    """
    生成会话列表中最近一条消息的预览文本。

    参数:
        payload: 发送消息请求体

    返回:
        str: 文本消息截断原文 / [图片] / [语音] / [订单卡片]
    """
    if payload.msg_type == "image":
        return "[图片]"
    if payload.msg_type == "voice":
        return "[语音]"
    if payload.msg_type == "order":
        return "[订单卡片]"
    text = (payload.content or "").strip().replace("\n", " ")
    if len(text) > PREVIEW_MAX_LENGTH:
        return text[:PREVIEW_MAX_LENGTH] + "…"
    return text


def _validate_order_for_user(order: Any, user_id: int, *, admin_side: bool) -> None:
    """
    校验订单卡片消息引用的订单是否存在且归属正确。

    参数:
        order: 已查询到的订单对象或 None
        user_id: 会话所属用户 id
        admin_side: 是否由管理端发送

    异常:
        HTTPException: 订单不存在返回 404；订单不属于该用户返回 400
    """
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")
    if order.user_id != user_id:
        if admin_side:
            raise HTTPException(status_code=400, detail="只能发送该用户自己的订单")
        raise HTTPException(status_code=400, detail="订单不属于当前用户")


async def _build_message_out(
    db: AsyncSession, message: Message
) -> MessageOut:
    """
    把消息 ORM 对象序列化为 MessageOut（订单卡片实时附带订单详情）。

    参数:
        db: 数据库会话
        message: 消息 ORM 对象

    返回:
        MessageOut: 返回给客户端的消息模型
    """
    order_out: OrderOut | None = None
    if message.msg_type == "order" and message.order_id is not None:
        orders = await crud_cs.get_orders_by_ids(db, {message.order_id})
        order = orders.get(message.order_id)
        if order is not None:
            order_out = OrderOut.model_validate(order)
    base = MessageOut.model_validate(message)
    base.order = order_out
    return base


async def _build_messages_out(
    db: AsyncSession, messages: list[Message]
) -> list[MessageOut]:
    """
    批量序列化消息列表，订单卡片一次性批量查订单避免 N+1。

    参数:
        db: 数据库会话
        messages: 消息 ORM 列表（时间正序）

    返回:
        list[MessageOut]: 序列化后的消息列表
    """
    order_ids = {
        msg.order_id
        for msg in messages
        if msg.msg_type == "order" and msg.order_id is not None
    }
    orders = await crud_cs.get_orders_by_ids(db, order_ids)
    result: list[MessageOut] = []
    for message in messages:
        item = MessageOut.model_validate(message)
        if message.msg_type == "order" and message.order_id is not None:
            order = orders.get(message.order_id)
            if order is not None:
                item.order = OrderOut.model_validate(order)
        result.append(item)
    return result


def _build_conversation_out(
    conversation: Conversation, user: User | None
) -> ConversationOut:
    """
    把会话 ORM 与用户 ORM 组装成 ConversationOut。

    参数:
        conversation: 会话 ORM 对象
        user: 会话所属用户对象（可能为空）

    返回:
        ConversationOut: 含用户昵称、头像、手机号的会话返回体
    """
    return ConversationOut(
        id=conversation.id,
        user_id=conversation.user_id,
        user_nickname=user.nickname if user else None,
        user_avatar=user.avatar if user else None,
        user_phone=user.phone if user else "",
        status=conversation.status,
        last_message_at=conversation.last_message_at,
        last_message_preview=conversation.last_message_preview,
        user_unread=conversation.user_unread,
        admin_unread=conversation.admin_unread,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
    )


def _event_payload(
    conversation_out: ConversationOut,
    message_out: MessageOut | None = None,
) -> dict[str, Any]:
    """
    构造 WebSocket 推送事件体（消息事件 / 会话变更事件共用）。

    参数:
        conversation_out: 最新会话返回体
        message_out: 可选的新消息返回体

    返回:
        dict[str, Any]: 可直接 JSON 序列化并发送给客户端的事件字典
    """
    payload: dict[str, Any] = {
        "type": "message" if message_out is not None else "conversation",
        "conversation": conversation_out.model_dump(mode="json"),
    }
    if message_out is not None:
        payload["message"] = message_out.model_dump(mode="json")
    return payload


async def _broadcast_event(
    conversation_out: ConversationOut,
    message_out: MessageOut | None = None,
) -> None:
    """
    向会话用户与全部在线管理员广播事件，推送失败不影响主业务流程。

    参数:
        conversation_out: 最新会话返回体
        message_out: 可选的新消息返回体
    """
    try:
        await ws_manager.broadcast(
            _event_payload(conversation_out, message_out),
            conversation_out.user_id,
        )
    except Exception as exc:  # noqa: BLE001 推送异常只记录，接口结果仍以落库为准
        logger.warning("客服 WebSocket 广播失败: %s", exc)


async def _get_or_create_conversation(
    db: AsyncSession, user: User
) -> tuple[Conversation, list[Message]]:
    """
    获取用户长期会话；不存在时创建会话并追加系统欢迎语。

    参数:
        db: 数据库会话
        user: 当前用户

    返回:
        tuple[Conversation, list[Message]]: 会话对象、新创建时产生的消息列表
    """
    conversation = await crud_cs.get_conversation_by_user(db, user.id)
    if conversation is not None:
        return conversation, []

    now = utcnow()
    conversation = crud_cs.create_conversation(db, user.id, now)
    await db.flush()

    welcome = Message(
        conversation_id=conversation.id,
        sender_type="system",
        sender_id=None,
        msg_type="text",
        content=WELCOME_MESSAGE,
        created_at=now,
    )
    db.add(welcome)
    await db.flush()
    return conversation, [welcome]


async def get_user_conversation(
    db: AsyncSession, user: User
) -> ConversationEnvelope:
    """
    获取当前用户的长期会话（不存在时返回 conversation=null，不提前创建空会话）。

    参数:
        db: 数据库会话
        user: 当前用户

    返回:
        ConversationEnvelope: 包装后的会话或空会话
    """
    conversation = await crud_cs.get_conversation_by_user(db, user.id)
    if conversation is None:
        return ConversationEnvelope(conversation=None)
    return ConversationEnvelope(
        conversation=_build_conversation_out(conversation, user)
    )


async def get_user_messages(
    db: AsyncSession,
    user: User,
    *,
    before_id: int | None = None,
    limit: int = 20,
) -> MessagePage:
    """
    分页查询当前用户的客服历史消息。

    参数:
        db: 数据库会话
        user: 当前用户
        before_id: 可选游标，查询更早的消息
        limit: 每页条数

    返回:
        MessagePage: 时间正序的消息列表与是否还有更早消息
    """
    conversation = await crud_cs.get_conversation_by_user(db, user.id)
    if conversation is None:
        return MessagePage(items=[], has_more=False)
    rows, has_more = await crud_cs.get_messages_page(
        db, conversation.id, before_id=before_id, limit=limit
    )
    items = await _build_messages_out(db, rows)
    return MessagePage(items=items, has_more=has_more)


async def send_user_message(
    db: AsyncSession, user: User, payload: MessageCreate
) -> MessageOut:
    """
    用户发送消息：落库、更新会话摘要与未读数、推送在线管理员。

    参数:
        db: 数据库会话
        user: 当前用户
        payload: 消息请求体

    返回:
        MessageOut: 新建（或幂等命中的已有）消息
    """
    conversation, extra_messages = await _get_or_create_conversation(db, user)
    conversation_id = conversation.id

    # 幂等去重：同一个 client_msg_id 重试时直接返回已有消息
    if payload.client_msg_id:
        existing = await crud_cs.find_message_by_client_id(
            db, conversation_id, payload.client_msg_id
        )
        if existing is not None:
            return await _build_message_out(db, existing)

    # 订单卡片：校验订单存在且属于当前用户
    if payload.msg_type == "order":
        order = await crud_order.get_order(db, payload.order_id or 0)
        _validate_order_for_user(order, user.id, admin_side=False)

    now = utcnow()
    message = Message(
        conversation_id=conversation_id,
        sender_type="user",
        sender_id=user.id,
        msg_type=payload.msg_type,
        content=payload.content,
        image_url=payload.image_url,
        voice_url=payload.voice_url,
        voice_duration=payload.voice_duration,
        order_id=payload.order_id,
        client_msg_id=payload.client_msg_id,
        created_at=now,
    )
    db.add(message)

    # 更新会话摘要、未读与状态（关闭后用户再发言自动重新打开）
    conversation.status = "OPEN"
    conversation.last_message_at = now
    conversation.last_message_preview = _preview_text(payload)
    conversation.admin_unread = (conversation.admin_unread or 0) + 1
    conversation.updated_at = now

    await db.commit()
    await db.refresh(message)

    message_out = await _build_message_out(db, message)
    conversation_out = _build_conversation_out(conversation, user)
    await _broadcast_event(conversation_out, message_out)
    return message_out


async def mark_user_read(db: AsyncSession, user: User) -> ConversationOut:
    """
    用户标记当前会话已读：清空用户未读并把客服消息标记为已读。

    参数:
        db: 数据库会话
        user: 当前用户

    返回:
        ConversationOut: 更新后的会话

    异常:
        HTTPException: 尚未创建会话返回 404
    """
    conversation = await crud_cs.get_conversation_by_user(db, user.id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="客服会话不存在")
    await crud_cs.mark_messages_read(db, conversation.id, reader="user")
    conversation.user_unread = 0
    conversation.updated_at = utcnow()
    await db.commit()
    conversation_out = _build_conversation_out(conversation, user)
    await _broadcast_event(conversation_out)
    return conversation_out


async def list_admin_conversations(db: AsyncSession) -> list[ConversationOut]:
    """
    查询全部用户的客服会话（管理员有权限查看所有用户聊天记录）。

    参数:
        db: 数据库会话

    返回:
        list[ConversationOut]: 按最近消息时间倒序的会话列表
    """
    rows = await crud_cs.list_conversations_with_user(db)
    return [
        _build_conversation_out(conversation, user)
        for conversation, user in rows
    ]


async def get_admin_messages(
    db: AsyncSession,
    conversation_id: int,
    *,
    before_id: int | None = None,
    limit: int = 20,
) -> MessagePage:
    """
    管理端分页查询指定会话的历史消息。

    参数:
        db: 数据库会话
        conversation_id: 会话主键 id
        before_id: 可选游标，查询更早消息
        limit: 每页条数

    返回:
        MessagePage: 时间正序消息列表与是否还有更早消息

    异常:
        HTTPException: 会话不存在返回 404
    """
    conversation = await crud_cs.get_conversation_by_id(db, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    rows, has_more = await crud_cs.get_messages_page(
        db, conversation_id, before_id=before_id, limit=limit
    )
    items = await _build_messages_out(db, rows)
    return MessagePage(items=items, has_more=has_more)


async def send_admin_message(
    db: AsyncSession,
    admin: User,
    conversation_id: int,
    payload: MessageCreate,
) -> MessageOut:
    """
    管理员回复消息：落库、更新会话摘要与未读数并实时推送给用户与其他管理员。

    参数:
        db: 数据库会话
        admin: 当前管理员
        conversation_id: 目标会话 id
        payload: 消息请求体

    返回:
        MessageOut: 新建（或幂等命中的已有）消息

    异常:
        HTTPException: 会话不存在或订单卡片校验失败
    """
    conversation = await crud_cs.get_conversation_by_id(db, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")

    # 幂等去重
    if payload.client_msg_id:
        existing = await crud_cs.find_message_by_client_id(
            db, conversation_id, payload.client_msg_id
        )
        if existing is not None:
            return await _build_message_out(db, existing)

    # 订单卡片：订单必须存在且属于会话所属用户
    if payload.msg_type == "order":
        order = await crud_order.get_order(db, payload.order_id or 0)
        _validate_order_for_user(
            order, conversation.user_id, admin_side=True
        )

    now = utcnow()
    message = Message(
        conversation_id=conversation_id,
        sender_type="admin",
        sender_id=admin.id,
        msg_type=payload.msg_type,
        content=payload.content,
        image_url=payload.image_url,
        voice_url=payload.voice_url,
        voice_duration=payload.voice_duration,
        order_id=payload.order_id,
        client_msg_id=payload.client_msg_id,
        created_at=now,
    )
    db.add(message)

    # 客服回复即视为已处理用户消息，同时自动重新打开已关闭会话
    await crud_cs.mark_messages_read(db, conversation_id, reader="admin")
    conversation.status = "OPEN"
    conversation.last_message_at = now
    conversation.last_message_preview = _preview_text(payload)
    conversation.user_unread = (conversation.user_unread or 0) + 1
    conversation.admin_unread = 0
    conversation.updated_at = now

    await db.commit()
    await db.refresh(message)

    user = await crud_cs.get_user_by_id(db, conversation.user_id)
    message_out = await _build_message_out(db, message)
    conversation_out = _build_conversation_out(conversation, user)
    await _broadcast_event(conversation_out, message_out)
    return message_out


async def mark_admin_read(
    db: AsyncSession, conversation_id: int
) -> ConversationOut:
    """
    管理员标记会话已读：清空管理端未读并把用户消息标记为已读。

    参数:
        db: 数据库会话
        conversation_id: 会话 id

    返回:
        ConversationOut: 更新后的会话

    异常:
        HTTPException: 会话不存在返回 404
    """
    conversation = await crud_cs.get_conversation_by_id(db, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    await crud_cs.mark_messages_read(db, conversation_id, reader="admin")
    conversation.admin_unread = 0
    conversation.updated_at = utcnow()
    await db.commit()
    user = await crud_cs.get_user_by_id(db, conversation.user_id)
    conversation_out = _build_conversation_out(conversation, user)
    await _broadcast_event(conversation_out)
    return conversation_out


async def update_admin_conversation_status(
    db: AsyncSession, conversation_id: int, status: str
) -> ConversationOut:
    """
    管理员关闭或重新打开会话。

    参数:
        db: 数据库会话
        conversation_id: 会话 id
        status: 目标状态 OPEN / CLOSED

    返回:
        ConversationOut: 更新后的会话

    异常:
        HTTPException: 会话不存在返回 404
    """
    conversation = await crud_cs.get_conversation_by_id(db, conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="会话不存在")
    conversation.status = status
    conversation.updated_at = utcnow()
    await db.commit()
    user = await crud_cs.get_user_by_id(db, conversation.user_id)
    conversation_out = _build_conversation_out(conversation, user)
    await _broadcast_event(conversation_out)
    return conversation_out


async def get_admin_user_orders(
    db: AsyncSession, user_id: int, *, limit: int = 10
) -> list[OrderOut]:
    """
    查询指定用户最近订单（管理端客服工作台右侧订单信息栏使用）。

    参数:
        db: 数据库会话
        user_id: 用户 id
        limit: 最多返回的订单条数

    返回:
        list[OrderOut]: 按创建时间倒序的订单列表

    异常:
        HTTPException: 用户不存在返回 404
    """
    user = await crud_cs.get_user_by_id(db, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    orders = await crud_order.list_orders_by_user(
        db, user_id, limit=limit, offset=0
    )
    return [OrderOut.model_validate(order) for order in orders]


def issue_ws_ticket(user: User) -> WsTicketOut:
    """
    为当前登录用户/管理员签发客服 WebSocket 短时票据。

    参数:
        user: 当前登录用户（含管理员）

    返回:
        WsTicketOut: 包含短时票据的返回体
    """
    return WsTicketOut(ticket=create_cs_ws_ticket(user.id, user.role))


def generate_client_message_id() -> str:
    """
    生成一个客户端消息唯一标识（供后端内部/测试工具使用）。

    返回:
        str: 由时间戳与随机数拼接的字符串，长度小于 64
    """
    return f"{int(datetime.now().timestamp() * 1000)}-{random.randint(1000, 9999)}"


def dumps_event(payload: dict[str, Any]) -> str:
    """
    把事件字典序列化为 JSON 字符串（便于日志与测试断言）。

    参数:
        payload: 事件字典

    返回:
        str: JSON 字符串
    """
    return json.dumps(payload, ensure_ascii=False)
