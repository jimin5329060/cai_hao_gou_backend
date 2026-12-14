"""
管理员账号初始化脚本
====================

用途：
    正式登录体系下，管理端需要一个 role=admin 的账号才能调用管理接口。
    本脚本用于创建（或提升）一个管理员账号。

运行方式（在 backend 目录下执行）：
    .venv/bin/python -m scripts.create_admin --phone 13800000000 --password 123456 --nickname 管理员

参数：
    --phone     管理员手机号（必填）
    --password  登录密码（必填）
    --nickname  昵称（可选）

幂等性说明：
    若该手机号已存在：
        - 已是管理员 -> 提示已存在，不做改动
        - 是普通用户 -> 提升为管理员
    避免重复执行产生重复账号。
"""

import argparse
import asyncio

from app.core.database import AsyncSessionLocal, init_db
from app.core.security import hash_password
from app.crud import user as crud_user


async def create_or_promote_admin(phone: str, password: str, nickname: str | None) -> None:
    """
    创建管理员账号；若手机号已存在则尝试提升为管理员。

    Args:
        phone: 管理员手机号
        password: 明文密码（脚本内部会哈希后存储）
        nickname: 昵称，可选
    """
    # 确保数据表已创建（脚本可能先于服务首次运行）
    await init_db()

    # 打开一个数据库会话完成操作
    async with AsyncSessionLocal() as db:
        existing = await crud_user.get_user_by_phone(db, phone)

        # 已存在：根据当前角色决定是否提升
        if existing is not None:
            if existing.role == "admin":
                print(f"[跳过] 管理员已存在：{existing.phone}（id={existing.id}）")
                return
            existing.role = "admin"
            await db.commit()
            print(f"[提升] 已将用户 {existing.phone}（id={existing.id}）提升为管理员")
            return

        # 不存在：创建新管理员
        admin = await crud_user.create_user(
            db,
            phone=phone,
            password_hash=hash_password(password),
            nickname=nickname,
            role="admin",
        )
        print(f"[创建] 管理员创建成功：{admin.phone}（id={admin.id}）")


def main() -> None:
    """解析命令行参数并执行管理员初始化。"""
    parser = argparse.ArgumentParser(description="创建或提升菜好购管理员账号")
    parser.add_argument("--phone", required=True, help="管理员手机号")
    parser.add_argument("--password", required=True, help="登录密码")
    parser.add_argument("--nickname", default=None, help="昵称（可选）")
    args = parser.parse_args()

    # 以异步方式执行
    asyncio.run(create_or_promote_admin(args.phone, args.password, args.nickname))


if __name__ == "__main__":
    main()
