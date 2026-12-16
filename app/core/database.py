"""
数据库模块
==========

职责：
    1. 创建异步数据库引擎（engine）
    2. 创建异步会话工厂（AsyncSessionLocal）
    3. 声明 ORM 基类（Base），供所有数据模型继承
    4. 提供 get_db 依赖，供 FastAPI 接口注入数据库会话
    5. 提供 init_db，在应用启动时自动建表（仅用于开发初期）

设计说明：
    - 采用 SQLAlchemy 2.0 的异步 API，与 FastAPI 的异步特性一致。
    - 使用 async_sessionmaker 创建会话工厂，每次请求新建一个会话，用完即关，
      避免连接泄漏。
    - expire_on_commit=False：提交后对象属性不会过期，
      这样在 commit 之后仍可安全访问对象字段（如返回新增记录的 id）。
"""

# 订单号回填：按北京时间把 UTC 创建时间换算成当天日期，再按同日顺序编号
from datetime import datetime, timedelta

# AsyncGenerator：用于标注"异步生成器"类型，get_db 是一个异步生成器函数
from collections.abc import AsyncGenerator

# inspect：同步检查数据库表结构；text：执行原生 SQL（用于幂等补字段）
from sqlalchemy import inspect, text
from sqlalchemy.engine import Connection

# SQLAlchemy 异步相关组件
from sqlalchemy.ext.asyncio import (
    AsyncSession,           # 异步会话类型
    async_sessionmaker,     # 异步会话工厂
    create_async_engine,    # 创建异步引擎
)
from sqlalchemy.orm import DeclarativeBase

# 导入全局配置
from app.core.config import settings

# ---------------------------------------------------------------------------
# 1. 创建异步数据库引擎
# ---------------------------------------------------------------------------
# engine 是 SQLAlchemy 的核心，负责管理连接池和与数据库的底层通信。
# echo=settings.DEBUG：调试模式下打印执行的 SQL 语句，方便开发期观察。
engine = create_async_engine(settings.DATABASE_URL, echo=settings.DEBUG)

# ---------------------------------------------------------------------------
# 2. 创建异步会话工厂
# ---------------------------------------------------------------------------
# 会话（Session）代表一次数据库操作的事务上下文。
# 每次请求通过工厂创建一个新的会话，请求结束后关闭。
# expire_on_commit=False 的作用见模块顶部说明。
AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    expire_on_commit=False,
)


# ---------------------------------------------------------------------------
# 3. 声明 ORM 基类
# ---------------------------------------------------------------------------
# 所有数据模型（如后续的 User、Dish、Order）都继承这个 Base，
# SQLAlchemy 通过它收集所有表结构信息，用于建表和迁移。
class Base(DeclarativeBase):
    """ORM 声明式基类，所有数据模型类的父类。"""

    pass


# ---------------------------------------------------------------------------
# 4. 供 FastAPI 依赖注入使用的会话获取函数
# ---------------------------------------------------------------------------
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """
    获取一个数据库会话，供接口函数通过 Depends(get_db) 注入。

    这是一个异步生成器函数：
    - yield 之前：创建会话并交给调用方使用
    - yield 之后：调用方用完后，自动关闭会话（即使中途发生异常也会执行清理）

    Yields:
        AsyncSession: 本次请求的数据库会话实例
    """
    # 使用 async with 上下文管理器，确保会话在使用完毕后被正确关闭
    async with AsyncSessionLocal() as session:
        yield session


