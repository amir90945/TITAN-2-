from __future__ import annotations

from html import escape

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message, User as TelegramUser
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker
from sqlalchemy.orm import joinedload

from bot.config import Config
from bot.keyboards import (
    ACCOUNT_TEXT,
    ADMIN_TEXT,
    BUY_TEXT,
    HELP_TEXT,
    HOME_TEXT,
    REWARDS_TEXT,
    SUPPORT_TEXT,
    WALLET_TEXT,
    account_keyboard,
    admin_menu,
    back_keyboard,
    discount_choice_keyboard,
    home_keyboard,
    main_menu,
    payment_keyboard,
    payment_method_keyboard,
    products_keyboard,
    referral_keyboard,
    support_keyboard,
    ticket_admin_keyboard,
    user_tickets_keyboard,
    wallet_insufficient_keyboard,
    wallet_keyboard,
    wallet_topup_payment_keyboard,
    wallet_topup_review_keyboard,
)
from bot.models import (
    DiscountCode,
    InventoryItem,
    Order,
    Product,
    Ticket,
    TicketMessage,
    User,
    WalletTopUp,
    WalletTransaction,
    utcnow,
)
from bot.services import (
    cancel_open_card_orders,
    cancel_wallet_topup,
    create_invite_discount_rewards,
    create_order,
    create_referral_purchase_rewards,
    create_wallet_topup,
    ensure_user,
    fulfill_pending_rewards,
    get_payment_settings,
    get_wallet_balance,
    purchase_with_wallet,
    release_order_discount,
    validate_discount,
)
from bot.states import PurchaseStates, TicketStates, WalletStates
from bot.ui import header, money, progress_bar, status_badge


