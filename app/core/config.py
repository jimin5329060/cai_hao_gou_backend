"""
应用配置模块
============

职责：
    集中管理所有配置项，配置来源优先级为：
    1. 系统环境变量（最高优先级，生产环境常用这种方式注入）
    2. .env 文件（本地开发使用，由 pydantic-settings 自动加载）
    3. 类中定义的默认值（最低优先级）

设计说明：
    使用 pydantic-settings 的 BaseSettings，它能自动把环境变量映射到类字段，
    并完成类型转换（例如把字符串 "true" 转成布尔值 True）。
    其他模块统一通过 `from app.core.config import settings` 使用配置，
    避免到处读取环境变量，便于维护。
"""

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    全局配置类。

    每个字段对应一个配置项。字段类型即期望的配置值类型，
    若环境变量提供的值类型不匹配，pydantic 会自动尝试转换，
    转换失败则启动时直接报错，便于early发现配置问题。
    """

    # model_config 是 Pydantic v2 的配置写法：
    # - env_file=".env"：从 .env 文件加载配置
    # - extra="ignore"：忽略 .env 中本类未定义的字段，避免多余配置导致报错
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # ---------- 应用基础配置 ----------
    # 应用名称，会显示在 Swagger 接口文档标题上
    APP_NAME: str = "菜好购 API"
    # 调试模式开关，True 时 SQLAlchemy 会打印执行的 SQL，方便开发期排查
    DEBUG: bool = True

    # ---------- 数据库配置 ----------
    # 数据库连接字符串（URL）：
    # - 本地开发：sqlite+aiosqlite:///./changhaogou.db（文件型 SQLite）
    # - 生产环境：mysql+aiomysql://用户:密码@主机:端口/库名
    DATABASE_URL: str = "sqlite+aiosqlite:///./changhaogou.db"

    # ---------- JWT 认证配置 ----------
    # 签发/校验 Token 使用的密钥。
    # 生产环境务必通过环境变量注入一个足够长（>=32字节）的随机字符串，
    # 切勿使用默认值，否则任何拿到源码的人都能伪造 token。
    JWT_SECRET: str = "change-me-to-a-long-random-secret-at-least-32-bytes"
    # 加密算法，HS256 为对称加密，简单够用
    JWT_ALGORITHM: str = "HS256"
    # Token 有效期（分钟）：默认 7 天，避免用户频繁重新登录
    JWT_EXPIRE_MINUTES: int = 60 * 24 * 7


# 全局唯一的配置实例。
# 其他模块通过 `from app.core.config import settings` 使用，
# 保证整个应用读取的是同一份配置。
settings = Settings()
