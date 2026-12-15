"""
菜品数据模型
============

对应数据库表 dishes，存储管理端上架的菜品信息。

字段说明：
    id          主键，自增
    name        菜品名称
    image       菜品图片 URL（存在对象存储里，这里只存访问地址）
    price       价格（元，float；生产可改 Decimal 或分为单位更精确）
    unit        售卖单位（如 份/斤/盒/袋，默认「份」）
    weight_g    每单位净含量（克，可空；单位为「斤」时固定 500）
    category    分类（可选，如 蔬菜/水果/肉类）
    description 描述（可选）
    stock       库存（可选；本期下单不做库存锁定，仅做展示）
    is_active   是否上架：True 上架、False 下架（逻辑删除，不物理删数据）
    created_at  创建时间
    updated_at  最后更新时间（每次修改自动刷新）
"""

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class Dish(Base):
    """菜品表模型。"""

    __tablename__ = "dishes"

    # 主键
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    # 菜品名称
    name: Mapped[str] = mapped_column(String(100), nullable=False)

    # 图片 URL，可为空（先上架后补图）
    image: Mapped[str | None] = mapped_column(String(500))

    # 价格（元）
    price: Mapped[float] = mapped_column(Float, nullable=False)

    # 售卖单位：管理端在价格左侧选择（份/斤/盒/袋/把/个/瓶/箱等），默认「份」
    # server_default 用于旧库 ALTER TABLE 补列时给历史数据回填默认值
    unit: Mapped[str] = mapped_column(
        String(10), nullable=False, default="份", server_default="份"
    )

    # 每单位净含量（克）：用于告诉用户「一份/一斤大约多少克」
    # 可空（如按瓶/个售卖不标克重）；单位为「斤」时由 CRUD 固定写入 500
    weight_g: Mapped[int | None] = mapped_column(Integer)

    # 分类，加索引便于按分类筛选
    category: Mapped[str | None] = mapped_column(String(50), index=True)

    # 描述
    description: Mapped[str | None] = mapped_column(Text)

    # 库存（可空）
    stock: Mapped[int | None] = mapped_column(Integer)

    # 是否上架：默认 True；下架时置 False
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    # 创建时间
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())

    # 更新时间：每次更新记录时由数据库自动刷新
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, server_default=func.now(), onupdate=func.now()
    )
