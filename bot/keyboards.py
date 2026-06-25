from __future__ import annotations

from urllib.parse import quote

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)
from aiogram.utils.keyboard import InlineKeyboardBuilder

from bot.models import Product


BUY_TEXT = "🛍 خرید سرویس"
WALLET_TEXT = "💰 کیف پول"
ACCOUNT_TEXT = "👤 حساب من"
REWARDS_TEXT = "🎁 جوایز و دعوت"
SUPPORT_TEXT = "🎫 پشتیبانی"
HELP_TEXT = "ℹ️ راهنما"
ADMIN_TEXT = "🛠 مدیریت"
HOME_TEXT = "🏠 خانه"


def main_menu(is_admin: bool = False) -> ReplyKeyboardMarkup:
    rows = [
        [KeyboardButton(text=BUY_TEXT), KeyboardButton(text=WALLET_TEXT)],
        [KeyboardButton(text=ACCOUNT_TEXT), KeyboardButton(text=REWARDS_TEXT)],
        [KeyboardButton(text=SUPPORT_TEXT), KeyboardButton(text=HELP_TEXT)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=ADMIN_TEXT)])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        is_persistent=True,
        input_field_placeholder="یکی از گزینه‌ها را انتخاب کنید…",
    )


def back_keyboard(
    callback_data: str,
    text: str = "↩️ بازگشت",
    *,
    home: bool = False,
) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=text, callback_data=callback_data)]]
    if home and callback_data != "flow:home":
        rows.append([InlineKeyboardButton(text="🏠 خانه", callback_data="flow:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def home_keyboard(is_admin: bool = False) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⚡ خرید سریع", callback_data="nav:products")
    builder.button(text="💰 کیف پول", callback_data="nav:wallet")
    builder.button(text="📦 سفارش‌های من", callback_data="nav:orders")
    builder.button(text="🎟 کدهای من", callback_data="nav:codes")
    builder.button(text="👥 دعوت و جایزه", callback_data="nav:referral")
    builder.button(text="🎫 پشتیبانی", callback_data="nav:support")
    if is_admin:
        builder.button(text="🛠 داشبورد مدیریت", callback_data="admin:home")
    builder.adjust(2, 2, 2, 1)
    return builder.as_markup()


def account_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="💰 کیف پول", callback_data="nav:wallet"),
                InlineKeyboardButton(text="📦 سفارش‌ها", callback_data="nav:orders"),
            ],
            [
                InlineKeyboardButton(text="🎟 کدهای تخفیف", callback_data="nav:codes"),
                InlineKeyboardButton(text="👥 دعوت و جوایز", callback_data="nav:referral"),
            ],
            [InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home")],
        ]
    )


def products_keyboard(
    products: list[Product], available_counts: dict[int, int] | None = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    counts = available_counts or {}
    for product in products:
        available = counts.get(product.id, 0)
        price = f"{product.price_toman:,} تومان"
        volume = f"{product.volume_gb} GB" if product.volume_gb else product.title
        if available > 0:
            text = f"⚡ {volume}  •  {price}"
            callback = f"buy:{product.id}"
        else:
            text = f"⛔ {volume}  •  ناموجود"
            callback = "noop:soldout"
        builder.button(text=text, callback_data=callback)
    builder.button(text="↩️ بازگشت به خانه", callback_data="nav:home")
    builder.adjust(1)
    return builder.as_markup()


def discount_choice_keyboard(product_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎟 استفاده از کد تخفیف",
                    callback_data=f"discount:{product_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="ادامه بدون تخفیف ➜",
                    callback_data=f"nodiscount:{product_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="↩️ انتخاب بسته دیگر", callback_data="nav:products"
                )
            ],
        ]
    )


