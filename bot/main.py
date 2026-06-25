from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeChat
from sqlalchemy.ext.asyncio import AsyncEngine

from bot.config import Config
from bot.db import init_database, make_engine, make_session_factory
from bot.health import HealthState, start_health_server
from bot.routers.admin import build_admin_router
from bot.routers.user import build_user_router

logger = logging.getLogger(__name__)


async def configure_commands(bot: Bot, admin_ids: frozenset[int]) -> None:
    user_commands = [
        BotCommand(command="start", description="خانه و منوی اصلی"),
        BotCommand(command="buy", description="خرید سرویس"),
        BotCommand(command="wallet", description="کیف پول و شارژ حساب"),
        BotCommand(command="orders", description="سفارش‌های من"),
        BotCommand(command="codes", description="کدهای تخفیف من"),
        BotCommand(command="referral", description="دعوت دوستان و جوایز"),
        BotCommand(command="support", description="پشتیبانی و تیکت"),
        BotCommand(command="cancel", description="لغو عملیات جاری"),
    ]
    await bot.set_my_commands(user_commands)
    for admin_id in admin_ids:
        try:
            await bot.set_my_commands(
                [*user_commands, BotCommand(command="admin", description="پنل مدیریت")],
                scope=BotCommandScopeChat(chat_id=admin_id),
            )
        except Exception:
            logger.warning("Could not set admin commands for chat %s", admin_id)


async def configure_bot_profile(bot: Bot, store_name: str) -> None:
    try:
        await bot.set_my_short_description(
            short_description=f"{store_name} | خرید فوری، کیف پول و پشتیبانی تیکتی"
        )
        await bot.set_my_description(
            description=(
                f"به {store_name} خوش آمدید. بسته موردنظر را انتخاب کنید و "
                "با کیف پول تحویل فوری بگیرید یا فیش کارت‌به‌کارت بفرستید. "
                "شارژ کیف پول و پشتیبانی تیکتی نیز داخل ربات در دسترس است."
            )
        )
    except Exception:
        logger.warning("Could not update bot profile text", exc_info=True)


async def configure_bot_best_effort(
    bot: Bot,
    admin_ids: frozenset[int],
    store_name: str,
) -> None:
    try:
        async with asyncio.timeout(45):
            await configure_commands(bot, admin_ids)
            await configure_bot_profile(bot, store_name)
    except Exception:
        logger.warning("Non-critical Telegram profile setup failed", exc_info=True)


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )

    config = Config.from_env()
    health_state = HealthState(environment=config.environment)
    health_runner = await start_health_server(config.port, health_state)
    logger.info("Health server listening on 0.0.0.0:%s", config.port)

    engine: AsyncEngine | None = None
    bot: Bot | None = None
    profile_task: asyncio.Task[None] | None = None

    try:
        health_state.set_phase("database")
        logger.info("Connecting to database and creating missing tables")
        engine = make_engine(config.database_url)
        session_factory = make_session_factory(engine)
        async with asyncio.timeout(config.startup_timeout_seconds):
            await init_database(engine, session_factory)
        logger.info("Database is ready")

        dispatcher = Dispatcher(storage=MemoryStorage())
        dispatcher.include_router(build_admin_router(config, session_factory))
        dispatcher.include_router(build_user_router(config, session_factory))

        health_state.set_phase("telegram")
        bot = Bot(
            token=config.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML),
        )

        async with asyncio.timeout(config.startup_timeout_seconds):
            await bot.delete_webhook(drop_pending_updates=True)
            me = await bot.get_me()

        health_state.bot_username = me.username or ""
        health_state.ready = True
        health_state.set_phase("polling")
        logger.info("Bot @%s is ready; starting long polling", me.username)

        profile_task = asyncio.create_task(
            configure_bot_best_effort(bot, config.admin_ids, config.store_name),
            name="configure-bot-profile",
        )
        await dispatcher.start_polling(
            bot,
            allowed_updates=dispatcher.resolve_used_update_types(),
            handle_signals=True,
            close_bot_session=False,
        )
    except asyncio.TimeoutError as exc:
        health_state.set_error(exc)
        logger.exception(
            "Startup timed out after %s seconds. Check DATABASE_URL, PostgreSQL "
            "status, BOT_TOKEN, and Railway outbound connectivity.",
            config.startup_timeout_seconds,
        )
        raise
    except Exception as exc:
        health_state.set_error(exc)
        logger.exception("Fatal startup/runtime error")
        raise
    finally:
        health_state.ready = False
        health_state.phase = "stopping"
        if profile_task is not None:
            profile_task.cancel()
            with suppress(asyncio.CancelledError):
                await profile_task
        if bot is not None:
            await bot.session.close()
        if engine is not None:
            await engine.dispose()
        await health_runner.cleanup()


if __name__ == "__main__":
    asyncio.run(main())
