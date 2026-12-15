"""
购物车数据模型
==============

对应数据库表 cart_items，只保存三件事：哪个用户、哪个菜品、买多少。

设计要点：
    - 不存菜品名称、单价、图片等快照。菜品可能涨价/掉价/下架，
      所以这些字段一律在查询购物车时实时从 dishes 表读取，避免展示过期价格。
    - dish_id 故意不加外键：菜品被物理删除时购物车记录仍保留，
      接口会把该条目标成「已不存在」，让用户自己移除，不直接级联删数据。
    - user_id + dish_id 加联合唯一约束：同一用户重复加购时只累加数量。
"""

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class CartItem(Base):
    """购物车条目模型（一个用户 + 一个菜品一条记录）。"""

    __tablename__ = "cart_items"

    # 联合唯一约束：防止并发/重复请求产生同一用户同一菜品的多条记录
    __table_args__ = (
        UniqueConstraint("user_id", "dish_id", name="uq_cart_user_dish"),
    )

    # 主键
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 所属用户 id，外键关联 users.id；加索引便于按用户查询整个购物车
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), nullable=False, index=True
    )

    # 菜品 id：不加外键，菜品删除后购物车记录仍可被读取并标记为失效
    dish_id: Mapped[int] = mapped_column(Integer, nullable=False)

    # 数量（由接口层校验 > 0）
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)

    # 创建 / 更新时间
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