# ---------------------------------------------------------------------------
# 5. 应用启动时初始化数据库表
# ---------------------------------------------------------------------------
def _ensure_user_columns(sync_conn: Connection) -> None:
    """
    为已存在的 users 表补齐后续新增的字段（幂等）。

    create_all 只会创建不存在的表，不会修改已有表结构，因此线上/本地已有
    数据库在新增 ORM 字段后需要补列。这里通过检查实际列名，仅在缺失时执行
    ALTER TABLE，重复执行不会报错，SQLite 与 MySQL 均适用。

    Args:
        sync_conn: SQLAlchemy 同步连接（由 conn.run_sync 提供）
    """
    inspector = inspect(sync_conn)
    # 表尚不存在时交给 create_all 建表，这里直接跳过
    if "users" not in inspector.get_table_names():
        return
    # 读取 users 表现有列名集合，便于判断是否缺少新字段
    column_names = {column["name"] for column in inspector.get_columns("users")}
    # 头像字段：新增于「我的」页面功能，允许为空
    if "avatar" not in column_names:
        sync_conn.execute(text("ALTER TABLE users ADD COLUMN avatar VARCHAR(500)"))


def _ensure_dish_columns(sync_conn: Connection) -> None:
    """
    为已存在的 dishes 表补齐后续新增的字段（幂等）。

    create_all 不会修改已有表结构，因此新增「售卖单位 / 净含量」后，
    旧数据库需要补列：
        - unit：售卖单位，非空，历史菜品统一回填默认值「份」；
        - weight_g：每单位净含量（克），允许为空；
        - 历史数据中单位为「斤」但未填克重的记录，统一回填 500 克。

    重复执行不会报错，SQLite 与 MySQL 均适用。

    Args:
        sync_conn: SQLAlchemy 同步连接（由 conn.run_sync 提供）
    """
    inspector = inspect(sync_conn)
    # 表尚不存在时交给 create_all 建表，这里直接跳过
    if "dishes" not in inspector.get_table_names():
        return
    # 读取 dishes 表现有列名集合，便于判断是否缺少新字段
    column_names = {column["name"] for column in inspector.get_columns("dishes")}
    # 售卖单位：新增于「菜品单位与克重」功能，历史菜品默认按「份」售卖
    if "unit" not in column_names:
        sync_conn.execute(
            text("ALTER TABLE dishes ADD COLUMN unit VARCHAR(10) NOT NULL DEFAULT '份'")
        )
    # 净含量（克）：新增于「菜品单位与克重」功能，允许为空
    if "weight_g" not in column_names:
        sync_conn.execute(text("ALTER TABLE dishes ADD COLUMN weight_g INTEGER"))
    # 单位为「斤」的菜品固定 1 斤 = 500 克，补齐历史记录缺失的克重
    sync_conn.execute(
        text("UPDATE dishes SET weight_g = 500 WHERE unit = '斤' AND weight_g IS NULL")
    )