def payment_method_keyboard(product_id: int, wallet_enabled: bool = True) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if wallet_enabled:
        rows.append(
            [
                InlineKeyboardButton(
                    text="⚡ پرداخت فوری از کیف پول",
                    callback_data=f"pay:wallet:{product_id}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text="💳 کارت‌به‌کارت و ارسال فیش",
                callback_data=f"pay:card:{product_id}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="↩️ بازگشت به تخفیف", callback_data=f"flow:product:{product_id}"
            )
        ]
    )
    rows.append([InlineKeyboardButton(text="🏠 خانه", callback_data="flow:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def payment_keyboard(order_id: int, product_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="↩️ تغییر روش پرداخت",
                    callback_data=f"order:back:{order_id}:{product_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ لغو سفارش",
                    callback_data=f"order:cancel:{order_id}",
                )
            ],
            [InlineKeyboardButton(text="🎫 تماس با پشتیبانی", callback_data="nav:support")],
        ]
    )


def wallet_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="➕ شارژ کیف پول", callback_data="wallet:topup"),
                InlineKeyboardButton(text="⚡ خرید سرویس", callback_data="nav:products"),
            ],
            [InlineKeyboardButton(text="📜 گردش حساب", callback_data="wallet:history")],
            [InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home")],
        ]
    )


def wallet_topup_payment_keyboard(topup_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="↩️ تغییر مبلغ",
                    callback_data=f"topup:back:{topup_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="❌ لغو شارژ",
                    callback_data=f"topup:cancel:{topup_id}",
                )
            ],
            [InlineKeyboardButton(text="💰 کیف پول", callback_data="flow:wallet")],
        ]
    )


def wallet_insufficient_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ شارژ کیف پول", callback_data="wallet:topup")],
            [InlineKeyboardButton(text="💳 پرداخت با کارت", callback_data="checkout:card")],
            [InlineKeyboardButton(text="↩️ بازگشت به بسته‌ها", callback_data="nav:products")],
        ]
    )


def support_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ ثبت تیکت جدید", callback_data="support:new")],
            [InlineKeyboardButton(text="📨 تیکت‌های من", callback_data="support:list")],
            [InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home")],
        ]
    )


def user_tickets_keyboard(ticket_ids: list[int]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for ticket_id in ticket_ids:
        builder.button(
            text=f"✍️ پاسخ به تیکت #{ticket_id}",
            callback_data=f"userticket:reply:{ticket_id}",
        )
    builder.button(text="➕ تیکت جدید", callback_data="support:new")
    builder.button(text="↩️ مرکز پشتیبانی", callback_data="nav:support")
    builder.button(text="🏠 خانه", callback_data="nav:home")
    builder.adjust(1)
    return builder.as_markup()


def referral_keyboard(link: str) -> InlineKeyboardMarkup:
    share_url = (
        "https://t.me/share/url?url="
        + quote(link, safe="")
        + "&text="
        + quote("با لینک من وارد شو و سرویس بگیر 🎁", safe="")
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📤 ارسال لینک برای دوستان", url=share_url)],
            [InlineKeyboardButton(text="↩️ حساب من", callback_data="nav:account")],
            [InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home")],
        ]
    )


def admin_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    buttons = [
        ("📊 داشبورد", "admin:home"),
        ("🧾 سفارش‌های در انتظار", "admin:orders"),
        ("💰 فیش‌های شارژ کیف پول", "admin:wallets"),
        ("🎫 تیکت‌های باز", "admin:tickets"),
        ("📦 مدیریت بسته‌ها", "admin:products"),
        ("🔗 مدیریت موجودی", "admin:stock"),
        ("💳 اطلاعات پرداخت", "admin:payment"),
        ("👥 کاربران و آمار", "admin:userstats"),
        ("✉️ پیام خصوصی", "admin:messageuser"),
        ("🎟 ساخت کد تخفیف", "admin:discount"),
        ("🔎 کدهای یک کاربر", "admin:discountlookup"),
        ("🏠 منوی کاربران", "nav:home"),
    ]
    for text, callback in buttons:
        builder.button(text=text, callback_data=callback)
    builder.adjust(2, 2, 2, 2, 2, 1, 1)
    return builder.as_markup()


def products_admin_keyboard(products: list[Product]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ افزودن بسته جدید", callback_data="admin:addproduct")
    for product in products:
        status = "🟢" if product.active else "⚫"
        builder.button(
            text=f"{status} {product.title}  •  {product.price_toman:,}",
            callback_data=f"admin:product:{product.id}",
        )
    builder.button(text="↩️ داشبورد مدیریت", callback_data="admin:home")
    builder.adjust(1)
    return builder.as_markup()


def product_manage_keyboard(product_id: int, active: bool) -> InlineKeyboardMarkup:
    toggle_text = "⏸ غیرفعال‌کردن" if active else "▶️ فعال‌کردن"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="💰 تغییر قیمت",
                    callback_data=f"admin:editprice:{product_id}",
                ),
                InlineKeyboardButton(
                    text="🔗 افزودن لینک",
                    callback_data=f"adminstock:{product_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=toggle_text,
                    callback_data=f"admin:toggleproduct:{product_id}",
                )
            ],
            [InlineKeyboardButton(text="↩️ همه بسته‌ها", callback_data="admin:products")],
        ]
    )


