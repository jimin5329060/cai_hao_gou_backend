"""
应用入口模块
============

职责：
    1. 创建 FastAPI 应用实例
    2. 通过 lifespan 管理应用生命周期：启动时初始化数据库、关闭时释放资源
    3. 配置跨域（CORS），允许管理端 Web 与移动端访问接口
    4. 挂载各业务模块的路由（当前仅有健康检查）

运行方式（在 backend 目录下）：
    uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

接口文档：
    Swagger UI: http://localhost:8000/docs
    ReDoc:      http://localhost:8000/redoc

说明：
    本次仅交付最小可运行骨架，包含健康检查接口。
    用户、菜品、订单等业务路由会在后续小功能中逐步挂载。
"""

# asynccontextmanager：把异步生成器函数转成异步上下文管理器，
# 用于 FastAPI 的新版 lifespan 生命周期管理（替代已弃用的 on_event）
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import settings
from app.core.database import init_db
from app.api.v1.router import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    应用生命周期管理器。

    yield 之前的代码在应用启动时执行，yield 之后的代码在应用关闭时执行。
    这里用于：
    - 启动：初始化数据库表
    - 关闭：释放需要清理的资源（如 MQTT 长连接，后续功能中补充）

    Args:
        app: FastAPI 应用实例（暂未直接使用，保留以备后续扩展）
    """
    # ---- 启动阶段 ----
    await init_db()

    # 应用在此运行（yield 会把控制权交还给 FastAPI）
    yield

    # ---- 关闭阶段 ----
    # 当前无长连接资源需要释放；后续接入 MQTT 长连接时在此关闭


# 创建 FastAPI 应用实例。
# title 会显示在 Swagger 文档顶部；lifespan 绑定生命周期管理器。
app = FastAPI(title=settings.APP_NAME, lifespan=lifespan)

# ---------------------------------------------------------------------------
# 跨域中间件（CORS）配置
# ---------------------------------------------------------------------------
# 移动端 App 与浏览器同源策略无关，但管理端 Web 后台需要跨域访问接口。
# 生产环境应把 allow_origins 收紧为管理端的具体域名，避免任何站点都能调用接口。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],        # 开发期放开；生产环境改为具体域名列表
    allow_credentials=True,     # 允许携带 Cookie 等凭证
    allow_methods=["*"],        # 允许所有 HTTP 方法
    allow_headers=["*"],        # 允许所有请求头
)

# ---------------------------------------------------------------------------
# 挂载业务路由
# ---------------------------------------------------------------------------
# 所有业务接口统一以 /api/v1 为前缀（由 router.py 定义）。
# 目前仅挂载认证模块，后续菜品、订单模块会追加到 router.py 中。
app.include_router(api_router)


# ---------------------------------------------------------------------------
# 健康检查接口
# ---------------------------------------------------------------------------
@app.get("/health", tags=["系统"])
async def health_check() -> dict[str, str]:
    """
    健康检查接口。

    用途：
        - 部署后探活，确认服务已正常启动
        - 前端/运维可通过该接口快速判断后端是否可用

    Returns:
        dict: 固定返回 {"status": "ok"}
    """
    return {"status": "ok"}
