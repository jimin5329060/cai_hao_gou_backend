"""
客服 WebSocket 接口
===================

提供：
    WS /api/v1/ws/customer-service?ticket=<短时票据>

通用用户与管理员共用同一端点，通过票据中的 role 区分身份：
    - user 连接到该用户自己的连接集合，接收客服回复、系统消息与会话变更；
    - admin 连接到管理员连接集合，接收全部用户的新消息与会话变更。

客户端 -> 服务端仅需发送心跳：
    {"type": "ping"}  -> 服务端返回 {"type": "pong"}

业务写操作统一走 REST 接口，服务端落库后通过本连接实时推送事件，保证
WebSocket 仅做通知通道，断线不会丢消息。
"""

import json

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import AsyncSessionLocal
from app.core.security import decode_cs_ws_ticket
from app.crud import customer_service as crud_cs
from app.services.customer_service_ws import ws_manager

router = APIRouter(tags=["客服"])


@router.websocket("/ws/customer-service")
async def customer_service_websocket(
    websocket: WebSocket,
    ticket: str = Query(default=""),
) -> None:
    """
    客服 WebSocket 长连接入口。

    处理流程：
        1. 先 accept 握手，再校验短时票据（避免浏览器只看到握手失败）；
        2. 校验票据用途、用户是否存在且启用、角色是否与票据一致；
        3. 注册连接到 ws_manager 并返回 connected 事件；
        4. 循环接收客户端消息，仅处理 ping 心跳，其余忽略；
        5. 断开后清理连接，推送时会自动跳过失效连接。

    参数:
        websocket: WebSocket 连接对象
        ticket: 查询参数中的短时连接票据
    """
    await websocket.accept()

    auth = decode_cs_ws_ticket(ticket)
    if auth is None:
        await websocket.send_json(
            {"type": "error", "message": "连接票据无效或已过期"}
        )
        await websocket.close(code=4401)
        return

    user_id, role = auth

    # 使用独立数据库会话校验账号状态（WebSocket 生命周期长，不能复用到 HTTP 依赖）
    async with AsyncSessionLocal() as db:  # type: AsyncSession
        user = await crud_cs.get_user_by_id(db, user_id)
        if user is None or not user.is_active or user.role != role:
            await websocket.send_json(
                {"type": "error", "message": "账号不可用或身份已变化"}
            )
            await websocket.close(code=4401)
            return

    ws_manager.register(websocket, role, user_id)
    try:
        await websocket.send_json(
            {"type": "connected", "role": role, "user_id": user_id}
        )
        while True:
            raw = await websocket.receive_text()
            try:
                data = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if isinstance(data, dict) and data.get("type") == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    finally:
        ws_manager.unregister(websocket, role, user_id)