def stock_product_keyboard(
    products: list[Product], available_counts: dict[int, int] | None = None
) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    counts = available_counts or {}
    for product in products:
        builder.button(
            text=f"{product.title}  •  موجودی {counts.get(product.id, 0)}",
            callback_data=f"adminstock:{product.id}",
        )
    builder.button(text="↩️ داشبورد مدیریت", callback_data="admin:home")
    builder.adjust(1)
    return builder.as_markup()


def order_review_keyboard(order_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ تأیید و تحویل", callback_data=f"order:approve:{order_id}"),
                InlineKeyboardButton(text="❌ رد پرداخت", callback_data=f"order:reject:{order_id}"),
            ],
            [InlineKeyboardButton(text="↩️ سفارش‌های در انتظار", callback_data="admin:orders")],
        ]
    )


def wallet_topup_review_keyboard(topup_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ تأیید و شارژ", callback_data=f"topup:approve:{topup_id}"
                ),
                InlineKeyboardButton(
                    text="❌ رد فیش", callback_data=f"topup:reject:{topup_id}"
                ),
            ],
            [InlineKeyboardButton(text="↩️ فیش‌های کیف پول", callback_data="admin:wallets")],
        ]
    )


def ticket_admin_keyboard(ticket_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✍️ پاسخ", callback_data=f"ticket:reply:{ticket_id}")],
            [InlineKeyboardButton(text="✅ بستن تیکت", callback_data=f"ticket:close:{ticket_id}")],
            [InlineKeyboardButton(text="↩️ تیکت‌های باز", callback_data="admin:tickets")],
        ]
    )


def discount_percent_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for percent in (5, 10, 15, 20, 25):
        builder.button(text=f"{percent}٪", callback_data=f"discountpercent:{percent}")
    builder.button(text="↩️ داشبورد مدیریت", callback_data="admin:home")
    builder.adjust(5, 1)
    return builder.as_markup()


def user_ticket_reply_keyboard(ticket_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✍️ پاسخ به همین تیکت",
                    callback_data=f"userticket:reply:{ticket_id}",
                )
            ],
            [InlineKeyboardButton(text="📨 همه تیکت‌ها", callback_data="support:list")],
            [InlineKeyboardButton(text="🏠 خانه", callback_data="nav:home")],
        ]
    )


def admin_user_keyboard(user_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✉️ ارسال پیام خصوصی",
                    callback_data=f"admin:msg:{user_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text="🎟 مشاهده کدهای تخفیف",
                    callback_data=f"admin:usercodes:{user_id}",
                )
            ],
            [InlineKeyboardButton(text="🔎 جست‌وجوی کاربر دیگر", callback_data="admin:userstats")],
            [InlineKeyboardButton(text="↩️ داشبورد", callback_data="admin:home")],
        ]
    )
