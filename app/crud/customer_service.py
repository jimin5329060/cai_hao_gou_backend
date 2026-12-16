"""
客服即时通信数据访问层（CRUD）
============================

封装客服会话表与消息表的查询操作，业务逻辑放在 services/customer_service.py。
所有函数显式接收 AsyncSession，不持有全局会话。
"""

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.customer_service import Conversation, Message, utcnow
from app.models.order import Order
from app.models.user import User


async def get_conversation_by_user(
    db: AsyncSession, user_id: int
) -> Conversation | None:
    """
    按用户 id 查询其长期会话。

    参数:
        db: 数据库会话
        user_id: 用户主键 id

    返回:
        Conversation | None: 找到返回会话对象，否则 None
    """
    result = await db.execute(
        select(Conversation).where(Conversation.user_id == user_id)
    )
    return result.scalar_one_or_none()


async def get_conversation_by_id(
    db: AsyncSession, conversation_id: int
) -> Conversation | None:
    """
    按会话主键查询会话。

    参数:
        db: 数据库会话
        conversation_id: 会话主键 id

    返回:
        Conversation | None: 找到返回会话对象，否则 None
    """
    return await db.get(Conversation, conversation_id)


def create_conversation(
    db: AsyncSession, user_id: int, now=None
) -> Conversation:
    """
    创建一条新的客服会话（尚未 flush/commit，由调用方统一提交）。

    参数:
        db: 数据库会话
        user_id: 会话所属用户 id
        now: 可选的当前 UTC 时间，默认取 utcnow()

    返回:
        Conversation: 已加入会话但尚未提交的 ORM 对象
    """
    moment = now or utcnow()
    conversation = Conversation(
        user_id=user_id,
        status="OPEN",
        last_message_at=moment,
        last_message_preview="",
        user_unread=0,
        admin_unread=0,
        created_at=moment,
        updated_at=moment,
    )
    db.add(conversation)
    return conversation


async def list_conversations_with_user(
    db: AsyncSession,
) -> list[tuple[Conversation, User]]:
    """
    查询全部会话及其所属用户（管理端会话列表）。

    参数:
        db: 数据库会话

    返回:
        list[tuple[Conversation, User]]: 按最近消息时间倒序排列的会话与用户
    """
    result = await db.execute(
        select(Conversation, User)
        .join(User, User.id == Conversation.user_id)
        .order_by(Conversation.last_message_at.desc(), Conversation.id.desc())
    )
    return [(row[0], row[1]) for row in result.all()]


async def get_user_by_id(db: AsyncSession, user_id: int) -> User | None:
    """
    按主键查询用户（客服会话展示用户资料用）。

    参数:
        db: 数据库会话
        user_id: 用户主键 id

    返回:
        User | None: 用户对象或 None
    """
    return await db.get(User, user_id)


async def get_messages_page(
    db: AsyncSession,
    conversation_id: int,
    *,
    before_id: int | None = None,
    limit: int = 20,
) -> tuple[list[Message], bool]:
    """
    按会话分页查询历史消息（从新到旧取 limit+1 条后反转为时间正序）。

    参数:
        db: 数据库会话
        conversation_id: 会话主键 id
        before_id: 可选游标，只取 id 小于该值的更早消息
        limit: 本页最多返回的消息条数

    返回:
        tuple[list[Message], bool]: 时间正序的消息列表、是否还有更早消息
    """
    stmt = select(Message).where(Message.conversation_id == conversation_id)
    if before_id is not None:
        stmt = stmt.where(Message.id < before_id)
    # 多查 1 条用于判断是否还有更早的历史消息
    stmt = stmt.order_by(Message.id.desc()).limit(limit + 1)
    result = await db.execute(stmt)
    rows = list(result.scalars().all())
    has_more = len(rows) > limit
    if has_more:
        rows = rows[:limit]
    rows.reverse()
    return rows, has_more


async def find_message_by_client_id(
    db: AsyncSession, conversation_id: int, client_msg_id: str
) -> Message | None:
    """
    按会话与客户端消息 id 查询已存在消息（发送重试幂等去重）。

    参数:
        db: 数据库会话
        conversation_id: 会话主键 id
        client_msg_id: 客户端消息唯一标识

    返回:
        Message | None: 已存在的消息或 None
    """
    result = await db.execute(
        select(Message).where(
            Message.conversation_id == conversation_id,
            Message.client_msg_id == client_msg_id,
        )
    )
    return result.scalar_one_or_none()


async def get_orders_by_ids(
    db: AsyncSession, order_ids: set[int]
) -> dict[int, Order]:
    """
    批量查询订单详情（含明细），用于订单卡片消息序列化。

    参数:
        db: 数据库会话
        order_ids: 需要查询的订单 id 集合

    返回:
        dict[int, Order]: 订单 id 到订单对象的映射
    """
    if not order_ids:
        return {}
    result = await db.execute(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id.in_(order_ids))
    )
    return {order.id: order for order in result.scalars().all()}


async def mark_messages_read(
    db: AsyncSession,
    conversation_id: int,
    *,
    reader: str,
) -> None:
    """
    把会话中发给 reader 的未读消息标记为已读（设置 read_at）。

    参数:
        db: 数据库会话
        conversation_id: 会话主键 id
        reader: 已读方，user 表示用户已读管理员/系统消息，
            admin 表示管理员已读用户消息
    """
    now = utcnow()
    if reader == "user":
        # 用户已读：标记管理员发出的消息
        condition = Message.sender_type == "admin"
    else:
        # 管理员已读：标记用户发出的消息
        condition = Message.sender_type == "user"
    await db.execute(
        update(Message)
        .where(
            Message.conversation_id == conversation_id,
            condition,
            Message.read_at.is_(None),
        )
        .values(read_at=now)
    )


async def count_messages(db: AsyncSession, conversation_id: int) -> int:
    """
    统计某个会话的消息总数（测试/排查辅助）。

    参数:
        db: 数据库会话
        conversation_id: 会话主键 id

    返回:
        int: 消息条数
    """
    result = await db.execute(
        select(func.count(Message.id)).where(
            Message.conversation_id == conversation_id
        )
    )
    return int(result.scalar_one())
