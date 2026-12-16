"""
收货地址数据模型
================

对应数据库表 addresses，存储每个用户保存的收货地址。

字段说明：
    id            主键，自增
    user_id       所属用户 id，外键关联 users.id，按用户隔离并加索引
    receiver      收货人姓名
    phone         收货人手机号（配送联系用，可与登录手机号不同）
    province      省/直辖市
    city          城市
    district      区/县
    detail        详细地址（街道、门牌号等）
    tag           地址标签：家 / 公司 / 学校 / 其他，可空
    is_default    是否默认地址：True 一个用户至多一条
    created_at    创建时间
    updated_at    更新时间

设计要点：
    - 默认地址的「唯一性」由业务层保证：设置某地址为默认时，先把该用户其他地址
      取消默认，再把目标地址设为默认（在同一事务内完成）。数据库层面不加唯一约束，
      因为 SQLite 对「部分唯一」支持有限，交给 service 层更清晰可控。
    - 订单会冗余快照收货信息（见 orders 表新增字段），因此用户后续修改或删除地址，
      不影响历史订单的收货信息。
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Address(Base):
    """收货地址表模型。"""

    __tablename__ = "addresses"

    # 主键
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 所属用户 id，外键关联 users.id，加索引便于按用户查地址列表
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )

    # 收货人姓名
    receiver: Mapped[str] = mapped_column(String(50), nullable=False)

    # 收货人手机号（配送联系用）
    phone: Mapped[str] = mapped_column(String(20), nullable=False)

    # 省/直辖市
    province: Mapped[str] = mapped_column(String(50), nullable=False)

    # 城市
    city: Mapped[str] = mapped_column(String(50), nullable=False)

    # 区/县
    district: Mapped[str] = mapped_column(String(50), nullable=False)

    # 详细地址
    detail: Mapped[str] = mapped_column(String(200), nullable=False)

    # 地址标签：家 / 公司 / 学校 / 其他，可空
    tag: Mapped[str | None] = mapped_column(String(20))

    # 是否默认地址：一个用户至多一条为 True，由 service 层保证
    is_default: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, index=True
    )

    # 创建 / 更新时间
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
