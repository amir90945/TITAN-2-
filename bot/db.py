from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker, create_async_engine

from bot.models import Base, Product, Setting


DEFAULT_PRODUCTS = (10, 20, 30, 50, 100, 200)


def make_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url, pool_pre_ping=True)


def make_session_factory(engine: AsyncEngine) -> async_sessionmaker:
    return async_sessionmaker(engine, expire_on_commit=False)


async def init_database(engine: AsyncEngine, session_factory: async_sessionmaker) -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with session_factory() as session:
        existing = set((await session.scalars(select(Product.volume_gb))).all())
        for volume in DEFAULT_PRODUCTS:
            if volume not in existing:
                session.add(
                    Product(
                        title=f"بسته {volume} گیگابایت",
                        volume_gb=volume,
                        price_toman=0,
                        active=True,
                    )
                )

        defaults = {
            "card_number": "تنظیم نشده",
            "card_holder": "تنظیم نشده",
        }
        for key, value in defaults.items():
            if await session.get(Setting, key) is None:
                session.add(Setting(key=key, value=value))
        await session.commit()
