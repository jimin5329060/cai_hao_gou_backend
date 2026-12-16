"""
客服 WebSocket 连接管理器
========================

职责：
    1. 维护当前在线的用户与管理员 WebSocket 连接（内存 Map）；
    2. 新消息 / 会话变更 / 已读事件发生时，向目标用户与全部在线管理员推送；
    3. 发送失败时自动清理失效连接，避免向已断开连接继续发送。

设计说明：
    - MVP 单进程部署直接使用内存连接表，不引入 Redis；
    - 若后续扩展多 worker 部署，只需把 broadcast 内部换成 Redis Pub/Sub，
      业务层调用方式保持不变；
    - 每个 id 可持有多个连接（同一账号多端/多标签页登录）。
"""

import logging
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class CustomerServiceConnectionManager:
    """内存 WebSocket 连接管理器。"""

    def __init__(self) -> None:
        # 用户 id -> 该用户的全部 WebSocket 连接
        self._user_sockets: dict[int, set[WebSocket]] = {}
        # 管理员 id -> 该管理员（客服）的全部 WebSocket 连接
        self._admin_sockets: dict[int, set[WebSocket]] = {}

    def register(self, websocket: WebSocket, role: str, user_id: int) -> None:
        """
        注册一条新建立的 WebSocket 连接。

        参数:
            websocket: 已 accept 的 WebSocket 连接
            role: 连接身份，user 普通用户 / admin 管理员
            user_id: 当前登录用户（或管理员）主键 id
        """
        target = self._admin_sockets if role == "admin" else self._user_sockets
        target.setdefault(user_id, set()).add(websocket)

    def unregister(self, websocket: WebSocket, role: str, user_id: int) -> None:
        """
        移除断开或失效的 WebSocket 连接。

        参数:
            websocket: 需要移除的连接
            role: 连接身份，user / admin
            user_id: 当前登录用户（或管理员）主键 id
        """
        target = self._admin_sockets if role == "admin" else self._user_sockets
        sockets = target.get(user_id)
        if not sockets:
            return
        sockets.discard(websocket)
        if not sockets:
            target.pop(user_id, None)

    def has_online_admin(self) -> bool:
        """
        判断当前是否有管理员（客服）在线。

        返回:
            bool: 至少存在一条管理员连接时返回 True
        """
        return any(self._admin_sockets.values())

    async def _send_safe(
        self,
        websocket: WebSocket,
        payload: dict[str, Any],
        role: str,
        user_id: int,
    ) -> None:
        """
        向单条连接发送 JSON 消息，失败时移除该失效连接。

        参数:
            websocket: 目标连接
            payload: 要发送的 JSON 可序列化字典
            role: 连接身份，用于发送失败时清理对应集合
            user_id: 连接所属账号 id
        """
        try:
            await websocket.send_json(payload)
        except Exception as exc:  # noqa: BLE001 发送失败统一按断线处理
            logger.debug("客服 WebSocket 发送失败，移除连接: %s", exc)
            self.unregister(websocket, role, user_id)

    async def broadcast(
        self,
        payload: dict[str, Any],
        user_id: int | None = None,
        *,
        include_user: bool = True,
        include_admins: bool = True,
    ) -> None:
        """
        向指定用户与全部在线管理员广播事件。

        参数:
            payload: 要推送的事件字典（包含 type 与数据）
            user_id: 会话所属用户 id；只推管理员时可为空
            include_user: 是否推送给该用户的连接
            include_admins: 是否推送给全部管理员连接
        """
        # 先复制连接列表再遍历，发送过程中连接集合可能因断线被修改
        if include_user and user_id is not None:
            for socket in list(self._user_sockets.get(user_id, ())):
                await self._send_safe(socket, payload, "user", user_id)

        if include_admins:
            for admin_id, sockets in list(self._admin_sockets.items()):
                for socket in list(sockets):
                    await self._send_safe(socket, payload, "admin", admin_id)


# 全局单例：所有路由与业务服务共用同一份在线连接表
ws_manager = CustomerServiceConnectionManager()
