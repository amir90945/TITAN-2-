from __future__ import annotations

from html import escape


def header(title: str, subtitle: str | None = None) -> str:
    text = f"╭─ <b>{escape(title)}</b>"
    if subtitle:
        text += f"\n│ {escape(subtitle)}"
    return text + "\n╰──────────────"


def progress_bar(current: int, target: int, width: int = 8) -> str:
    if target <= 0:
        return "▱" * width
    current = max(0, min(current, target))
    filled = round(width * current / target)
    return "▰" * filled + "▱" * (width - filled)


def money(value: int) -> str:
    return f"{int(value):,} تومان"


def status_badge(status: str) -> str:
    return {
        "AWAITING_RECEIPT": "🟡 منتظر فیش",
        "PENDING_REVIEW": "🔵 در حال بررسی",
        "APPROVED": "🟢 تأییدشده",
        "REJECTED": "🔴 ردشده",
        "CANCELLED": "⚫ لغوشده",
        "OPEN": "🟢 باز",
        "CLOSED": "⚫ بسته",
        "AVAILABLE": "🟢 فعال",
        "RESERVED": "🟡 رزرو شده",
        "USED": "⚫ استفاده‌شده",
    }.get(status, escape(status))
