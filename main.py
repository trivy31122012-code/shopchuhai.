from __future__ import annotations

import asyncio
import logging
from logging.handlers import RotatingFileHandler

from aiohttp import web
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from bots.approval_bot import router as approval_router
from bots.customer_bot import router as customer_router
from bots.management_bot import router as management_router
from config import BotConfig, load_config
from database.backup import create_backup
from database.connection import DatabaseManager
from database.migrations import run_migrations
from middlewares.auth import StaffAuthMiddleware
from middlewares.throttle import ThrottleMiddleware
from services.notification_service import NotificationService
from services.payment_service import PaymentService
from services.rbac import StaffRole
from services.wallet_service import WalletService
from services.webhook_server import create_webhook_app


def setup_logging(config: BotConfig) -> None:
    log_file = config.logs_dir / "chu_hai_roblox.log"
    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s")
    file_handler = RotatingFileHandler(log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)

    root = logging.getLogger()
    root.setLevel(getattr(logging, config.log_level, logging.INFO))
    root.handlers.clear()
    root.addHandler(file_handler)
    root.addHandler(stream_handler)


async def backup_loop(db: DatabaseManager, config: BotConfig) -> None:
    interval_sec = max(1, config.backup_interval_hours) * 3600
    while True:
        await asyncio.sleep(interval_sec)
        try:
            path = await create_backup(db, config.backups_dir, config.backup_keep_count)
            logging.getLogger("backup").info("Đã sao lưu SQLite: %s", path.name)
        except Exception:
            logging.getLogger("backup").exception("Lỗi khi sao lưu database")


async def main() -> None:
    config = load_config()
    setup_logging(config)
    logger = logging.getLogger("main")

    for label, token in (
        ("CUSTOMER_BOT_TOKEN", config.customer_token),
        ("APPROVAL_BOT_TOKEN", config.approval_token),
        ("MANAGEMENT_BOT_TOKEN", config.management_token),
    ):
        if not token or token.startswith("123456:ABC"):
            raise RuntimeError(f"Thiếu hoặc chưa cấu hình {label} trong file .env")

    db = DatabaseManager(config.db_path)
    await run_migrations(db, config.super_admin_ids)
    logger.info("Database sẵn sàng tại %s", config.db_path)

    customer_bot = Bot(config.customer_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    approval_bot = Bot(config.approval_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    management_bot = Bot(config.management_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

    dp_customer = Dispatcher()
    dp_approval = Dispatcher()
    dp_management = Dispatcher()

    dp_customer.include_router(customer_router)
    dp_approval.include_router(approval_router)
    dp_management.include_router(management_router)

    for dp in (dp_customer, dp_approval, dp_management):
        dp.update.outer_middleware(ThrottleMiddleware(config.rate_limit_seconds))

    approval_auth = StaffAuthMiddleware(db, config.super_admin_ids)
    management_auth = StaffAuthMiddleware(
        db,
        config.super_admin_ids,
        allowed_roles={
            StaffRole.SUPER_ADMIN,
            StaffRole.MANAGER,
            StaffRole.ORDER_STAFF,
            StaffRole.FRUIT_STAFF,
        },
    )
    dp_approval.update.outer_middleware(approval_auth)
    dp_management.update.outer_middleware(management_auth)

    wallet_service = WalletService(db)
    notification_service = NotificationService(
        db=db,
        customer_bot=customer_bot,
        approval_bot=approval_bot,
        management_bot=management_bot,
        super_admin_ids=config.super_admin_ids,
    )
    payment_service = PaymentService(
        db=db,
        config=config,
        wallet=wallet_service,
        notifier=notification_service,
    )

    shared_ctx = {
        "db": db,
        "config": config,
        "customer_bot": customer_bot,
        "approval_bot": approval_bot,
        "management_bot": management_bot,
        "wallet_service": wallet_service,
        "notification_service": notification_service,
        "payment_service": payment_service,
    }

    webhook_app = create_webhook_app(config, payment_service)
    webhook_runner = web.AppRunner(webhook_app)
    await webhook_runner.setup()
    webhook_site = web.TCPSite(webhook_runner, config.webhook_host, config.webhook_port)
    await webhook_site.start()
    logger.info("Webhook server lắng nghe tại http://%s:%s", config.webhook_host, config.webhook_port)

    backup_task = asyncio.create_task(backup_loop(db, config))
    try:
        logger.info("Khởi động đồng thời 3 bot CHÚ HẢI ROBLOX...")
        await asyncio.gather(
            dp_customer.start_polling(customer_bot, **shared_ctx),
            dp_approval.start_polling(approval_bot, **shared_ctx),
            dp_management.start_polling(management_bot, **shared_ctx),
        )
    finally:
        backup_task.cancel()
        await webhook_runner.cleanup()
        await asyncio.gather(
            customer_bot.session.close(),
            approval_bot.session.close(),
            management_bot.session.close(),
            return_exceptions=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
