"""
客服即时通信数据模型
====================

两张表：
    cs_conversations  客服会话表：每个用户一条长期会话
    cs_messages       客服消息表：文本 / 图片 / 语音 / 订单卡片 / 系统消息

设计要点：
    - 平台统一客服池：不区分客服账号，管理员都可查看和回复全部会话；
    - 每个用户只有一个长期会话（user_id 唯一），关闭后用户再发消息自动重新打开；
    - 消息类型使用 msg_type 区分：text（文本）、image（图片）、voice（语音）、
      order（订单卡片）；
    - sender_type 区分 user（用户）、admin（管理员/客服）、system（系统消息）；
    - client_msg_id 用于客户端重试幂等去重；
    - 时间与现有订单表保持一致：数据库存 UTC 原始时间，Schema 返回时统一 +8 小时。
"""

from datetime import datetime, timezone

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def utcnow() -> datetime:
    """
    获取当前 UTC 时间（naive datetime）。

    与数据库 func.now() 在 SQLite 中的行为保持一致：存 UTC 原始时间，
    返回 Schema 时再统一换算成北京时间，避免 App / 管理端展示偏早 8 小时。

    Returns:
        datetime: 不带时区信息的 UTC 当前时间
    """
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Conversation(Base):
    """客服会话表：每个用户一条长期会话。"""

    __tablename__ = "cs_conversations"

    # 主键：自增整数
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 会话所属用户：每个用户只有一条长期会话，因此加唯一约束与索引
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, unique=True, index=True
    )

    # 会话状态：OPEN 进行中 / CLOSED 已关闭（用户再次发言或客服回复时自动恢复 OPEN）
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="OPEN", index=True
    )

    # 最近一条消息时间：用于管理端会话列表排序
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, index=True
    )

    # 最近一条消息预览：用于会话列表展示（文本截断 / [图片] / [语音] / [订单卡片]）
    last_message_preview: Mapped[str] = mapped_column(
        String(200), nullable=False, default=""
    )

    # 用户未读消息数（客服/系统发出的、用户尚未查看的消息数）
    user_unread: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )

    # 管理端未读消息数（用户发出的、管理员尚未查看的消息数）
    admin_unread: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )

    # 创建 / 更新时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )


class Message(Base):
    """客服消息表：保存每一条文本、图片、语音、订单卡片或系统消息。"""

    __tablename__ = "cs_messages"

    # 主键：自增整数，同时作为消息排序与增量同步的游标
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 所属会话 id，加索引便于按会话分页查询历史消息
    conversation_id: Mapped[int] = mapped_column(
        ForeignKey("cs_conversations.id"), nullable=False, index=True
    )

    # 发送方类型：user 用户 / admin 管理员（客服）/ system 系统
    sender_type: Mapped[str] = mapped_column(String(10), nullable=False)

    # 发送方用户 id（管理员或用户主键；系统消息为空）
    sender_id: Mapped[int | None] = mapped_column(Integer)

    # 消息类型：text 文本 / image 图片 / voice 语音 / order 订单卡片
    msg_type: Mapped[str] = mapped_column(
        String(10), nullable=False, default="text"
    )

    # 文本内容：msg_type=text 时使用
    content: Mapped[str | None] = mapped_column(Text)

    # 图片地址：msg_type=image 时使用，复用对象存储返回的公开 URL
    image_url: Mapped[str | None] = mapped_column(String(500))

    # 语音地址：msg_type=voice 时使用，复用对象存储返回的公开 URL
    voice_url: Mapped[str | None] = mapped_column(String(500))

    # 语音时长：msg_type=voice 时使用，单位秒（客户端上报并限制上限 60 秒）
    voice_duration: Mapped[int | None] = mapped_column(Integer)

    # 订单 id：msg_type=order 时使用，返回消息时实时查询订单详情拼成卡片
    order_id: Mapped[int | None] = mapped_column(Integer)

    # 客户端消息唯一标识：用于发送重试幂等去重，可为空
    client_msg_id: Mapped[str | None] = mapped_column(String(64))

    # 消息创建时间
    created_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, index=True
    )

    # 对方已读时间（未读为空）
    read_at: Mapped[datetime | None] = mapped_column(DateTime)

    # 同一会话内按 client_msg_id 查找去重，联合索引包含会话 id
    __table_args__ = (
        Index("ix_cs_messages_conv_client", "conversation_id", "client_msg_id"),
    )
