"""
MQTT 通知模块
=============

职责：
    向云 MQTT Broker 发布消息，用于「菜品变更」与「订单状态变更」的实时通知。
    App 订阅对应主题，收到消息后主动拉取最新数据刷新界面。

设计要点：
    - 后端只做「发布者」，不订阅，避免消息回环。
    - 消息只发「通知信号」（类型 + id + 时间戳），不发完整业务数据，
      App 收到后再请求接口拿最新全量数据，避免数据不一致。
    - 用 MQTT_ENABLED 总开关控制：未配置云 MQTT 时（False）直接跳过，
      发布失败也只记日志、不抛出，绝不阻塞上架/改状态等主流程。
    - 发布属于低频操作，采用「短连接」即可（连上→发→断开），实现简单。
"""

import json
import logging
import ssl
import time
from typing import Any

import aiomqtt

from app.core.config import settings

logger = logging.getLogger(__name__)


def _topic(name: str) -> str:
    """
    拼接带项目前缀的完整主题名。

    Args:
        name: 主题名，如 "dish/update"

    Returns:
        str: 带前缀的主题，如 "changhaogou/dish/update"
    """
    return f"{settings.MQTT_TOPIC_PREFIX}/{name}"


def _tls_context() -> ssl.SSLContext | None:
    """
    根据配置构造 TLS 上下文。

    Returns:
        ssl.SSLContext | None: 开启 TLS 时返回默认上下文，否则返回 None
    """
    if settings.MQTT_TLS:
        return ssl.create_default_context()
    return None


async def publish(topic: str, payload: dict[str, Any]) -> bool:
    """
    向指定主题发布一条 JSON 消息。

    Args:
        topic: 完整主题名
        payload: 消息体（字典，会被序列化为 JSON）

    Returns:
        bool: 发布成功返回 True；未启用或失败返回 False（不抛异常）
    """
    # 未启用 MQTT（还没配云服务）时直接跳过，避免无谓的连接与超时
    if not settings.MQTT_ENABLED:
        return False

    try:
        # 建立短暂连接，发送后自动断开
        async with aiomqtt.Client(
            hostname=settings.MQTT_HOST,
            port=settings.MQTT_PORT,
            username=settings.MQTT_USERNAME or None,
            password=settings.MQTT_PASSWORD or None,
            tls_context=_tls_context(),
        ) as client:
            await client.publish(
                topic,
                json.dumps(payload, ensure_ascii=False),
                qos=settings.MQTT_QOS,
            )
        return True
    except Exception:
        # 任何连接/发布异常都只记录日志，不影响业务主流程
        logger.exception("MQTT 发布失败, topic=%s", topic)
        return False


async def notify_dish(action: str, dish_id: int) -> None:
    """
    发布「菜品变更」通知。

    Args:
        action: 变更动作，取值 published(上架) / updated(编辑) / removed(下架)
        dish_id: 菜品 id
    """
    await publish(_topic("dish/update"), {
        "type": "dish_updated",
        "action": action,
        "dishId": dish_id,
        "timestamp": int(time.time()),
    })


async def notify_order_status(user_id: int, order_id: int, status: str) -> None:
    """
    发布「订单状态变更」通知，只推送给订单所属用户。

    Args:
        user_id: 订单所属用户 id（用于主题隔离）
        order_id: 订单 id
        status: 新的订单状态
    """
    await publish(_topic(f"order/status/{user_id}"), {
        "type": "order_status_changed",
        "orderId": order_id,
        "status": status,
        "timestamp": int(time.time()),
    })
