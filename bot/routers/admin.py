from __future__ import annotations

import random
from html import escape

from aiogram import Bot, F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from bot.config import Config
from bot.keyboards import (
    admin_menu,
    admin_user_keyboard,
    back_keyboard,
    discount_percent_keyboard,
    order_review_keyboard,
    product_manage_keyboard,
    products_admin_keyboard,
    stock_product_keyboard,
    ticket_admin_keyboard,
    user_ticket_reply_keyboard,
    wallet_topup_review_keyboard,
)
from bot.models import (
    DiscountCode,
    InventoryItem,
    Order,
    Product,
    Setting,
    Ticket,
    TicketMessage,
    User,
    WalletAccount,
    WalletTopUp,
    utcnow,
)
from bot.services import (
    approve_order,
    approve_wallet_topup,
    create_admin_discount,
    create_referral_purchase_rewards,
    fulfill_pending_rewards,
    get_wallet_balance,
    reject_order,
    reject_wallet_topup,
)
from bot.states import AdminStates
from bot.ui import header, money, status_badge


def build_admin_router(config: Config, session_factory: async_sessionmaker) -> Router:
    router = Router(name="admin")

    def is_admin(user_id: int) -> bool:
        return user_id in config.admin_ids

    async def deny(callback: CallbackQuery) -> bool:
        if is_admin(callback.from_user.id):
            return False
        await callback.answer("دسترسی مدیریت ندارید.", show_alert=True)
        return True

    async def find_user(session: AsyncSession, raw: str) -> User | None:
        value = raw.strip().lstrip("@")
        if value.isdigit():
            return await session.get(User, int(value))
        return await session.scalar(
            select(User).where(func.lower(User.username) == value.lower())
        )

    async def dashboard_text() -> str:
        async with session_factory() as session:
            users = int(await session.scalar(select(func.count(User.id))) or 0)
            approved = int(
                await session.scalar(
                    select(func.count(Order.id)).where(Order.status == "APPROVED")
                )
                or 0
            )
            pending = int(
                await session.scalar(
                    select(func.count(Order.id)).where(Order.status == "PENDING_REVIEW")
                )
                or 0
            )
            pending_wallets = int(
                await session.scalar(
                    select(func.count(WalletTopUp.id)).where(
                        WalletTopUp.status == "PENDING_REVIEW"
                    )
                )
                or 0
            )
            revenue = int(
                await session.scalar(
                    select(func.coalesce(func.sum(Order.final_price), 0)).where(
                        Order.status == "APPROVED"
                    )
                )
                or 0
            )
            wallet_total = int(
                await session.scalar(
                    select(func.coalesce(func.sum(WalletAccount.balance_toman), 0))
                )
                or 0
            )
            tickets = int(
                await session.scalar(
                    select(func.count(Ticket.id)).where(Ticket.status == "OPEN")
                )
                or 0
            )
            stock = int(
                await session.scalar(
                    select(func.count(InventoryItem.id)).where(
                        InventoryItem.is_used.is_(False)
                    )
                )
                or 0
            )

        return (
            f"{header('داشبورد مدیریت', config.store_name)}\n\n"
            f"👥 کاربران: <b>{users}</b>\n"
            f"✅ فروش موفق: <b>{approved}</b>\n"
            f"🧾 فیش خرید در انتظار: <b>{pending}</b>\n"
            f"💰 فیش شارژ در انتظار: <b>{pending_wallets}</b>\n"
            f"🎫 تیکت باز: <b>{tickets}</b>\n"
            f"🔗 موجودی کل لینک‌ها: <b>{stock}</b>\n"
            f"🏦 مانده کل کیف پول‌ها: <b>{money(wallet_total)}</b>\n"
            f"💵 فروش ثبت‌شده: <b>{money(revenue)}</b>"
        )

    async def show_products_admin(message: Message) -> None:
        async with session_factory() as session:
            products = (
                await session.scalars(
                    select(Product).order_by(Product.volume_gb, Product.id)
                )
            ).all()
        await message.answer(
            f"{header('مدیریت بسته‌ها', f'تعداد: {len(products)}')}\n\n"
            "برای ویرایش روی هر بسته بزنید.",
            reply_markup=products_admin_keyboard(list(products)),
        )

    async def show_stock_admin(message: Message) -> None:
        async with session_factory() as session:
            products = (
                await session.scalars(
                    select(Product)
                    .where(Product.active.is_(True))
                    .order_by(Product.volume_gb, Product.id)
                )
            ).all()
            rows = (
                await session.execute(
                    select(InventoryItem.product_id, func.count(InventoryItem.id))
                    .where(InventoryItem.is_used.is_(False))
                    .group_by(InventoryItem.product_id)
                )
            ).all()
            counts = {product_id: count for product_id, count in rows}
        await message.answer(
            f"{header('مدیریت موجودی')}\n\n"
            "بسته را انتخاب کنید و لینک‌ها را هرکدام در یک خط بفرستید:",
            reply_markup=stock_product_keyboard(list(products), counts),
        )

    async def show_pending_orders(message: Message) -> None:
        async with session_factory() as session:
            orders = (
                await session.scalars(
                    select(Order)
                    .options(joinedload(Order.product), joinedload(Order.user))
                    .where(Order.status == "PENDING_REVIEW")
                    .order_by(Order.id)
                    .limit(30)
                )
            ).all()
        if not orders:
            await message.answer(
                f"{header('سفارش‌های در انتظار')}\n\n✅ سفارشی برای بررسی وجود ندارد.",
                reply_markup=admin_menu(),
            )
            return
        for order in orders:
            caption = (
                f"{header('بررسی سفارش')}\n\n"
                f"🧾 سفارش: <code>#{order.id}</code>\n"
                f"👤 {escape(order.user.full_name)}\n"
                f"🔖 @{escape(order.user.username) if order.user.username else 'بدون یوزرنیم'}\n"
                f"🆔 <code>{order.user_id}</code>\n"
                f"📦 {escape(order.product.title)}\n"
                f"💳 <b>{money(order.final_price)}</b>"
            )
            if order.receipt_file_id:
                await message.answer_photo(
                    order.receipt_file_id,
                    caption=caption,
                    reply_markup=order_review_keyboard(order.id),
                )
            else:
                await message.answer(caption, reply_markup=order_review_keyboard(order.id))

    async def show_pending_wallets(message: Message) -> None:
        async with session_factory() as session:
            topups = (
                await session.scalars(
                    select(WalletTopUp)
                    .options(joinedload(WalletTopUp.user))
                    .where(WalletTopUp.status == "PENDING_REVIEW")
                    .order_by(WalletTopUp.id)
                    .limit(30)
                )
            ).all()
        if not topups:
            await message.answer(
                f"{header('فیش‌های شارژ کیف پول')}\n\n✅ فیشی برای بررسی وجود ندارد.",
                reply_markup=admin_menu(),
            )
            return
        for topup in topups:
            caption = (
                f"{header('بررسی شارژ کیف پول')}\n\n"
                f"🧾 درخواست: <code>#{topup.id}</code>\n"
                f"👤 {escape(topup.user.full_name)}\n"
                f"🔖 @{escape(topup.user.username) if topup.user.username else 'بدون یوزرنیم'}\n"
                f"🆔 <code>{topup.user_id}</code>\n"
                f"💰 مبلغ شارژ: <b>{money(topup.amount_toman)}</b>"
            )
            if topup.receipt_file_id:
                await message.answer_photo(
                    topup.receipt_file_id,
                    caption=caption,
                    reply_markup=wallet_topup_review_keyboard(topup.id),
                )
            else:
                await message.answer(
                    caption, reply_markup=wallet_topup_review_keyboard(topup.id)
                )

    async def show_open_tickets(message: Message) -> None:
        async with session_factory() as session:
            tickets = (
                await session.scalars(
                    select(Ticket)
                    .where(Ticket.status == "OPEN")
                    .order_by(Ticket.updated_at.desc())
                    .limit(20)
                )
            ).all()
            recent_by_ticket: dict[int, list[TicketMessage]] = {}
            for ticket in tickets:
                recent_by_ticket[ticket.id] = list(
                    (
                        await session.scalars(
                            select(TicketMessage)
                            .where(TicketMessage.ticket_id == ticket.id)
                            .order_by(TicketMessage.id.desc())
                            .limit(3)
                        )
                    ).all()
                )
        if not tickets:
            await message.answer(
                f"{header('تیکت‌های باز')}\n\n✅ تیکت بازی وجود ندارد.",
                reply_markup=admin_menu(),
            )
            return
        for ticket in tickets:
            conversation = []
            for item in reversed(recent_by_ticket[ticket.id]):
                sender = "🛠 مدیریت" if item.is_admin else "👤 کاربر"
                conversation.append(f"<b>{sender}:</b> {escape(item.text)}")
            await message.answer(
                f"{header(f'تیکت #{ticket.id}')}\n\n"
                f"👤 <code>{ticket.user_id}</code>\n"
                f"📌 {escape(ticket.subject)}\n\n"
                + "\n\n".join(conversation),
                reply_markup=ticket_admin_keyboard(ticket.id),
            )

    async def show_user_report(message: Message, user: User) -> None:
        async with session_factory() as session:
            total_orders, total_spent, total_volume = (
                await session.execute(
                    select(
                        func.count(Order.id),
                        func.coalesce(func.sum(Order.final_price), 0),
                        func.coalesce(func.sum(Product.volume_gb), 0),
                    )
                    .join(Product, Product.id == Order.product_id)
                    .where(Order.user_id == user.id, Order.status == "APPROVED")
                )
            ).one()
            invited = int(
                await session.scalar(
                    select(func.count(User.id)).where(User.referrer_id == user.id)
                )
                or 0
            )
            codes_count = int(
                await session.scalar(
                    select(func.count(DiscountCode.id)).where(
                        DiscountCode.owner_user_id == user.id
                    )
                )
                or 0
            )
            balance = await get_wallet_balance(session, user.id)
            pending_topups = int(
                await session.scalar(
                    select(func.count(WalletTopUp.id)).where(
                        WalletTopUp.user_id == user.id,
                        WalletTopUp.status == "PENDING_REVIEW",
                    )
                )
                or 0
            )
        username = f"@{user.username}" if user.username else "ندارد"
        await message.answer(
            f"{header('گزارش کاربر')}\n\n"
            f"👤 <b>{escape(user.full_name)}</b>\n"
            f"🆔 <code>{user.id}</code>\n"
            f"🔖 یوزرنیم: {escape(username)}\n"
            f"💰 موجودی کیف پول: <b>{money(balance)}</b>\n"
            f"🧾 شارژ در انتظار: <b>{pending_topups}</b>\n"
            f"✅ خرید موفق: <b>{int(total_orders or 0)}</b>\n"
            f"📊 حجم خرید: <b>{int(total_volume or 0)} گیگ</b>\n"
            f"💳 مبلغ کل خرید: <b>{money(int(total_spent or 0))}</b>\n"
            f"👥 دعوت‌ها: <b>{invited}</b>\n"
            f"🎟 کدهای تخفیف: <b>{codes_count}</b>",
            reply_markup=admin_user_keyboard(user.id),
        )

    async def show_user_codes(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            user = await session.get(User, user_id)
            codes = (
                await session.scalars(
                    select(DiscountCode)
                    .where(DiscountCode.owner_user_id == user_id)
                    .order_by(DiscountCode.id.desc())
                )
            ).all()
        if user is None:
            await message.answer("کاربر پیدا نشد.", reply_markup=admin_menu())
            return
        if not codes:
            await message.answer(
                "این کاربر کد تخفیفی ندارد.",
                reply_markup=admin_user_keyboard(user_id),
            )
            return
        lines = [header("کدهای تخفیف کاربر", f"ID: {user_id}")]
        for code in codes[:30]:
            lines.append(
                f"\n<code>{code.code}</code>  •  {code.percent}٪\n"
                f"{status_badge(code.status)}  •  تا {code.expires_at:%Y-%m-%d}"
            )
        await message.answer("\n".join(lines), reply_markup=admin_user_keyboard(user_id))

    @router.callback_query(F.data == "admin:home")
    async def admin_home(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        await state.clear()
        await callback.message.answer(await dashboard_text(), reply_markup=admin_menu())
        await callback.answer()

    @router.callback_query(
        F.data.in_(
            {
                "admin:payment",
                "admin:products",
                "admin:stock",
                "admin:orders",
                "admin:wallets",
                "admin:tickets",
                "admin:userstats",
                "admin:messageuser",
                "admin:discount",
                "admin:discountlookup",
            }
        )
    )
    async def admin_actions(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        action = callback.data.split(":")[1]
        await state.clear()

        if action == "payment":
            async with session_factory() as session:
                number = await session.get(Setting, "card_number")
                holder = await session.get(Setting, "card_holder")
            await state.set_state(AdminStates.waiting_card_number)
            await callback.message.answer(
                f"{header('تنظیم اطلاعات پرداخت', 'مرحله ۱ از ۲')}\n\n"
                f"شماره فعلی: <code>{escape(number.value if number else 'تنظیم نشده')}</code>\n"
                f"صاحب کارت: <b>{escape(holder.value if holder else 'تنظیم نشده')}</b>\n\n"
                "شماره کارت جدید را بدون فاصله ارسال کنید:",
                reply_markup=back_keyboard("admin:home", "↩️ داشبورد"),
            )
        elif action == "products":
            await show_products_admin(callback.message)
        elif action == "stock":
            await show_stock_admin(callback.message)
        elif action == "orders":
            await show_pending_orders(callback.message)
        elif action == "wallets":
            await show_pending_wallets(callback.message)
        elif action == "tickets":
            await show_open_tickets(callback.message)
        elif action == "userstats":
            await state.set_state(AdminStates.waiting_user_query)
            await callback.message.answer(
                f"{header('کاربران و آمار')}\n\n"
                "آیدی عددی یا یوزرنیم تلگرام کاربر را ارسال کنید:",
                reply_markup=back_keyboard("admin:home", "↩️ داشبورد"),
            )
        elif action == "messageuser":
            await state.set_state(AdminStates.waiting_message_user_query)
            await callback.message.answer(
                f"{header('پیام خصوصی به کاربر', 'مرحله ۱ از ۲')}\n\n"
                "آیدی عددی یا یوزرنیم تلگرام کاربر را ارسال کنید:",
                reply_markup=back_keyboard("admin:home", "↩️ داشبورد"),
            )
        elif action == "discount":
            await callback.message.answer(
                f"{header('ساخت کد تخفیف')}\n\nدرصد تخفیف را انتخاب کنید:",
                reply_markup=discount_percent_keyboard(),
            )
        elif action == "discountlookup":
            await state.set_state(AdminStates.waiting_discount_lookup)
            await callback.message.answer(
                f"{header('استعلام کدهای کاربر')}\n\n"
                "آیدی عددی یا یوزرنیم تلگرام کاربر را ارسال کنید:",
                reply_markup=back_keyboard("admin:home", "↩️ داشبورد"),
            )
        await callback.answer()

    @router.callback_query(F.data == "adminback:card")
    async def admin_back_card(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        await state.set_state(AdminStates.waiting_card_number)
        await callback.message.answer(
            f"{header('تنظیم اطلاعات پرداخت', 'مرحله ۱ از ۲')}\n\n"
            "شماره کارت جدید را بدون فاصله ارسال کنید:",
            reply_markup=back_keyboard("admin:home", "↩️ داشبورد"),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_card_number, F.text)
    async def card_number(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        normalized = message.text.replace(" ", "").replace("-", "").strip()
        if not normalized.isdigit() or not 12 <= len(normalized) <= 20:
            await message.answer("شماره کارت معتبر نیست؛ فقط عدد و بدون فاصله بفرستید.")
            return
        await state.update_data(card_number=normalized)
        await state.set_state(AdminStates.waiting_card_holder)
        await message.answer(
            f"{header('تنظیم اطلاعات پرداخت', 'مرحله ۲ از ۲')}\n\n"
            "نام صاحب کارت را ارسال کنید:",
            reply_markup=back_keyboard("adminback:card", "↩️ تغییر شماره کارت"),
        )

    @router.message(AdminStates.waiting_card_holder, F.text)
    async def card_holder(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        data = await state.get_data()
        async with session_factory() as session:
            async with session.begin():
                number = await session.get(Setting, "card_number")
                holder = await session.get(Setting, "card_holder")
                if number is None:
                    number = Setting(key="card_number", value="")
                    session.add(number)
                if holder is None:
                    holder = Setting(key="card_holder", value="")
                    session.add(holder)
                number.value = data["card_number"]
                holder.value = message.text.strip()
        await state.clear()
        await message.answer("✅ اطلاعات کارت ذخیره شد.", reply_markup=admin_menu())

    @router.callback_query(F.data.startswith("admin:product:"))
    async def product_details(callback: CallbackQuery) -> None:
        if await deny(callback):
            return
        product_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            product = await session.get(Product, product_id)
            available = int(
                await session.scalar(
                    select(func.count(InventoryItem.id)).where(
                        InventoryItem.product_id == product_id,
                        InventoryItem.is_used.is_(False),
                    )
                )
                or 0
            )
            sold = int(
                await session.scalar(
                    select(func.count(InventoryItem.id)).where(
                        InventoryItem.product_id == product_id,
                        InventoryItem.is_used.is_(True),
                    )
                )
                or 0
            )
        if product is None:
            await callback.answer("بسته پیدا نشد.", show_alert=True)
            return
        await callback.message.answer(
            f"{header('جزئیات بسته')}\n\n"
            f"📦 <b>{escape(product.title)}</b>\n"
            f"📊 حجم: <b>{product.volume_gb or '-'} گیگ</b>\n"
            f"💰 قیمت: <b>{money(product.price_toman)}</b>\n"
            f"🔗 موجودی: <b>{available}</b>\n"
            f"✅ مصرف‌شده: <b>{sold}</b>\n"
            f"وضعیت: {'🟢 فعال' if product.active else '⚫ غیرفعال'}",
            reply_markup=product_manage_keyboard(product.id, product.active),
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("admin:toggleproduct:"))
    async def toggle_product(callback: CallbackQuery) -> None:
        if await deny(callback):
            return
        product_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            async with session.begin():
                product = await session.get(Product, product_id)
                if product is None:
                    await callback.answer("بسته پیدا نشد.", show_alert=True)
                    return
                product.active = not product.active
                active = product.active
        await callback.message.edit_reply_markup(
            reply_markup=product_manage_keyboard(product_id, active)
        )
        await callback.answer("وضعیت بسته تغییر کرد.")

    @router.callback_query(F.data == "admin:addproduct")
    async def add_product(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        await state.set_state(AdminStates.waiting_product_title)
        await state.set_data({})
        await callback.message.answer(
            f"{header('افزودن بسته', 'مرحله ۱ از ۳')}\n\n"
            "عنوان بسته را وارد کنید؛ مثال: بسته ۷۵ گیگابایت",
            reply_markup=back_keyboard("admin:products", "↩️ بسته‌ها"),
        )
        await callback.answer()

    @router.callback_query(F.data == "adminback:producttitle")
    async def back_product_title(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        await state.set_state(AdminStates.waiting_product_title)
        await callback.message.answer(
            f"{header('افزودن بسته', 'مرحله ۱ از ۳')}\n\nعنوان بسته را وارد کنید:",
            reply_markup=back_keyboard("admin:products", "↩️ بسته‌ها"),
        )
        await callback.answer()

    @router.callback_query(F.data == "adminback:productvolume")
    async def back_product_volume(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        await state.set_state(AdminStates.waiting_product_volume)
        await callback.message.answer(
            f"{header('افزودن بسته', 'مرحله ۲ از ۳')}\n\n"
            "حجم بسته را فقط به عدد گیگابایت وارد کنید:",
            reply_markup=back_keyboard("adminback:producttitle", "↩️ تغییر عنوان"),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_product_title, F.text)
    async def product_title(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        await state.update_data(title=message.text[:100])
        await state.set_state(AdminStates.waiting_product_volume)
        await message.answer(
            f"{header('افزودن بسته', 'مرحله ۲ از ۳')}\n\n"
            "حجم بسته را فقط به عدد گیگابایت وارد کنید:",
            reply_markup=back_keyboard("adminback:producttitle", "↩️ تغییر عنوان"),
        )

    @router.message(AdminStates.waiting_product_volume, F.text)
    async def product_volume(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        try:
            volume = int(message.text.replace("٬", "").replace(",", "").strip())
            if volume <= 0:
                raise ValueError
        except ValueError:
            await message.answer("حجم باید یک عدد مثبت باشد.")
            return
        await state.update_data(volume=volume)
        await state.set_state(AdminStates.waiting_product_price)
        await message.answer(
            f"{header('افزودن بسته', 'مرحله ۳ از ۳')}\n\n"
            "قیمت بسته را به تومان و فقط عدد وارد کنید:",
            reply_markup=back_keyboard("adminback:productvolume", "↩️ تغییر حجم"),
        )

    @router.message(AdminStates.waiting_product_price, F.text)
    async def product_price(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        try:
            price = int(message.text.replace("٬", "").replace(",", "").strip())
            if price < 0:
                raise ValueError
        except ValueError:
            await message.answer("قیمت باید عدد معتبر باشد.")
            return
        data = await state.get_data()
        if "title" not in data or "volume" not in data:
            await state.clear()
            await message.answer("اطلاعات مرحله قبل ناقص بود؛ دوباره شروع کنید.")
            await show_products_admin(message)
            return
        async with session_factory() as session:
            async with session.begin():
                product = Product(
                    title=data["title"],
                    volume_gb=data["volume"],
                    price_toman=price,
                )
                session.add(product)
        await state.clear()
        await message.answer(
            f"✅ بسته «{escape(product.title)}» اضافه شد.",
            reply_markup=admin_menu(),
        )

    @router.callback_query(F.data.startswith("admin:editprice:"))
    async def edit_price(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        product_id = int(callback.data.split(":")[2])
        await state.set_state(AdminStates.waiting_edit_price)
        await state.update_data(product_id=product_id)
        await callback.message.answer(
            "قیمت جدید را به تومان و فقط عدد وارد کنید:",
            reply_markup=back_keyboard(
                f"admin:product:{product_id}", "↩️ جزئیات بسته"
            ),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_edit_price, F.text)
    async def save_price(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        try:
            price = int(message.text.replace("٬", "").replace(",", "").strip())
            if price < 0:
                raise ValueError
        except ValueError:
            await message.answer("قیمت نامعتبر است.")
            return
        data = await state.get_data()
        async with session_factory() as session:
            async with session.begin():
                product = await session.get(Product, int(data["product_id"]))
                if product is None:
                    await message.answer("بسته پیدا نشد.")
                    await state.clear()
                    return
                product.price_toman = price
        await state.clear()
        await message.answer("✅ قیمت به‌روزرسانی شد.", reply_markup=admin_menu())

    @router.callback_query(F.data.startswith("adminstock:"))
    async def choose_stock_product(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        if await deny(callback):
            return
        product_id = int(callback.data.split(":")[1])
        async with session_factory() as session:
            product = await session.get(Product, product_id)
        if product is None:
            await callback.answer("بسته پیدا نشد.", show_alert=True)
            return
        await state.set_state(AdminStates.waiting_stock_links)
        await state.update_data(product_id=product_id)
        await callback.message.answer(
            f"{header('افزودن موجودی')}\n\n"
            f"بسته: <b>{escape(product.title)}</b>\n\n"
            "لینک‌ها را ارسال کنید؛ هر لینک در یک خط. لینک تکراری ذخیره نمی‌شود.",
            reply_markup=back_keyboard("admin:stock", "↩️ موجودی‌ها"),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_stock_links, F.text)
    async def save_stock(message: Message, state: FSMContext, bot: Bot) -> None:
        if not is_admin(message.from_user.id):
            return
        data = await state.get_data()
        product_id = int(data["product_id"])
        links = list(
            dict.fromkeys(
                line.strip() for line in message.text.splitlines() if line.strip()
            )
        )
        added = 0
        async with session_factory() as session:
            async with session.begin():
                existing = (
                    set(
                        (
                            await session.scalars(
                                select(InventoryItem.link).where(
                                    InventoryItem.link.in_(links)
                                )
                            )
                        ).all()
                    )
                    if links
                    else set()
                )
                for link in links:
                    if link not in existing:
                        session.add(InventoryItem(product_id=product_id, link=link))
                        added += 1
        await state.clear()
        await message.answer(
            f"✅ <b>{added}</b> لینک جدید به انبار اضافه شد.",
            reply_markup=admin_menu(),
        )

        deliveries = await fulfill_pending_rewards(session_factory)
        for user_id, link in deliveries:
            try:
                await bot.send_message(
                    user_id,
                    f"{header('جایزه دعوت')}\n\n"
                    "🎉 سه دعوت دارای خرید شما تکمیل شد.\n"
                    f"لینک سرویس ۱۰ گیگ:\n<code>{escape(link)}</code>",
                )
            except Exception:
                await message.answer(
                    f"⚠️ ارسال جایزه به کاربر <code>{user_id}</code> ناموفق بود.\n"
                    f"لینک: <code>{escape(link)}</code>"
                )

    @router.callback_query(F.data.startswith("order:approve:"))
    async def order_approve(callback: CallbackQuery, bot: Bot) -> None:
        if await deny(callback):
            return
        order_id = int(callback.data.split(":")[2])
        result = await approve_order(session_factory, order_id, callback.from_user.id)
        if not result.ok:
            await callback.answer(result.reason, show_alert=True)
            return
        delivered = True
        try:
            await bot.send_message(
                result.user_id,
                f"{header('سفارش تحویل شد')}\n\n"
                f"✅ خرید شما تأیید شد.\n"
                f"📦 {escape(result.product_title or '')}\n\n"
                f"🔗 لینک سرویس:\n<code>{escape(result.link or '')}</code>\n\n"
                "این پیام را ذخیره کنید؛ لینک در بخش سفارش‌های من هم باقی می‌ماند.",
            )
        except Exception:
            delivered = False
            await callback.message.answer(
                "⚠️ سفارش تأیید شد اما ارسال پیام به کاربر ناموفق بود.\n"
                f"کاربر: <code>{result.user_id}</code>\n"
                f"لینک: <code>{escape(result.link or '')}</code>"
            )
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer(
            "سفارش تأیید و تحویل شد."
            if delivered
            else "تأیید شد؛ ارسال پیام ناموفق بود."
        )

        if result.referrer_id:
            async with session_factory() as session:
                async with session.begin():
                    await create_referral_purchase_rewards(session, result.referrer_id)
            deliveries = await fulfill_pending_rewards(session_factory)
            for user_id, link in deliveries:
                try:
                    await bot.send_message(
                        user_id,
                        f"{header('جایزه دعوت')}\n\n"
                        "🎉 سه دعوت دارای خرید شما تکمیل شد.\n"
                        f"لینک سرویس ۱۰ گیگ:\n<code>{escape(link)}</code>",
                    )
                except Exception:
                    await callback.message.answer(
                        f"⚠️ ارسال جایزه به کاربر <code>{user_id}</code> ناموفق بود.\n"
                        f"لینک: <code>{escape(link)}</code>"
                    )

    @router.callback_query(F.data.startswith("order:reject:"))
    async def order_reject(callback: CallbackQuery, bot: Bot) -> None:
        if await deny(callback):
            return
        order_id = int(callback.data.split(":")[2])
        result = await reject_order(session_factory, order_id, callback.from_user.id)
        if not result.ok:
            await callback.answer(result.reason, show_alert=True)
            return
        try:
            await bot.send_message(
                result.user_id,
                f"{header('پرداخت رد شد')}\n\n"
                f"❌ سفارش <code>#{order_id}</code> تأیید نشد.\n"
                "برای پیگیری از بخش پشتیبانی تیکت ثبت کنید.",
            )
        except Exception:
            pass
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer("سفارش رد شد.")

    @router.callback_query(F.data.startswith("topup:approve:"))
    async def topup_approve(callback: CallbackQuery, bot: Bot) -> None:
        if await deny(callback):
            return
        topup_id = int(callback.data.split(":")[2])
        result = await approve_wallet_topup(
            session_factory, topup_id, callback.from_user.id
        )
        if not result.ok:
            await callback.answer(result.reason, show_alert=True)
            return
        try:
            await bot.send_message(
                result.user_id,
                f"{header('کیف پول شارژ شد')}\n\n"
                f"✅ فیش شارژ <code>#{topup_id}</code> تأیید شد.\n"
                f"➕ مبلغ افزوده‌شده: <b>{money(result.amount_toman or 0)}</b>\n"
                f"💰 موجودی جدید: <b>{money(result.balance_after or 0)}</b>\n\n"
                "اکنون می‌توانید خرید فوری انجام دهید.",
            )
        except Exception:
            await callback.message.answer(
                "⚠️ کیف پول شارژ شد اما ارسال پیام به کاربر ناموفق بود."
            )
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer("کیف پول کاربر شارژ شد.")

    @router.callback_query(F.data.startswith("topup:reject:"))
    async def topup_reject(callback: CallbackQuery, bot: Bot) -> None:
        if await deny(callback):
            return
        topup_id = int(callback.data.split(":")[2])
        result = await reject_wallet_topup(
            session_factory, topup_id, callback.from_user.id
        )
        if not result.ok:
            await callback.answer(result.reason, show_alert=True)
            return
        try:
            await bot.send_message(
                result.user_id,
                f"{header('شارژ کیف پول رد شد')}\n\n"
                f"❌ فیش درخواست <code>#{topup_id}</code> تأیید نشد.\n"
                "در صورت نیاز از بخش پشتیبانی پیگیری کنید.",
            )
        except Exception:
            pass
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer("درخواست شارژ رد شد.")

    @router.callback_query(F.data.startswith("ticket:reply:"))
    async def ticket_reply(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        ticket_id = int(callback.data.split(":")[2])
        await state.set_state(AdminStates.waiting_ticket_reply)
        await state.update_data(ticket_id=ticket_id)
        await callback.message.answer(
            f"پاسخ تیکت <code>#{ticket_id}</code> را ارسال کنید:",
            reply_markup=back_keyboard("admin:tickets", "↩️ تیکت‌ها"),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_ticket_reply, F.text)
    async def save_ticket_reply(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not is_admin(message.from_user.id):
            return
        data = await state.get_data()
        ticket_id = int(data["ticket_id"])
        async with session_factory() as session:
            async with session.begin():
                ticket = await session.get(Ticket, ticket_id)
                if ticket is None:
                    await message.answer("تیکت پیدا نشد.")
                    await state.clear()
                    return
                if ticket.status != "OPEN":
                    await message.answer("این تیکت بسته شده است.")
                    await state.clear()
                    return
                session.add(
                    TicketMessage(
                        ticket_id=ticket_id,
                        sender_id=message.from_user.id,
                        is_admin=True,
                        text=message.text,
                    )
                )
                ticket.updated_at = utcnow()
        await state.clear()
        try:
            await bot.send_message(
                ticket.user_id,
                f"{header('پاسخ پشتیبانی')}\n\n"
                f"🎫 تیکت: <code>#{ticket.id}</code>\n"
                f"📌 {escape(ticket.subject)}\n\n"
                f"{escape(message.text)}",
                reply_markup=user_ticket_reply_keyboard(ticket.id),
            )
        except Exception:
            await message.answer("⚠️ پاسخ ذخیره شد اما ارسال به کاربر ناموفق بود.")
        await message.answer("✅ پاسخ ثبت شد.", reply_markup=admin_menu())

    @router.callback_query(F.data.startswith("ticket:close:"))
    async def close_ticket(callback: CallbackQuery, bot: Bot) -> None:
        if await deny(callback):
            return
        ticket_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            async with session.begin():
                ticket = await session.get(Ticket, ticket_id)
                if ticket is None:
                    await callback.answer("تیکت پیدا نشد.", show_alert=True)
                    return
                ticket.status = "CLOSED"
                ticket.updated_at = utcnow()
        try:
            await bot.send_message(
                ticket.user_id,
                f"✅ تیکت <code>#{ticket_id}</code> توسط پشتیبانی بسته شد.",
            )
        except Exception:
            pass
        await callback.message.edit_reply_markup(reply_markup=None)
        await callback.answer("تیکت بسته شد.")

    @router.message(AdminStates.waiting_user_query, F.text)
    async def user_stats(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        async with session_factory() as session:
            user = await find_user(session, message.text)
        if user is None:
            await message.answer("کاربر پیدا نشد؛ آیدی عددی یا یوزرنیم را دوباره بفرستید.")
            return
        await state.clear()
        await show_user_report(message, user)

    @router.callback_query(F.data.startswith("admin:user:"))
    async def user_report_callback(callback: CallbackQuery, state: FSMContext) -> None:
        if await deny(callback):
            return
        user_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            user = await session.get(User, user_id)
        if user is None:
            await callback.answer("کاربر پیدا نشد.", show_alert=True)
            return
        await state.clear()
        await show_user_report(callback.message, user)
        await callback.answer()

    @router.message(AdminStates.waiting_message_user_query, F.text)
    async def message_user_query(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        async with session_factory() as session:
            user = await find_user(session, message.text)
        if user is None:
            await message.answer("کاربر پیدا نشد؛ آیدی عددی یا یوزرنیم را دوباره بفرستید.")
            return
        await state.set_state(AdminStates.waiting_personal_message)
        await state.update_data(target_user_id=user.id)
        await message.answer(
            f"{header('پیام خصوصی', 'مرحله ۲ از ۲')}\n\n"
            f"گیرنده: <b>{escape(user.full_name)}</b>\n"
            f"آیدی: <code>{user.id}</code>\n\n"
            "متن، عکس، فایل یا پیام موردنظر را ارسال کنید:",
            reply_markup=back_keyboard(
                f"admin:user:{user.id}", "↩️ پروفایل کاربر"
            ),
        )

    @router.callback_query(F.data.startswith("admin:msg:"))
    async def personal_message_start(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        if await deny(callback):
            return
        user_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            user = await session.get(User, user_id)
        if user is None:
            await callback.answer("کاربر پیدا نشد.", show_alert=True)
            return
        await state.set_state(AdminStates.waiting_personal_message)
        await state.update_data(target_user_id=user_id)
        await callback.message.answer(
            f"{header('پیام خصوصی')}\n\n"
            f"گیرنده: <b>{escape(user.full_name)}</b>\n"
            f"آیدی: <code>{user.id}</code>\n\n"
            "متن، عکس، فایل یا پیام موردنظر را ارسال کنید:",
            reply_markup=back_keyboard(
                f"admin:user:{user.id}", "↩️ پروفایل کاربر"
            ),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_personal_message)
    async def send_personal_message(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not is_admin(message.from_user.id):
            return
        data = await state.get_data()
        target_user_id = int(data["target_user_id"])
        try:
            await bot.send_message(
                target_user_id,
                f"{header('پیام اختصاصی مدیریت')}\n\n"
                "پیام زیر مستقیماً از طرف مدیریت برای شما ارسال شده است:",
            )
            await bot.copy_message(
                chat_id=target_user_id,
                from_chat_id=message.chat.id,
                message_id=message.message_id,
            )
        except Exception:
            await message.answer(
                "❌ ارسال پیام ناموفق بود؛ ممکن است کاربر ربات را مسدود کرده باشد.",
                reply_markup=admin_user_keyboard(target_user_id),
            )
            await state.clear()
            return
        await state.clear()
        await message.answer(
            f"✅ پیام برای کاربر <code>{target_user_id}</code> ارسال شد.",
            reply_markup=admin_user_keyboard(target_user_id),
        )

    @router.callback_query(F.data.startswith("admin:usercodes:"))
    async def user_codes_callback(callback: CallbackQuery) -> None:
        if await deny(callback):
            return
        user_id = int(callback.data.split(":")[2])
        await show_user_codes(callback.message, user_id)
        await callback.answer()

    @router.callback_query(F.data.startswith("discountpercent:"))
    async def discount_percent(
        callback: CallbackQuery, state: FSMContext
    ) -> None:
        if await deny(callback):
            return
        percent = int(callback.data.split(":")[1])
        await state.set_state(AdminStates.waiting_discount_target)
        await state.update_data(percent=percent)
        await callback.message.answer(
            f"{header(f'کد تخفیف {percent}٪')}\n\n"
            "آیدی عددی یا یوزرنیم کاربر را بفرستید.\n"
            "برای انتخاب یک کاربر تصادفی، <code>random</code> ارسال کنید.",
            reply_markup=back_keyboard("admin:discount", "↩️ انتخاب درصد"),
        )
        await callback.answer()

    @router.message(AdminStates.waiting_discount_target, F.text)
    async def discount_target(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        if not is_admin(message.from_user.id):
            return
        data = await state.get_data()
        percent = int(data["percent"])
        async with session_factory() as session:
            async with session.begin():
                if message.text.strip().lower() == "random":
                    user_ids = (await session.scalars(select(User.id))).all()
                    if not user_ids:
                        await message.answer("کاربری برای انتخاب وجود ندارد.")
                        return
                    target = await session.get(User, random.choice(user_ids))
                else:
                    target = await find_user(session, message.text)
                if target is None:
                    await message.answer("کاربر پیدا نشد؛ دوباره امتحان کنید.")
                    return
                code = await create_admin_discount(session, percent, target.id)
        await state.clear()
        try:
            await bot.send_message(
                target.id,
                f"{header('هدیه مدیریت')}\n\n"
                f"🎁 کد تخفیف <b>{percent}٪</b> برای شما صادر شد.\n"
                f"کد: <code>{code.code}</code>\n"
                "اعتبار: ۳۰ روز",
            )
        except Exception:
            pass
        await message.answer(
            f"✅ کد <code>{code.code}</code> برای کاربر <code>{target.id}</code> ساخته شد.",
            reply_markup=admin_menu(),
        )

    @router.message(AdminStates.waiting_discount_lookup, F.text)
    async def discount_lookup(message: Message, state: FSMContext) -> None:
        if not is_admin(message.from_user.id):
            return
        async with session_factory() as session:
            user = await find_user(session, message.text)
        if user is None:
            await message.answer("کاربر پیدا نشد؛ دوباره امتحان کنید.")
            return
        await state.clear()
        await show_user_codes(message, user.id)

    return router
