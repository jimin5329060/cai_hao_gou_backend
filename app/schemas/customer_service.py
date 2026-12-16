"""
客服即时通信请求/响应模型（Pydantic Schemas）
==========================================

包含：
    - MessageCreate       : 发送消息请求体（文本 / 图片 / 语音 / 订单卡片）
    - MessageOut          : 消息返回体（订单卡片消息会附带 order 详情）
    - ConversationOut     : 会话返回体（含用户资料与未读数）
    - ConversationEnvelope: 用户会话包装体（无会话时 conversation 为 null）
    - MessagePage         : 消息分页返回体
    - ConversationStatusUpdate : 管理端关闭/重新打开会话请求体
    - WsTicketOut         : WebSocket 短时连接票据返回体
    - UploadOut           : 聊天图片 / 语音上传返回体

时间约定：
    数据库存 UTC 原始时间，返回时与订单模块一致统一 +8 小时为北京时间，
    保证 App 与管理端直接按本地时间展示。
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer, model_validator

from app.schemas.order import BEIJING_OFFSET, OrderOut

# 语音消息时长上限（秒）：客户端录音到 60 秒自动停止，后端同样校验拒绝超时长消息
MAX_VOICE_DURATION_SECONDS = 60


class MessageCreate(BaseModel):
    """发送消息请求体。"""

    # 消息类型：文本 / 图片 / 语音 / 订单卡片
    msg_type: Literal["text", "image", "voice", "order"] = Field(description="消息类型")
    # 文本内容：仅 text 类型必填，长度上限 2000 字
    content: str | None = Field(
        default=None, max_length=2000, description="文本内容（msg_type=text 时必填）"
    )
    # 图片地址：仅 image 类型必填，先通过上传接口拿到 URL 再发消息
    image_url: str | None = Field(
        default=None, max_length=500, description="图片地址（msg_type=image 时必填）"
    )
    # 语音地址：仅 voice 类型必填，先通过上传接口拿到 URL 再发消息
    voice_url: str | None = Field(
        default=None, max_length=500, description="语音地址（msg_type=voice 时必填）"
    )
    # 语音时长（秒）：仅 voice 类型必填，范围 1~MAX_VOICE_DURATION_SECONDS
    voice_duration: int | None = Field(
        default=None,
        ge=1,
        le=MAX_VOICE_DURATION_SECONDS,
        description=f"语音时长秒数（msg_type=voice 时必填，1~{MAX_VOICE_DURATION_SECONDS}）",
    )
    # 订单 id：仅 order 类型必填
    order_id: int | None = Field(
        default=None, gt=0, description="订单 id（msg_type=order 时必填）"
    )
    # 客户端消息 id：用于断线重试防重复
    client_msg_id: str | None = Field(
        default=None, max_length=64, description="客户端消息唯一标识（幂等去重）"
    )

    @model_validator(mode="after")
    def validate_by_type(self) -> "MessageCreate":
        """
        按消息类型校验必填字段并清理文本首尾空白。

        返回:
            MessageCreate: 校验通过后的自身实例

        异常:
            ValueError: 对应类型缺少必填内容时抛出，FastAPI 自动返回 422
        """
        if self.msg_type == "text":
            text = (self.content or "").strip()
            if not text:
                raise ValueError("文本消息内容不能为空")
            self.content = text
        elif self.msg_type == "image":
            url = (self.image_url or "").strip()
            if not url:
                raise ValueError("图片消息缺少图片地址")
            self.image_url = url
        elif self.msg_type == "voice":
            url = (self.voice_url or "").strip()
            if not url:
                raise ValueError("语音消息缺少语音地址")
            self.voice_url = url
            if self.voice_duration is None:
                raise ValueError("语音消息缺少时长")
        elif self.msg_type == "order":
            if self.order_id is None:
                raise ValueError("订单卡片消息缺少订单 id")
        return self


class MessageOut(BaseModel):
    """消息返回体。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    conversation_id: int
    sender_type: str
    sender_id: int | None
    msg_type: str
    content: str | None
    image_url: str | None
    voice_url: str | None = None
    voice_duration: int | None = None
    order_id: int | None
    client_msg_id: str | None
    created_at: datetime
    read_at: datetime | None = None
    # 订单卡片消息附带订单完整详情（实时查询订单表，展示最新状态与明细）
    order: OrderOut | None = None

    @field_serializer("created_at", "read_at")
    def to_beijing_time(self, value: datetime | None) -> datetime | None:
        """
        把数据库中的 UTC 时间换算成北京时间后返回。

        参数:
            value: 数据库读出的 UTC naive datetime 或 None

        返回:
            datetime | None: 加 8 小时后的北京时间；空值原样返回
        """
        if value is None:
            return value
        return value + BEIJING_OFFSET


class ConversationOut(BaseModel):
    """客服会话返回体（含用户资料与未读数，管理端与 App 共用）。"""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    # 用户展示资料：管理端会话列表与右侧用户信息栏使用
    user_nickname: str | None = None
    user_avatar: str | None = None
    user_phone: str = ""
    # 会话状态：OPEN 进行中 / CLOSED 已关闭
    status: str
    last_message_at: datetime
    last_message_preview: str = ""
    user_unread: int = 0
    admin_unread: int = 0
    created_at: datetime
    updated_at: datetime

    @field_serializer(
        "last_message_at", "created_at", "updated_at"
    )
    def to_beijing_time(self, value: datetime) -> datetime:
        """
        把数据库中的 UTC 时间换算成北京时间后返回。

        参数:
            value: 数据库读出的 UTC naive datetime

        返回:
            datetime: 加 8 小时后的北京时间
        """
        if value is None:
            return value
        return value + BEIJING_OFFSET


class ConversationEnvelope(BaseModel):
    """用户会话包装体：用户尚未发起会话时 conversation 为 null。"""

    conversation: ConversationOut | None = None


class MessagePage(BaseModel):
    """消息分页返回体（列表按时间正序排列）。"""

    items: list[MessageOut]
    has_more: bool


class ConversationStatusUpdate(BaseModel):
    """管理端修改会话状态请求体。"""

    status: Literal["OPEN", "CLOSED"] = Field(description="目标状态")


class WsTicketOut(BaseModel):
    """WebSocket 短时连接票据返回体。"""

    ticket: str


class UploadOut(BaseModel):
    """聊天图片 / 语音上传返回体（图片与语音共用，均只返回公网 URL）。"""

    url: str
