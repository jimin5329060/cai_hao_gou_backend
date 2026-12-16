"""
路由聚合模块
============

职责：
    把各业务模块的路由统一挂到 /api/v1 前缀下，供 main.py 一次性注册。
    后续新增模块（菜品、订单等）时，只需在这里 import 并 include 即可。
"""

from fastapi import APIRouter

from app.api.v1 import (
    admin_dishes,
    admin_orders,
    agreements,
    auth,
    customer_service,
    customer_service_ws,
    user_addresses,
    user_cart,
    user_dishes,
    user_orders,
)

# v1 版本总路由，统一前缀 /api/v1
api_router = APIRouter(prefix="/api/v1")

# 认证模块
api_router.include_router(auth.router)
# 协议网页（用户协议、隐私政策，供 App WebView 展示）
api_router.include_router(agreements.router)
# 用户端菜品（列表）
api_router.include_router(user_dishes.router)
# 用户端购物车（按账号存服务器，只存菜品 id + 数量）
api_router.include_router(user_cart.router)
# 用户端收货地址（增删改查 + 默认地址）
api_router.include_router(user_addresses.router)
# 管理端菜品（上架/编辑/下架/上传）
api_router.include_router(admin_dishes.router)
# 用户端订单（下单、我的订单）
api_router.include_router(user_orders.router)
# 管理端订单（列表、详情、改状态）
api_router.include_router(admin_orders.router)
# 客服即时通信（用户端会话/消息/上传 + 管理端工作台接口）
api_router.include_router(customer_service.router)
api_router.include_router(customer_service.admin_router)
# 客服 WebSocket 实时推送（心跳 + 消息/会话事件，需先用 /ws-ticket 领取短时票据）
api_router.include_router(customer_service_ws.router)