def _ensure_order_columns(sync_conn: Connection) -> None:
    """
    为已存在的 orders 表补齐后续新增的字段（幂等）。

    create_all 不会修改已有表结构，因此依次新增以下字段后，旧数据库需要补列：
        - cancel_reason：取消/拒单原因，允许为空（仅 CANCELLED 订单有值）；
        - shipping_receiver / shipping_phone / shipping_address：
          收货地址快照，下单时冗余保存，非空但默认空串（兼容历史订单）；
        - order_no：按北京时间当天日期 + 当日序号生成的订单号，旧库按创建时间回填。

    重复执行不会报错，SQLite 与 MySQL 均适用。

    Args:
        sync_conn: SQLAlchemy 同步连接（由 conn.run_sync 提供）
    """
    inspector = inspect(sync_conn)
    # 表尚不存在时交给 create_all 建表，这里直接跳过
    if "orders" not in inspector.get_table_names():
        return
    # 读取 orders 表现有列名集合，便于判断是否缺少新字段
    column_names = {column["name"] for column in inspector.get_columns("orders")}
    # 取消/拒单原因：新增于拒单原因功能，允许为空
    if "cancel_reason" not in column_names:
        sync_conn.execute(text("ALTER TABLE orders ADD COLUMN cancel_reason TEXT"))
    # ---- 收货地址快照：新增于收货地址功能，非空但回填空串兼容历史订单 ----
    if "shipping_receiver" not in column_names:
        sync_conn.execute(
            text(
                "ALTER TABLE orders ADD COLUMN shipping_receiver "
                "VARCHAR(50) NOT NULL DEFAULT ''"
            )
        )
    if "shipping_phone" not in column_names:
        sync_conn.execute(
            text(
                "ALTER TABLE orders ADD COLUMN shipping_phone "
                "VARCHAR(20) NOT NULL DEFAULT ''"
            )
        )
    if "shipping_address" not in column_names:
        sync_conn.execute(
            text("ALTER TABLE orders ADD COLUMN shipping_address TEXT NOT NULL DEFAULT ''")
        )

    # ---- 订单号：新增于「按日期生成订单号」功能 ----
    if "order_no" not in column_names:
        # 旧库先加可空列，下面按北京时间创建日期回填当日序号
        sync_conn.execute(text("ALTER TABLE orders ADD COLUMN order_no VARCHAR(20)"))

    def beijing_day(value: object) -> str | None:
        """把数据库里的 UTC 创建时间换算成北京时间日期字符串 YYYYMMDD。"""
        created: datetime | None = None
        if isinstance(value, datetime):
            created = value
        elif isinstance(value, str):
            raw = value.strip().replace("T", " ")
            try:
                created = datetime.fromisoformat(raw)
            except ValueError:
                try:
                    created = datetime.strptime(raw[:19], "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    created = None
        if created is None:
            return None
        # 数据库存 UTC，北京时间 = UTC + 8 小时（与 OrderOut 的时间换算口径一致）
        return (created + timedelta(hours=8)).strftime("%Y%m%d")

    # 已有订单号时以其最大序号为起点，避免回填/新单与历史编号冲突
    daily_sequences: dict[str, int] = {}
    existing_rows = sync_conn.execute(
        text("SELECT order_no FROM orders WHERE order_no IS NOT NULL AND order_no != ''")
    ).fetchall()
    for (raw_no,) in existing_rows:
        no = str(raw_no)
        if len(no) > 8 and no[:8].isdigit() and no[8:].isdigit():
            day = no[:8]
            daily_sequences[day] = max(
                daily_sequences.get(day, 0), int(no[8:])
            )

    # 历史订单按北京时间日期分组，按创建时间/自增 id 顺序依次为 0001、0002…
    rows = sync_conn.execute(
        text(
            "SELECT id, created_at FROM orders "
            "WHERE order_no IS NULL OR order_no = '' "
            "ORDER BY created_at ASC, id ASC"
        )
    ).fetchall()
    for order_id, created_at in rows:
        day = beijing_day(created_at) or (
            datetime.utcnow() + timedelta(hours=8)
        ).strftime("%Y%m%d")
        next_seq = daily_sequences.get(day, 0) + 1
        daily_sequences[day] = next_seq
        # :04d 在序号超过 9999 时自然变成 5 位（如 10000）
        sync_conn.execute(
            text("UPDATE orders SET order_no = :no WHERE id = :id"),
            {"no": f"{day}{next_seq:04d}", "id": order_id},
        )

    # 旧库的 ALTER TABLE 无法直接带 UNIQUE，回填完成后手动补唯一索引（幂等）
    index_names = {idx["name"] for idx in inspector.get_indexes("orders")}
    if "ix_orders_order_no" not in index_names:
        try:
            sync_conn.execute(
                text("CREATE UNIQUE INDEX ix_orders_order_no ON orders (order_no)")
            )
        except Exception:  # noqa: BLE001 历史脏数据重复时不阻断启动，后续按日志排查
            pass


def _ensure_order_item_columns(sync_conn: Connection) -> None:
    """
    为已存在的 order_items 表补齐后续新增的字段（幂等）。

    create_all 不会修改已有表结构，因此新增「是否扣减库存」字段后，
    旧数据库需要补列：
        - stock_deducted：下单时是否扣减了库存，布尔，默认 0（False）。
          历史订单在旧逻辑下从未扣过库存，回填默认值 False 正好符合语义：
          取消这些历史订单时不会被错误地回补库存。

    重复执行不会报错，SQLite 与 MySQL 均适用。

    Args:
        sync_conn: SQLAlchemy 同步连接（由 conn.run_sync 提供）
    """
    inspector = inspect(sync_conn)
    # 表尚不存在时交给 create_all 建表，这里直接跳过
    if "order_items" not in inspector.get_table_names():
        return
    # 读取 order_items 表现有列名集合，便于判断是否缺少新字段
    column_names = {column["name"] for column in inspector.get_columns("order_items")}
    # 是否扣减库存：新增于库存扣减功能，默认 0（未扣减）
    if "stock_deducted" not in column_names:
        sync_conn.execute(
            text(
                "ALTER TABLE order_items "
                "ADD COLUMN stock_deducted BOOLEAN NOT NULL DEFAULT 0"
            )
        )


def _ensure_cs_message_columns(sync_conn: Connection) -> None:
    """
    为已存在的 cs_messages 表补齐语音消息新增的字段（幂等）。

    create_all 不会修改已有表结构，因此新增语音消息后，旧数据库需要补列：
        - voice_url：语音文件公网地址，允许为空（历史消息没有语音）；
        - voice_duration：语音时长秒数，允许为空。

    重复执行不会报错，SQLite 与 MySQL 均适用。

    Args:
        sync_conn: SQLAlchemy 同步连接（由 conn.run_sync 提供）
    """
    inspector = inspect(sync_conn)
    # 表尚不存在时交给 create_all 建表，这里直接跳过
    if "cs_messages" not in inspector.get_table_names():
        return
    # 读取 cs_messages 表现有列名集合，便于判断是否缺少新字段
    column_names = {column["name"] for column in inspector.get_columns("cs_messages")}
    # 语音地址：新增于长按发送语音功能，允许为空
    if "voice_url" not in column_names:
        sync_conn.execute(text("ALTER TABLE cs_messages ADD COLUMN voice_url VARCHAR(500)"))
    # 语音时长：新增于长按发送语音功能，允许为空
    if "voice_duration" not in column_names:
        sync_conn.execute(text("ALTER TABLE cs_messages ADD COLUMN voice_duration INTEGER"))


async def init_db() -> None:
    """
    根据已定义的数据模型，在数据库中创建所有尚不存在的表。

    注意：
    - 这是开发初期的简易建表方式，适合快速验证。
    - 后期表结构变更应使用 Alembic 迁移工具，避免直接改表造成数据丢失。
    - create_all 只会创建"不存在的表"，不会修改已存在的表结构；
      因此建表后额外调用 [_ensure_user_columns]、[_ensure_dish_columns]、
      [_ensure_order_columns]、[_ensure_order_item_columns] 与
      [_ensure_cs_message_columns] 为旧库幂等补齐新增列。
      addresses 表由 create_all 自动创建，无需手动补列。

    实现要点：
    - 必须先导入所有模型模块，SQLAlchemy 才能知道要创建哪些表；
      这里用 `import ...  # noqa: F401` 导入模块本身（暂不直接使用其符号）。
    - 通过 conn.run_sync 把同步的 create_all 适配到异步连接上执行。
    """
    # 导入所有模型，确保它们注册到 Base.metadata 中
    # 每新增一个模型，都要在这里 import 一次，否则 create_all 不会建对应的表
    import app.models.user  # noqa: F401
    import app.models.dish  # noqa: F401
    import app.models.order  # noqa: F401
    import app.models.cart  # noqa: F401
    # 收货地址表：新增于地址管理功能，create_all 会据此自动建 addresses 表
    import app.models.address  # noqa: F401
    # 客服即时通信表：会话 cs_conversations 与消息 cs_messages，由 create_all 自动建表
    import app.models.customer_service  # noqa: F401

    # 在异步连接上以同步方式执行建表操作
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # 为旧版本已存在的表补齐新增字段（幂等）
        await conn.run_sync(_ensure_user_columns)
        await conn.run_sync(_ensure_dish_columns)
        await conn.run_sync(_ensure_order_columns)
        await conn.run_sync(_ensure_order_item_columns)
        await conn.run_sync(_ensure_cs_message_columns)