def build_user_router(config: Config, session_factory: async_sessionmaker) -> Router:
    router = Router(name="user")

    async def upsert_user(
        tg_user: TelegramUser, referrer_id: int | None = None
    ) -> tuple[User, bool, list[DiscountCode]]:
        async with session_factory() as session:
            async with session.begin():
                user, created = await ensure_user(
                    session,
                    tg_user.id,
                    tg_user.username,
                    tg_user.full_name,
                    referrer_id,
                )
                rewards: list[DiscountCode] = []
                if created and user.referrer_id:
                    rewards = await create_invite_discount_rewards(session, user.referrer_id)
                return user, created, rewards

    def home_text(full_name: str) -> str:
        return (
            f"{header(config.store_name, 'مرکز خرید و مدیریت سرویس')}\n\n"
            f"سلام <b>{escape(full_name)}</b> 👋\n"
            "سرویس مناسب را انتخاب کنید؛ با کیف پول تحویل فوری بگیرید یا فیش کارت‌به‌کارت بفرستید.\n\n"
            "⚡ تحویل خودکار  •  💰 کیف پول  •  🎫 پشتیبانی تیکتی"
        )

    async def send_home(message: Message, tg_user: TelegramUser) -> None:
        await message.answer(
            home_text(tg_user.full_name),
            reply_markup=home_keyboard(tg_user.id in config.admin_ids),
        )

    async def cleanup_state(state: FSMContext, user_id: int) -> None:
        data = await state.get_data()
        order_id = data.get("order_id")
        topup_id = data.get("topup_id")
        async with session_factory() as session:
            async with session.begin():
                if order_id:
                    order = await session.get(Order, int(order_id))
                    if (
                        order
                        and order.user_id == user_id
                        and order.status == "AWAITING_RECEIPT"
                    ):
                        order.status = "CANCELLED"
                        await release_order_discount(session, order)
                if topup_id:
                    await cancel_wallet_topup(session, int(topup_id), user_id)
        await state.clear()

    async def notify_referral_rewards(bot: Bot, referrer_id: int | None) -> None:
        if not referrer_id:
            return
        async with session_factory() as session:
            async with session.begin():
                await create_referral_purchase_rewards(session, referrer_id)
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
                pass

    async def show_products(message: Message, viewer_id: int) -> None:
        async with session_factory() as session:
            products = (
                await session.scalars(
                    select(Product)
                    .where(Product.active.is_(True), Product.price_toman > 0)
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

        if not products:
            await message.answer(
                f"{header('فروشگاه سرویس')}\n\n"
                "در حال حاضر بسته فعالی برای فروش وجود ندارد.",
                reply_markup=home_keyboard(viewer_id in config.admin_ids),
            )
            return

        available_total = sum(1 for product in products if counts.get(product.id, 0) > 0)
        await message.answer(
            f"{header('انتخاب بسته', 'مرحله ۱ از ۴')}\n\n"
            f"از میان <b>{len(products)}</b> بسته، <b>{available_total}</b> بسته آماده تحویل است.\n"
            "روی حجم موردنظر بزنید:",
            reply_markup=products_keyboard(list(products), counts),
        )

    async def show_product_confirmation(message: Message, product_id: int) -> bool:
        async with session_factory() as session:
            product = await session.get(Product, product_id)
            stock = int(
                await session.scalar(
                    select(func.count(InventoryItem.id)).where(
                        InventoryItem.product_id == product_id,
                        InventoryItem.is_used.is_(False),
                    )
                )
                or 0
            )
        if product is None or not product.active or product.price_toman <= 0:
            await message.answer("این بسته در دسترس نیست.")
            return False
        if stock <= 0:
            await message.answer("موجودی این بسته تمام شده است.")
            return False
        await message.answer(
            f"{header('تأیید بسته', 'مرحله ۲ از ۴')}\n\n"
            f"📦 بسته: <b>{escape(product.title)}</b>\n"
            f"💰 قیمت: <b>{money(product.price_toman)}</b>\n"
            f"⚡ موجودی آماده تحویل: <b>{stock}</b>\n\n"
            "کد تخفیف دارید؟",
            reply_markup=discount_choice_keyboard(product.id),
        )
        return True

    async def show_checkout(
        message: Message,
        state: FSMContext,
        product_id: int,
        user_id: int,
        discount_code_text: str | None,
    ) -> bool:
        async with session_factory() as session:
            product = await session.get(Product, product_id)
            stock = int(
                await session.scalar(
                    select(func.count(InventoryItem.id)).where(
                        InventoryItem.product_id == product_id,
                        InventoryItem.is_used.is_(False),
                    )
                )
                or 0
            )
            balance = await get_wallet_balance(session, user_id)
            discount = None
            if discount_code_text:
                discount = await validate_discount(session, discount_code_text, user_id)

        if product is None or not product.active or product.price_toman <= 0 or stock <= 0:
            await state.clear()
            await message.answer(
                "این بسته دیگر موجود نیست.",
                reply_markup=back_keyboard("nav:products", "↩️ بسته‌ها"),
            )
            return False
        if discount_code_text and discount is None:
            await message.answer(
                "❌ کد تخفیف نامعتبر، منقضی یا قبلاً استفاده شده است.",
                reply_markup=back_keyboard(f"flow:product:{product_id}", "↩️ بازگشت"),
            )
            return False

        discount_amount = (
            product.price_toman * discount.percent // 100 if discount else 0
        )
        final_price = max(0, product.price_toman - discount_amount)
        normalized_code = discount.code if discount else None
        await state.set_state(PurchaseStates.choosing_payment)
        await state.update_data(
            product_id=product_id,
            discount_code=normalized_code,
        )
        discount_line = (
            f"\n🎟 تخفیف {discount.percent}٪: <b>-{money(discount_amount)}</b>"
            if discount
            else ""
        )
        wallet_state = "✅ کافی" if balance >= final_price else "⚠️ ناکافی"
        await message.answer(
            f"{header('روش پرداخت', 'مرحله ۳ از ۴')}\n\n"
            f"📦 {escape(product.title)}\n"
            f"💵 قیمت پایه: {money(product.price_toman)}{discount_line}\n"
            f"💳 مبلغ نهایی: <b>{money(final_price)}</b>\n\n"
            f"💰 موجودی کیف پول: <b>{money(balance)}</b>  •  {wallet_state}\n\n"
            "روش پرداخت را انتخاب کنید:",
            reply_markup=payment_method_keyboard(product_id),
        )
        return True

    async def create_card_payment(
        message: Message,
        state: FSMContext,
        product_id: int,
        user_id: int,
        discount_code_text: str | None,
    ) -> None:
        async with session_factory() as session:
            async with session.begin():
                product = await session.get(Product, product_id)
                stock = int(
                    await session.scalar(
                        select(func.count(InventoryItem.id)).where(
                            InventoryItem.product_id == product_id,
                            InventoryItem.is_used.is_(False),
                        )
                    )
                    or 0
                )
                if (
                    product is None
                    or not product.active
                    or product.price_toman <= 0
                    or stock <= 0
                ):
                    await message.answer("این بسته دیگر موجود نیست.")
                    await state.clear()
                    return

                await cancel_open_card_orders(session, user_id)
                discount = None
                if discount_code_text:
                    discount = await validate_discount(
                        session, discount_code_text, user_id
                    )
                    if discount is None:
                        await message.answer("کد تخفیف دیگر قابل استفاده نیست.")
                        await state.clear()
                        return
                card_number, card_holder = await get_payment_settings(session)
                if card_number == "تنظیم نشده" or card_holder == "تنظیم نشده":
                    await message.answer("اطلاعات پرداخت هنوز توسط مدیریت تنظیم نشده است.")
                    await state.clear()
                    return
                order = await create_order(session, user_id, product, discount)

        await state.set_state(PurchaseStates.waiting_receipt)
        await state.update_data(
            order_id=order.id,
            product_id=product_id,
            discount_code=discount.code if discount else None,
        )
        discount_line = (
            f"\n🎟 تخفیف {discount.percent}٪: <b>-{money(order.discount_amount)}</b>"
            if discount
            else ""
        )
        await message.answer(
            f"{header('پرداخت کارت‌به‌کارت', 'مرحله ۴ از ۴')}\n\n"
            f"🧾 شماره سفارش: <code>#{order.id}</code>\n"
            f"📦 {escape(product.title)}\n"
            f"💵 قیمت پایه: {money(order.base_price)}{discount_line}\n"
            f"💳 مبلغ نهایی: <b>{money(order.final_price)}</b>\n\n"
            f"شماره کارت:\n<code>{escape(card_number)}</code>\n"
            f"به نام: <b>{escape(card_holder)}</b>\n\n"
            "پس از واریز، <b>تصویر فیش را همین‌جا ارسال کنید</b>.",
            reply_markup=payment_keyboard(order.id, product_id),
        )

    async def show_orders(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            orders = (
                await session.scalars(
                    select(Order)
                    .options(joinedload(Order.product))
                    .where(Order.user_id == user_id)
                    .order_by(Order.id.desc())
                    .limit(10)
                )
            ).all()
            delivered_items = (
                await session.scalars(
                    select(InventoryItem).where(
                        InventoryItem.order_id.in_([order.id for order in orders]),
                        InventoryItem.used_reason == "PURCHASE",
                    )
                )
            ).all() if orders else []

        if not orders:
            await message.answer(
                f"{header('سفارش‌های من')}\n\nهنوز سفارشی ثبت نکرده‌اید.",
                reply_markup=account_keyboard(),
            )
            return

        links_by_order = {item.order_id: item.link for item in delivered_items}
        blocks = [header("سفارش‌های من", "۱۰ سفارش آخر")]
        for order in orders:
            block = (
                f"\n<b>#{order.id}</b>  •  {escape(order.product.title)}\n"
                f"{status_badge(order.status)}  •  {money(order.final_price)}"
            )
            link = links_by_order.get(order.id)
            if link:
                block += f"\n🔗 <code>{escape(link)}</code>"
            blocks.append(block)
        await message.answer("\n".join(blocks), reply_markup=account_keyboard())

    async def show_codes(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            codes = (
                await session.scalars(
                    select(DiscountCode)
                    .where(DiscountCode.owner_user_id == user_id)
                    .order_by(DiscountCode.id.desc())
                )
            ).all()

        if not codes:
            await message.answer(
                f"{header('کدهای تخفیف من')}\n\n"
                "هنوز کد تخفیفی ندارید. با دعوت دوستان می‌توانید کد ۱۰٪ دریافت کنید.",
                reply_markup=account_keyboard(),
            )
            return

        lines = [header("کدهای تخفیف من", f"تعداد: {len(codes)}")]
        for code in codes[:20]:
            if code.status == "AVAILABLE" and code.expires_at >= utcnow():
                state_text = "🟢 فعال"
            elif code.status == "USED":
                state_text = "⚫ استفاده‌شده"
            elif code.status == "RESERVED":
                state_text = "🟡 رزرو سفارش"
            else:
                state_text = "🔴 منقضی"
            lines.append(
                f"\n🎟 <code>{escape(code.code)}</code>\n"
                f"{code.percent}٪ تخفیف  •  {state_text}\n"
                f"اعتبار تا: <b>{code.expires_at:%Y-%m-%d}</b>"
            )
        await message.answer("\n".join(lines), reply_markup=account_keyboard())

    async def show_referral(message: Message, user_id: int, bot: Bot) -> None:
        me = await bot.get_me()
        link = f"https://t.me/{me.username}?start=ref_{user_id}"
        async with session_factory() as session:
            invited = int(
                await session.scalar(
                    select(func.count(User.id)).where(User.referrer_id == user_id)
                )
                or 0
            )
            qualified = int(
                await session.scalar(
                    select(func.count(func.distinct(User.id)))
                    .join(Order, Order.user_id == User.id)
                    .where(User.referrer_id == user_id, Order.status == "APPROVED")
                )
                or 0
            )

        invite_step = invited % 5
        purchase_step = qualified % 3
        await message.answer(
            f"{header('باشگاه جوایز', 'دعوت کن، جایزه بگیر')}\n\n"
            f"🔗 لینک اختصاصی شما:\n<code>{link}</code>\n\n"
            f"👥 دعوت‌های ثبت‌شده: <b>{invited}</b>\n"
            f"{progress_bar(invite_step, 5)}  {invite_step}/5\n"
            "جایزه هر ۵ دعوت: <b>کد تخفیف ۱۰٪</b>\n\n"
            f"🛍 دعوت‌های دارای خرید: <b>{qualified}</b>\n"
            f"{progress_bar(purchase_step, 3)}  {purchase_step}/3\n"
            "جایزه هر ۳ خرید موفق: <b>سرویس ۱۰ گیگ</b>",
            reply_markup=referral_keyboard(link),
        )

    async def show_account(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            purchases, spent, volume = (
                await session.execute(
                    select(
                        func.count(Order.id),
                        func.coalesce(func.sum(Order.final_price), 0),
                        func.coalesce(func.sum(Product.volume_gb), 0),
                    )
                    .join(Product, Product.id == Order.product_id)
                    .where(Order.user_id == user_id, Order.status == "APPROVED")
                )
            ).one()
            active_codes = int(
                await session.scalar(
                    select(func.count(DiscountCode.id)).where(
                        DiscountCode.owner_user_id == user_id,
                        DiscountCode.status == "AVAILABLE",
                        DiscountCode.expires_at >= utcnow(),
                    )
                )
                or 0
            )
            open_tickets = int(
                await session.scalar(
                    select(func.count(Ticket.id)).where(
                        Ticket.user_id == user_id,
                        Ticket.status == "OPEN",
                    )
                )
                or 0
            )
            balance = await get_wallet_balance(session, user_id)

        await message.answer(
            f"{header('حساب کاربری')}\n\n"
            f"🆔 شناسه: <code>{user_id}</code>\n"
            f"💰 موجودی کیف پول: <b>{money(balance)}</b>\n"
            f"✅ خرید موفق: <b>{int(purchases or 0)}</b>\n"
            f"📊 حجم خریداری‌شده: <b>{int(volume or 0)} گیگ</b>\n"
            f"💳 مبلغ کل خرید: <b>{money(int(spent or 0))}</b>\n"
            f"🎟 کد فعال: <b>{active_codes}</b>\n"
            f"🎫 تیکت باز: <b>{open_tickets}</b>",
            reply_markup=account_keyboard(),
        )

    async def show_wallet(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            balance = await get_wallet_balance(session, user_id)
            pending = int(
                await session.scalar(
                    select(func.count(WalletTopUp.id)).where(
                        WalletTopUp.user_id == user_id,
                        WalletTopUp.status == "PENDING_REVIEW",
                    )
                )
                or 0
            )
        await message.answer(
            f"{header('کیف پول', 'پرداخت سریع و تحویل خودکار')}\n\n"
            f"💰 موجودی قابل استفاده:\n<b>{money(balance)}</b>\n\n"
            f"🧾 شارژ در انتظار بررسی: <b>{pending}</b>\n\n"
            "با موجودی کیف پول، خرید بدون ارسال فیش و به‌صورت فوری انجام می‌شود.",
            reply_markup=wallet_keyboard(),
        )

    async def show_wallet_history(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            transactions = (
                await session.scalars(
                    select(WalletTransaction)
                    .where(WalletTransaction.user_id == user_id)
                    .order_by(WalletTransaction.id.desc())
                    .limit(15)
                )
            ).all()
            balance = await get_wallet_balance(session, user_id)
        if not transactions:
            await message.answer(
                f"{header('گردش حساب')}\n\nهنوز تراکنشی ثبت نشده است.",
                reply_markup=back_keyboard("nav:wallet", "↩️ کیف پول"),
            )
            return
        lines = [header("گردش حساب", f"موجودی: {money(balance)}")]
        for tx in transactions:
            title = "➕ شارژ کیف پول" if tx.kind == "TOPUP" else "🛍 خرید سرویس"
            sign = "+" if tx.amount_toman > 0 else ""
            lines.append(
                f"\n{title}\n"
                f"<b>{sign}{money(tx.amount_toman)}</b>  •  مانده {money(tx.balance_after)}\n"
                f"{tx.created_at:%Y-%m-%d %H:%M}"
            )
        await message.answer(
            "\n".join(lines),
            reply_markup=back_keyboard("nav:wallet", "↩️ کیف پول"),
        )

    async def show_support(message: Message) -> None:
        await message.answer(
            f"{header('مرکز پشتیبانی')}\n\n"
            "درخواست خود را در قالب تیکت ثبت کنید. پاسخ ادمین داخل همین ربات برای شما ارسال می‌شود.",
            reply_markup=support_keyboard(),
        )

    async def show_ticket_list(message: Message, user_id: int) -> None:
        async with session_factory() as session:
            tickets = (
                await session.scalars(
                    select(Ticket)
                    .where(Ticket.user_id == user_id)
                    .order_by(Ticket.updated_at.desc(), Ticket.id.desc())
                    .limit(10)
                )
            ).all()
        if not tickets:
            await message.answer(
                f"{header('تیکت‌های من')}\n\nهنوز تیکتی ثبت نکرده‌اید.",
                reply_markup=support_keyboard(),
            )
            return
        lines = [header("تیکت‌های من", "۱۰ تیکت آخر")]
        for ticket in tickets:
            lines.append(
                f"\n<b>#{ticket.id}</b>  •  {status_badge(ticket.status)}\n"
                f"{escape(ticket.subject)}\n"
                f"آخرین تغییر: {ticket.updated_at:%Y-%m-%d %H:%M}"
            )
        open_ticket_ids = [ticket.id for ticket in tickets if ticket.status == "OPEN"]
        reply_markup = (
            user_tickets_keyboard(open_ticket_ids)
            if open_ticket_ids
            else support_keyboard()
        )
        await message.answer("\n".join(lines), reply_markup=reply_markup)

    @router.message(CommandStart())
    async def start(message: Message, bot: Bot) -> None:
        referrer_id = None
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) == 2 and parts[1].startswith("ref_"):
            try:
                referrer_id = int(parts[1][4:])
            except ValueError:
                referrer_id = None

        user, _, rewards = await upsert_user(message.from_user, referrer_id)
        if rewards and user.referrer_id:
            for code in rewards:
                try:
                    await bot.send_message(
                        user.referrer_id,
                        f"{header('جایزه دعوت')}\n\n"
                        "🎉 پنج دعوت شما تکمیل شد.\n"
                        f"کد تخفیف ۱۰٪: <code>{code.code}</code>\n"
                        "اعتبار: ۳۰ روز",
                    )
                except Exception:
                    pass

        await message.answer(
            "✅ منوی اصلی فعال شد.",
            reply_markup=main_menu(message.from_user.id in config.admin_ids),
        )
        await send_home(message, message.from_user)

    @router.message(Command("cancel"))
    async def cancel(message: Message, state: FSMContext) -> None:
        current_state = await state.get_state()
        if (
            message.from_user.id in config.admin_ids
            and current_state
            and current_state.startswith("AdminStates:")
        ):
            await state.clear()
            await message.answer("✅ عملیات مدیریت لغو شد.", reply_markup=admin_menu())
            return
        await cleanup_state(state, message.from_user.id)
        await message.answer(
            "✅ عملیات جاری لغو شد.",
            reply_markup=main_menu(message.from_user.id in config.admin_ids),
        )
        await send_home(message, message.from_user)

    @router.callback_query(F.data == "flow:home")
    async def flow_home(callback: CallbackQuery, state: FSMContext) -> None:
        await cleanup_state(state, callback.from_user.id)
        await send_home(callback.message, callback.from_user)
        await callback.answer()

    @router.callback_query(F.data == "flow:wallet")
    async def flow_wallet(callback: CallbackQuery, state: FSMContext) -> None:
        await cleanup_state(state, callback.from_user.id)
        await show_wallet(callback.message, callback.from_user.id)
        await callback.answer()

    @router.callback_query(F.data.startswith("flow:product:"))
    async def flow_product(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.split(":")[2])
        await cleanup_state(state, callback.from_user.id)
        await show_product_confirmation(callback.message, product_id)
        await callback.answer()

    @router.callback_query(F.data == "flow:support")
    async def flow_support(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await show_support(callback.message)
        await callback.answer()

    @router.callback_query(F.data == "flow:ticket-subject")
    async def flow_ticket_subject(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(TicketStates.waiting_subject)
        await callback.message.answer(
            f"{header('تیکت جدید', 'مرحله ۱ از ۲')}\n\nموضوع درخواست را کوتاه بنویسید:",
            reply_markup=back_keyboard("flow:support", "↩️ پشتیبانی"),
        )
        await callback.answer()

    @router.callback_query(F.data == "flow:tickets")
    async def flow_tickets(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await show_ticket_list(callback.message, callback.from_user.id)
        await callback.answer()

    @router.message(F.text.in_({HOME_TEXT, "/start"}))
    async def home_by_text(message: Message) -> None:
        await upsert_user(message.from_user)
        await send_home(message, message.from_user)

    @router.callback_query(F.data == "nav:home")
    async def home_by_callback(callback: CallbackQuery, state: FSMContext) -> None:
        await cleanup_state(state, callback.from_user.id)
        await upsert_user(callback.from_user)
        await send_home(callback.message, callback.from_user)
        await callback.answer()

    @router.message(Command("buy"))
    @router.message(F.text.in_({BUY_TEXT, "🛒 خرید"}))
    async def products_by_message(message: Message, state: FSMContext) -> None:
        await state.clear()
        await upsert_user(message.from_user)
        await show_products(message, message.from_user.id)

    @router.callback_query(F.data == "nav:products")
    async def products_by_callback(callback: CallbackQuery, state: FSMContext) -> None:
        await cleanup_state(state, callback.from_user.id)
        await upsert_user(callback.from_user)
        await show_products(callback.message, callback.from_user.id)
        await callback.answer()

    @router.callback_query(F.data == "noop:soldout")
    async def sold_out(callback: CallbackQuery) -> None:
        await callback.answer("این بسته فعلاً ناموجود است.", show_alert=True)

    @router.callback_query(F.data.startswith("buy:"))
    async def choose_product(callback: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await show_product_confirmation(
            callback.message, int(callback.data.split(":")[1])
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("nodiscount:"))
    async def no_discount(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.split(":")[1])
        await show_checkout(
            callback.message, state, product_id, callback.from_user.id, None
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("discount:"))
    async def ask_discount(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.split(":")[1])
        await state.set_state(PurchaseStates.waiting_discount_code)
        await state.update_data(product_id=product_id)
        await callback.message.answer(
            f"{header('کد تخفیف')}\n\nکد خود را ارسال کنید؛ مثال: <code>VPN10-XXXXXXXX</code>",
            reply_markup=back_keyboard(
                f"flow:product:{product_id}", "↩️ بازگشت به انتخاب تخفیف", home=True
            ),
        )
        await callback.answer()

    @router.message(PurchaseStates.waiting_discount_code, F.text)
    async def receive_discount(message: Message, state: FSMContext) -> None:
        data = await state.get_data()
        await show_checkout(
            message,
            state,
            int(data["product_id"]),
            message.from_user.id,
            message.text,
        )

    @router.callback_query(F.data.startswith("pay:card:"))
    async def pay_card(callback: CallbackQuery, state: FSMContext) -> None:
        product_id = int(callback.data.split(":")[2])
        data = await state.get_data()
        if int(data.get("product_id", 0)) != product_id:
            await callback.answer("مرحله خرید منقضی شده؛ دوباره انتخاب کنید.", show_alert=True)
            await state.clear()
            return
        await create_card_payment(
            callback.message,
            state,
            product_id,
            callback.from_user.id,
            data.get("discount_code"),
        )
        await callback.answer()

    @router.callback_query(F.data == "checkout:card")
    async def checkout_card(callback: CallbackQuery, state: FSMContext) -> None:
        data = await state.get_data()
        product_id = int(data.get("product_id", 0))
        if not product_id:
            await callback.answer("مرحله خرید منقضی شده است.", show_alert=True)
            return
        await create_card_payment(
            callback.message,
            state,
            product_id,
            callback.from_user.id,
            data.get("discount_code"),
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("pay:wallet:"))
    async def pay_wallet(callback: CallbackQuery, state: FSMContext, bot: Bot) -> None:
        product_id = int(callback.data.split(":")[2])
        data = await state.get_data()
        if int(data.get("product_id", 0)) != product_id:
            await callback.answer("مرحله خرید منقضی شده؛ دوباره انتخاب کنید.", show_alert=True)
            await state.clear()
            return
        result = await purchase_with_wallet(
            session_factory,
            callback.from_user.id,
            product_id,
            data.get("discount_code"),
        )
        if not result.ok:
            if result.reason == "موجودی کیف پول کافی نیست":
                await callback.message.answer(
                    f"{header('موجودی ناکافی')}\n\n"
                    f"💳 مبلغ خرید: <b>{money(result.final_price or 0)}</b>\n"
                    f"💰 موجودی شما: <b>{money(result.balance_after or 0)}</b>\n\n"
                    "کیف پول را شارژ کنید یا با کارت پرداخت کنید.",
                    reply_markup=wallet_insufficient_keyboard(),
                )
                await callback.answer("موجودی کیف پول کافی نیست.", show_alert=True)
                return
            await callback.answer(result.reason, show_alert=True)
            return

        await state.clear()
        await callback.message.answer(
            f"{header('خرید فوری انجام شد')}\n\n"
            f"✅ سفارش <code>#{result.order_id}</code> با کیف پول پرداخت شد.\n"
            f"📦 {escape(result.product_title or '')}\n"
            f"💳 مبلغ کسرشده: <b>{money(result.final_price or 0)}</b>\n"
            f"💰 مانده کیف پول: <b>{money(result.balance_after or 0)}</b>\n\n"
            f"🔗 لینک سرویس:\n<code>{escape(result.link or '')}</code>\n\n"
            "لینک در بخش سفارش‌های من نیز ذخیره شده است.",
            reply_markup=account_keyboard(),
        )
        await callback.answer("خرید با موفقیت انجام شد.")
        await notify_referral_rewards(bot, result.referrer_id)

    @router.callback_query(F.data.startswith("order:back:"))
    async def order_back(callback: CallbackQuery, state: FSMContext) -> None:
        _, _, raw_order_id, raw_product_id = callback.data.split(":")
        order_id = int(raw_order_id)
        product_id = int(raw_product_id)
        discount_text = None
        async with session_factory() as session:
            async with session.begin():
                order = await session.get(Order, order_id)
                if (
                    order is None
                    or order.user_id != callback.from_user.id
                    or order.status != "AWAITING_RECEIPT"
                ):
                    await callback.answer("این سفارش قابل بازگشت نیست.", show_alert=True)
                    return
                if order.discount_code_id:
                    code = await session.get(DiscountCode, order.discount_code_id)
                    discount_text = code.code if code else None
                order.status = "CANCELLED"
                await release_order_discount(session, order)
        await state.clear()
        await show_checkout(
            callback.message,
            state,
            product_id,
            callback.from_user.id,
            discount_text,
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("order:cancel:"))
    async def cancel_order_button(callback: CallbackQuery, state: FSMContext) -> None:
        order_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            async with session.begin():
                order = await session.get(Order, order_id)
                if order is None or order.user_id != callback.from_user.id:
                    await callback.answer("سفارش پیدا نشد.", show_alert=True)
                    return
                if order.status != "AWAITING_RECEIPT":
                    await callback.answer("این سفارش دیگر قابل لغو نیست.", show_alert=True)
                    return
                order.status = "CANCELLED"
                await release_order_discount(session, order)
        await state.clear()
        await callback.message.answer(
            "✅ سفارش لغو شد و کد تخفیف رزروشده آزاد شد.",
            reply_markup=back_keyboard("nav:products", "↩️ بازگشت به خرید", home=True),
        )
        await callback.answer()

    @router.message(PurchaseStates.waiting_receipt, F.photo)
    async def receive_receipt(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        order_id = int(data["order_id"])
        async with session_factory() as session:
            async with session.begin():
                order = await session.scalar(
                    select(Order)
                    .options(joinedload(Order.product), joinedload(Order.user))
                    .where(Order.id == order_id)
                )
                if (
                    order is None
                    or order.user_id != message.from_user.id
                    or order.status != "AWAITING_RECEIPT"
                ):
                    await message.answer("این سفارش قابل ثبت نیست.")
                    await state.clear()
                    return
                order.receipt_file_id = message.photo[-1].file_id
                order.status = "PENDING_REVIEW"

        await state.clear()
        await message.answer(
            f"{header('فیش دریافت شد')}\n\n"
            f"✅ سفارش <code>#{order.id}</code> برای بررسی مدیریت ارسال شد.\n"
            "نتیجه بررسی و لینک سرویس داخل همین ربات برای شما می‌آید.",
            reply_markup=account_keyboard(),
        )
        from bot.keyboards import order_review_keyboard

        caption = (
            f"{header('فیش پرداخت جدید')}\n\n"
            f"🧾 سفارش: <code>#{order.id}</code>\n"
            f"👤 {escape(order.user.full_name)}\n"
            f"🆔 <code>{order.user_id}</code>\n"
            f"📦 {escape(order.product.title)}\n"
            f"💳 <b>{money(order.final_price)}</b>"
        )
        for admin_id in config.admin_ids:
            try:
                await bot.send_photo(
                    admin_id,
                    photo=order.receipt_file_id,
                    caption=caption,
                    reply_markup=order_review_keyboard(order.id),
                )
            except Exception:
                pass

    @router.message(PurchaseStates.waiting_receipt)
    async def receipt_must_be_photo(message: Message) -> None:
        await message.answer(
            "📸 لطفاً فیش را از گزینه گالری به‌صورت <b>عکس</b> ارسال کنید؛ فایل یا متن پذیرفته نمی‌شود."
        )

    @router.message(Command("wallet"))
    @router.message(F.text == WALLET_TEXT)
    async def wallet_by_message(message: Message, state: FSMContext) -> None:
        await state.clear()
        await upsert_user(message.from_user)
        await show_wallet(message, message.from_user.id)

    @router.callback_query(F.data == "nav:wallet")
    async def wallet_by_callback(callback: CallbackQuery, state: FSMContext) -> None:
        await cleanup_state(state, callback.from_user.id)
        await upsert_user(callback.from_user)
        await show_wallet(callback.message, callback.from_user.id)
        await callback.answer()

    @router.callback_query(F.data == "wallet:history")
    async def wallet_history(callback: CallbackQuery) -> None:
        await show_wallet_history(callback.message, callback.from_user.id)
        await callback.answer()

    @router.callback_query(F.data == "wallet:topup")
    async def wallet_topup_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(WalletStates.waiting_topup_amount)
        await state.set_data({})
        await callback.message.answer(
            f"{header('شارژ کیف پول', 'مرحله ۱ از ۲')}\n\n"
            "مبلغ موردنظر را به تومان و فقط به‌صورت عدد ارسال کنید.\n"
            "مثال: <code>250000</code>",
            reply_markup=back_keyboard("flow:wallet", "↩️ کیف پول", home=True),
        )
        await callback.answer()

    @router.message(WalletStates.waiting_topup_amount, F.text)
    async def wallet_topup_amount(message: Message, state: FSMContext) -> None:
        try:
            amount = int(
                message.text.replace("٬", "").replace(",", "").replace(" ", "").strip()
            )
            if amount <= 0 or amount > 100_000_000_000:
                raise ValueError
        except ValueError:
            await message.answer("مبلغ باید یک عدد مثبت و معتبر به تومان باشد.")
            return

        async with session_factory() as session:
            async with session.begin():
                card_number, card_holder = await get_payment_settings(session)
                if card_number == "تنظیم نشده" or card_holder == "تنظیم نشده":
                    await message.answer("اطلاعات پرداخت هنوز توسط مدیریت تنظیم نشده است.")
                    await state.clear()
                    return
                old_topups = (
                    await session.scalars(
                        select(WalletTopUp).where(
                            WalletTopUp.user_id == message.from_user.id,
                            WalletTopUp.status == "AWAITING_RECEIPT",
                        )
                    )
                ).all()
                for old_topup in old_topups:
                    old_topup.status = "CANCELLED"
                topup = await create_wallet_topup(session, message.from_user.id, amount)

        await state.set_state(WalletStates.waiting_topup_receipt)
        await state.update_data(topup_id=topup.id)
        await message.answer(
            f"{header('واریز شارژ کیف پول', 'مرحله ۲ از ۲')}\n\n"
            f"🧾 شماره درخواست: <code>#{topup.id}</code>\n"
            f"💰 مبلغ شارژ: <b>{money(amount)}</b>\n\n"
            f"شماره کارت:\n<code>{escape(card_number)}</code>\n"
            f"به نام: <b>{escape(card_holder)}</b>\n\n"
            "پس از واریز، تصویر فیش را همین‌جا ارسال کنید.",
            reply_markup=wallet_topup_payment_keyboard(topup.id),
        )

    @router.callback_query(F.data.startswith("topup:back:"))
    async def wallet_topup_back(callback: CallbackQuery, state: FSMContext) -> None:
        topup_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            async with session.begin():
                await cancel_wallet_topup(session, topup_id, callback.from_user.id)
        await state.set_state(WalletStates.waiting_topup_amount)
        await state.set_data({})
        await callback.message.answer(
            f"{header('شارژ کیف پول', 'مرحله ۱ از ۲')}\n\n"
            "مبلغ جدید را به تومان و فقط عدد ارسال کنید:",
            reply_markup=back_keyboard("flow:wallet", "↩️ کیف پول", home=True),
        )
        await callback.answer()

    @router.callback_query(F.data.startswith("topup:cancel:"))
    async def wallet_topup_cancel(callback: CallbackQuery, state: FSMContext) -> None:
        topup_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            async with session.begin():
                cancelled = await cancel_wallet_topup(
                    session, topup_id, callback.from_user.id
                )
        await state.clear()
        await callback.message.answer(
            "✅ درخواست شارژ لغو شد." if cancelled else "این درخواست دیگر قابل لغو نیست.",
            reply_markup=wallet_keyboard(),
        )
        await callback.answer()

    @router.message(WalletStates.waiting_topup_receipt, F.photo)
    async def wallet_topup_receipt(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        data = await state.get_data()
        topup_id = int(data["topup_id"])
        async with session_factory() as session:
            async with session.begin():
                topup = await session.scalar(
                    select(WalletTopUp)
                    .options(joinedload(WalletTopUp.user))
                    .where(WalletTopUp.id == topup_id)
                )
                if (
                    topup is None
                    or topup.user_id != message.from_user.id
                    or topup.status != "AWAITING_RECEIPT"
                ):
                    await message.answer("این درخواست شارژ قابل ثبت نیست.")
                    await state.clear()
                    return
                topup.receipt_file_id = message.photo[-1].file_id
                topup.status = "PENDING_REVIEW"

        await state.clear()
        await message.answer(
            f"{header('فیش شارژ دریافت شد')}\n\n"
            f"✅ درخواست <code>#{topup.id}</code> برای بررسی مدیریت ارسال شد.\n"
            "پس از تأیید، موجودی کیف پول شما خودکار افزایش پیدا می‌کند.",
            reply_markup=wallet_keyboard(),
        )
        caption = (
            f"{header('فیش شارژ کیف پول')}\n\n"
            f"🧾 درخواست: <code>#{topup.id}</code>\n"
            f"👤 {escape(topup.user.full_name)}\n"
            f"🆔 <code>{topup.user_id}</code>\n"
            f"💰 مبلغ: <b>{money(topup.amount_toman)}</b>"
        )
        for admin_id in config.admin_ids:
            try:
                await bot.send_photo(
                    admin_id,
                    photo=topup.receipt_file_id,
                    caption=caption,
                    reply_markup=wallet_topup_review_keyboard(topup.id),
                )
            except Exception:
                pass

    @router.message(WalletStates.waiting_topup_receipt)
    async def wallet_receipt_must_be_photo(message: Message) -> None:
        await message.answer("📸 لطفاً فیش شارژ را به‌صورت عکس ارسال کنید.")

    @router.message(Command("orders"))
    @router.message(F.text == "📦 خریدهای من")
    async def orders_by_message(message: Message) -> None:
        await upsert_user(message.from_user)
        await show_orders(message, message.from_user.id)

    @router.callback_query(F.data == "nav:orders")
    async def orders_by_callback(callback: CallbackQuery) -> None:
        await show_orders(callback.message, callback.from_user.id)
        await callback.answer()

    @router.message(Command("codes"))
    @router.message(F.text == "🎟 کدهای من")
    async def codes_by_message(message: Message) -> None:
        await upsert_user(message.from_user)
        await show_codes(message, message.from_user.id)

    @router.callback_query(F.data == "nav:codes")
    async def codes_by_callback(callback: CallbackQuery) -> None:
        await show_codes(callback.message, callback.from_user.id)
        await callback.answer()

    @router.message(F.text == ACCOUNT_TEXT)
    async def account_by_message(message: Message) -> None:
        await upsert_user(message.from_user)
        await show_account(message, message.from_user.id)

    @router.callback_query(F.data == "nav:account")
    async def account_by_callback(callback: CallbackQuery) -> None:
        await show_account(callback.message, callback.from_user.id)
        await callback.answer()

    @router.message(Command("referral"))
    @router.message(F.text.in_({REWARDS_TEXT, "👥 دعوت دوستان"}))
    async def referral_by_message(message: Message, bot: Bot) -> None:
        await upsert_user(message.from_user)
        await show_referral(message, message.from_user.id, bot)

    @router.callback_query(F.data == "nav:referral")
    async def referral_by_callback(callback: CallbackQuery, bot: Bot) -> None:
        await show_referral(callback.message, callback.from_user.id, bot)
        await callback.answer()

    @router.message(Command("support"))
    @router.message(F.text == SUPPORT_TEXT)
    async def support_by_message(message: Message) -> None:
        await upsert_user(message.from_user)
        await show_support(message)

    @router.callback_query(F.data == "nav:support")
    async def support_by_callback(callback: CallbackQuery, state: FSMContext) -> None:
        await cleanup_state(state, callback.from_user.id)
        await show_support(callback.message)
        await callback.answer()

    @router.callback_query(F.data == "support:new")
    async def ticket_start(callback: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(TicketStates.waiting_subject)
        await callback.message.answer(
            f"{header('تیکت جدید', 'مرحله ۱ از ۲')}\n\nموضوع درخواست را کوتاه بنویسید:",
            reply_markup=back_keyboard("flow:support", "↩️ پشتیبانی", home=True),
        )
        await callback.answer()

    @router.callback_query(F.data == "support:list")
    async def ticket_list(callback: CallbackQuery) -> None:
        await show_ticket_list(callback.message, callback.from_user.id)
        await callback.answer()

    @router.message(TicketStates.waiting_subject, F.text)
    async def ticket_subject(message: Message, state: FSMContext) -> None:
        await state.update_data(subject=message.text[:200])
        await state.set_state(TicketStates.waiting_message)
        await message.answer(
            f"{header('تیکت جدید', 'مرحله ۲ از ۲')}\n\n"
            "شرح کامل مشکل یا درخواست را ارسال کنید:",
            reply_markup=back_keyboard(
                "flow:ticket-subject", "↩️ تغییر موضوع", home=True
            ),
        )

    @router.message(TicketStates.waiting_message, F.text)
    async def ticket_message(message: Message, state: FSMContext, bot: Bot) -> None:
        data = await state.get_data()
        async with session_factory() as session:
            async with session.begin():
                ticket = Ticket(user_id=message.from_user.id, subject=data["subject"])
                session.add(ticket)
                await session.flush()
                session.add(
                    TicketMessage(
                        ticket_id=ticket.id,
                        sender_id=message.from_user.id,
                        is_admin=False,
                        text=message.text,
                    )
                )
        await state.clear()
        await message.answer(
            f"{header('تیکت ثبت شد')}\n\n"
            f"✅ شماره پیگیری: <code>#{ticket.id}</code>\n"
            "پاسخ مدیریت داخل ربات برای شما ارسال می‌شود.",
            reply_markup=support_keyboard(),
        )
        for admin_id in config.admin_ids:
            try:
                await bot.send_message(
                    admin_id,
                    f"{header('تیکت جدید')}\n\n"
                    f"🎫 شماره: <code>#{ticket.id}</code>\n"
                    f"👤 کاربر: <code>{message.from_user.id}</code>\n"
                    f"📌 موضوع: {escape(ticket.subject)}\n\n"
                    f"{escape(message.text)}",
                    reply_markup=ticket_admin_keyboard(ticket.id),
                )
            except Exception:
                pass

    @router.callback_query(F.data.startswith("userticket:reply:"))
    async def user_ticket_reply_start(callback: CallbackQuery, state: FSMContext) -> None:
        ticket_id = int(callback.data.split(":")[2])
        async with session_factory() as session:
            ticket = await session.get(Ticket, ticket_id)
        if ticket is None or ticket.user_id != callback.from_user.id:
            await callback.answer("تیکت پیدا نشد.", show_alert=True)
            return
        if ticket.status != "OPEN":
            await callback.answer("این تیکت بسته شده است.", show_alert=True)
            return
        await state.set_state(TicketStates.waiting_reply)
        await state.update_data(ticket_id=ticket_id)
        await callback.message.answer(
            f"پاسخ خود برای تیکت <code>#{ticket_id}</code> را ارسال کنید:",
            reply_markup=back_keyboard("flow:tickets", "↩️ تیکت‌های من", home=True),
        )
        await callback.answer()

    @router.message(TicketStates.waiting_reply, F.text)
    async def user_ticket_reply_save(
        message: Message, state: FSMContext, bot: Bot
    ) -> None:
        data = await state.get_data()
        ticket_id = int(data["ticket_id"])
        async with session_factory() as session:
            async with session.begin():
                ticket = await session.get(Ticket, ticket_id)
                if (
                    ticket is None
                    or ticket.user_id != message.from_user.id
                    or ticket.status != "OPEN"
                ):
                    await message.answer("این تیکت قابل پاسخ‌گویی نیست.")
                    await state.clear()
                    return
                session.add(
                    TicketMessage(
                        ticket_id=ticket_id,
                        sender_id=message.from_user.id,
                        is_admin=False,
                        text=message.text,
                    )
                )
                ticket.updated_at = utcnow()
        await state.clear()
        await message.answer(
            f"✅ پاسخ شما به تیکت <code>#{ticket_id}</code> ثبت شد.",
            reply_markup=support_keyboard(),
        )
        for admin_id in config.admin_ids:
            try:
                await bot.send_message(
                    admin_id,
                    f"{header('پاسخ جدید تیکت')}\n\n"
                    f"🎫 تیکت: <code>#{ticket_id}</code>\n"
                    f"👤 کاربر: <code>{message.from_user.id}</code>\n\n"
                    f"{escape(message.text)}",
                    reply_markup=ticket_admin_keyboard(ticket_id),
                )
            except Exception:
                pass

    @router.message(F.text == HELP_TEXT)
    async def help_message(message: Message) -> None:
        await message.answer(
            f"{header('راهنمای استفاده')}\n\n"
            "1️⃣ از «خرید سرویس» یک بسته موجود انتخاب کنید.\n"
            "2️⃣ کد تخفیف را وارد کنید یا بدون تخفیف ادامه دهید.\n"
            "3️⃣ از کیف پول برای تحویل فوری استفاده کنید یا فیش کارت‌به‌کارت بفرستید.\n"
            "4️⃣ شارژ کیف پول پس از تأیید ادمین قابل استفاده می‌شود.\n\n"
            "در همه مراحل دکمه بازگشت در دسترس است."
        )

    @router.message(F.text.in_({ADMIN_TEXT, "⚙️ مدیریت"}))
    @router.message(Command("admin"))
    async def admin_entry(message: Message) -> None:
        if message.from_user.id not in config.admin_ids:
            await message.answer("این بخش فقط برای مدیریت است.")
            return
        await message.answer(
            f"{header('پنل مدیریت', config.store_name)}",
            reply_markup=admin_menu(),
        )

    return router
