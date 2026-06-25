from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


def normalize_database_url(value: str) -> str:
    """Convert Railway/Postgres URLs to SQLAlchemy's asyncpg URL."""
    value = value.strip().strip('"').strip("'")
    if value.startswith("postgres://"):
        return "postgresql+asyncpg://" + value.removeprefix("postgres://")
    if value.startswith("postgresql://"):
        return "postgresql+asyncpg://" + value.removeprefix("postgresql://")
    if value.startswith("sqlite:///") and not value.startswith("sqlite+aiosqlite:///"):
        return "sqlite+aiosqlite:///" + value.removeprefix("sqlite:///")
    return value


def parse_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, str(default)).strip()
    try:
        value = int(raw)
    except ValueError as exc:
        raise RuntimeError(f"{name} must be numeric") from exc
    if value <= 0:
        raise RuntimeError(f"{name} must be greater than zero")
    return value


@dataclass(frozen=True, slots=True)
class Config:
    bot_token: str
    admin_ids: frozenset[int]
    database_url: str
    port: int
    store_name: str
    environment: str
    startup_timeout_seconds: int = 90

    @classmethod
    def from_env(cls) -> "Config":
        load_dotenv()
        token = os.getenv("BOT_TOKEN", "").strip().strip('"').strip("'")
        raw_admins = os.getenv("ADMIN_IDS", "").strip()
        environment = os.getenv("RAILWAY_ENVIRONMENT_NAME", "local").strip() or "local"
        raw_database_url = os.getenv("DATABASE_URL", "").strip()
        if not raw_database_url:
            if environment != "local":
                raise RuntimeError(
                    "DATABASE_URL is missing. Add PostgreSQL to Railway and add "
                    "DATABASE_URL as a reference variable in the bot service."
                )
            raw_database_url = "sqlite+aiosqlite:///./vpn_shop.db"

        if "${{" in raw_database_url:
            raise RuntimeError(
                "DATABASE_URL contains an unresolved Railway reference. In the bot "
                "service, use Add Reference Variable and select DATABASE_URL from "
                "the PostgreSQL service."
            )

        store_name = os.getenv("STORE_NAME", "NOVA VPN").strip() or "NOVA VPN"

        if not token:
            raise RuntimeError("BOT_TOKEN is missing")
        if ":" not in token:
            raise RuntimeError("BOT_TOKEN has an invalid format")
        if not raw_admins:
            raise RuntimeError("ADMIN_IDS is missing")

        try:
            admin_ids = frozenset(
                int(value.strip()) for value in raw_admins.split(",") if value.strip()
            )
        except ValueError as exc:
            raise RuntimeError("ADMIN_IDS must contain comma-separated numeric IDs") from exc

        if not admin_ids:
            raise RuntimeError("At least one admin ID is required")

        return cls(
            bot_token=token,
            admin_ids=admin_ids,
            database_url=normalize_database_url(raw_database_url),
            port=parse_positive_int("PORT", 8080),
            store_name=store_name,
            environment=environment,
            startup_timeout_seconds=parse_positive_int("STARTUP_TIMEOUT_SECONDS", 90),
        )
