from __future__ import annotations

import asyncio
import secrets
import string
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from bot.models import (
    DiscountCode,
    InventoryItem,
    Order,
    Product,
    RewardGrant,
    Setting,
    User,
    WalletAccount,
    WalletTopUp,
    WalletTransaction,
    utcnow,
)

_inventory_lock = asyncio.Lock()
_wallet_lock = asyncio.Lock()


@dataclass(slots=True)
class ApprovalResult:
    ok: bool
    reason: str
    link: str | None = None
    user_id: int | None = None
    product_title: str | None = None
    referrer_id: int | None = None


@dataclass(slots=True)
class WalletPurchaseResult:
    ok: bool
    reason: str
    link: str | None = None
    user_id: int | None = None
    product_title: str | None = None
    order_id: int | None = None
    final_price: int | None = None
    balance_after: int | None = None
    referrer_id: int | None = None


@dataclass(slots=True)
class WalletTopUpResult:
    ok: bool
    reason: str
    user_id: int | None = None
    amount_toman: int | None = None
    balance_after: int | None = None
    topup_id: int | None = None


def generate_code(percent: int) -> str:
    alphabet = string.ascii_uppercase + string.digits
    token = "".join(secrets.choice(alphabet) for _ in range(8))
    return f"VPN{percent}-{token}"


async def ensure_user(
    session: AsyncSession,
    user_id: int,
    username: str | None,
    full_name: str,
    referrer_id: int | None = None,
) -> tuple[User, bool]:
    user = await session.get(User, user_id)
    created = user is None
    if user is None:
        valid_referrer = None
        if referrer_id and referrer_id != user_id:
            valid_referrer = await session.get(User, referrer_id)
        user = User(
            id=user_id,
            username=username,
            full_name=full_name,
            referrer_id=valid_referrer.id if valid_referrer else None,
        )
        session.add(user)
    else:
        user.username = username
        user.full_name = full_name
    await session.flush()
    return user, created


async def create_invite_discount_rewards(
    session: AsyncSession, referrer_id: int
) -> list[DiscountCode]:
    referrer = await session.get(User, referrer_id)
    if referrer is None:
        return []

    invited_count = await session.scalar(
        select(func.count(User.id)).where(User.referrer_id == referrer_id)
    )
    target = int(invited_count or 0) // 5
    created: list[DiscountCode] = []

    while referrer.invite_discount_rewards_granted < target:
        milestone = referrer.invite_discount_rewards_granted + 1
        source_ref = f"invite5:{referrer_id}:{milestone}"
        existing = await session.scalar(
            select(DiscountCode).where(DiscountCode.source_ref == source_ref)
        )
        if existing is None:
            code = DiscountCode(
                code=generate_code(10),
                percent=10,
                owner_user_id=referrer_id,
                expires_at=utcnow() + timedelta(days=30),
                source="INVITE_5",
                source_ref=source_ref,
            )
            session.add(code)
            created.append(code)
        referrer.invite_discount_rewards_granted = milestone
    await session.flush()
    return created


async def get_payment_settings(session: AsyncSession) -> tuple[str, str]:
    card_number = await session.get(Setting, "card_number")
    card_holder = await session.get(Setting, "card_holder")
    return (
        card_number.value if card_number else "تنظیم نشده",
        card_holder.value if card_holder else "تنظیم نشده",
    )


async def validate_discount(
    session: AsyncSession, code_text: str, user_id: int
) -> DiscountCode | None:
    code = await session.scalar(
        select(DiscountCode).where(DiscountCode.code == code_text.strip().upper())
    )
    if code is None:
        return None
    if code.status != "AVAILABLE" or code.expires_at < utcnow():
        return None
    if code.owner_user_id is not None and code.owner_user_id != user_id:
        return None
    return code


async def create_order(
    session: AsyncSession,
    user_id: int,
    product: Product,
    discount: DiscountCode | None = None,
) -> Order:
    discount_amount = 0
    if discount is not None:
        discount_amount = product.price_toman * discount.percent // 100

    order = Order(
        user_id=user_id,
        product_id=product.id,
        base_price=product.price_toman,
        discount_amount=discount_amount,
        final_price=max(0, product.price_toman - discount_amount),
        discount_code_id=discount.id if discount else None,
    )
    session.add(order)
    await session.flush()

    if discount is not None:
        discount.status = "RESERVED"
        discount.reserved_order_id = order.id
    await session.flush()
    return order


async def release_order_discount(session: AsyncSession, order: Order) -> None:
    if order.discount_code_id is None:
        return
    code = await session.get(DiscountCode, order.discount_code_id)
    if code and code.status == "RESERVED" and code.reserved_order_id == order.id:
        code.status = "AVAILABLE"
        code.reserved_order_id = None


async def mark_order_discount_used(session: AsyncSession, order: Order) -> None:
    if order.discount_code_id is None:
        return
    code = await session.get(DiscountCode, order.discount_code_id)
    if code:
        code.status = "USED"
        code.reserved_order_id = None
        code.used_by_user_id = order.user_id
        code.used_at = utcnow()


async def cancel_open_card_orders(session: AsyncSession, user_id: int) -> None:
    orders = (
        await session.scalars(
            select(Order).where(
                Order.user_id == user_id,
                Order.status == "AWAITING_RECEIPT",
            )
        )
    ).all()
    for order in orders:
        order.status = "CANCELLED"
        await release_order_discount(session, order)


async def approve_order(
    session_factory: async_sessionmaker, order_id: int, admin_id: int
) -> ApprovalResult:
    async with _inventory_lock:
        async with session_factory() as session:
            async with session.begin():
                order = await session.scalar(
                    select(Order)
                    .options(joinedload(Order.product), joinedload(Order.user))
                    .where(Order.id == order_id)
                    .with_for_update()
                )
                if order is None:
                    return ApprovalResult(False, "سفارش پیدا نشد")
                if order.status != "PENDING_REVIEW":
                    return ApprovalResult(False, "این سفارش قبلاً بررسی شده است")

                item = await session.scalar(
                    select(InventoryItem)
                    .where(
                        InventoryItem.product_id == order.product_id,
                        InventoryItem.is_used.is_(False),
                    )
                    .order_by(InventoryItem.id)
                    .with_for_update(skip_locked=True)
                )
                if item is None:
                    return ApprovalResult(False, "موجودی این بسته تمام شده است")

                item.is_used = True
                item.used_at = utcnow()
                item.used_by_user_id = order.user_id
                item.order_id = order.id
                item.used_reason = "PURCHASE"
                order.status = "APPROVED"
                order.reviewed_at = utcnow()
                order.reviewed_by = admin_id
                await mark_order_discount_used(session, order)

                return ApprovalResult(
                    True,
                    "تأیید شد",
                    link=item.link,
                    user_id=order.user_id,
                    product_title=order.product.title,
                    referrer_id=order.user.referrer_id,
                )


async def reject_order(
    session_factory: async_sessionmaker, order_id: int, admin_id: int
) -> ApprovalResult:
    async with session_factory() as session:
        async with session.begin():
            order = await session.scalar(
                select(Order).where(Order.id == order_id).with_for_update()
            )
            if order is None:
                return ApprovalResult(False, "سفارش پیدا نشد")
            if order.status != "PENDING_REVIEW":
                return ApprovalResult(False, "این سفارش قبلاً بررسی شده است")
            order.status = "REJECTED"
            order.reviewed_at = utcnow()
            order.reviewed_by = admin_id
            await release_order_discount(session, order)
            return ApprovalResult(True, "رد شد", user_id=order.user_id)


async def get_wallet_balance(session: AsyncSession, user_id: int) -> int:
    account = await session.get(WalletAccount, user_id)
    return int(account.balance_toman if account else 0)


async def _get_or_create_wallet_account(
    session: AsyncSession, user_id: int, *, lock: bool = False
) -> WalletAccount:
    query = select(WalletAccount).where(WalletAccount.user_id == user_id)
    if lock:
        query = query.with_for_update()
    account = await session.scalar(query)
    if account is None:
        account = WalletAccount(user_id=user_id, balance_toman=0)
        session.add(account)
        await session.flush()
    return account


async def create_wallet_topup(
    session: AsyncSession, user_id: int, amount_toman: int
) -> WalletTopUp:
    if amount_toman <= 0:
        raise ValueError("Wallet top-up amount must be positive")
    topup = WalletTopUp(user_id=user_id, amount_toman=amount_toman)
    session.add(topup)
    await session.flush()
    return topup


async def cancel_wallet_topup(
    session: AsyncSession, topup_id: int, user_id: int
) -> bool:
    topup = await session.scalar(
        select(WalletTopUp).where(WalletTopUp.id == topup_id).with_for_update()
    )
    if (
        topup is None
        or topup.user_id != user_id
        or topup.status != "AWAITING_RECEIPT"
    ):
        return False
    topup.status = "CANCELLED"
    return True


async def approve_wallet_topup(
    session_factory: async_sessionmaker, topup_id: int, admin_id: int
) -> WalletTopUpResult:
    async with _wallet_lock:
        async with session_factory() as session:
            async with session.begin():
                topup = await session.scalar(
                    select(WalletTopUp)
                    .where(WalletTopUp.id == topup_id)
                    .with_for_update()
                )
                if topup is None:
                    return WalletTopUpResult(False, "درخواست شارژ پیدا نشد")
                if topup.status != "PENDING_REVIEW":
                    return WalletTopUpResult(False, "این درخواست قبلاً بررسی شده است")

                account = await _get_or_create_wallet_account(
                    session, topup.user_id, lock=True
                )
                account.balance_toman += topup.amount_toman
                account.updated_at = utcnow()
                topup.status = "APPROVED"
                topup.reviewed_at = utcnow()
                topup.reviewed_by = admin_id
                session.add(
                    WalletTransaction(
                        user_id=topup.user_id,
                        amount_toman=topup.amount_toman,
                        kind="TOPUP",
                        balance_after=account.balance_toman,
                        topup_id=topup.id,
                        source_ref=f"TOPUP:{topup.id}",
                    )
                )
                await session.flush()
                return WalletTopUpResult(
                    True,
                    "کیف پول شارژ شد",
                    user_id=topup.user_id,
                    amount_toman=topup.amount_toman,
                    balance_after=account.balance_toman,
                    topup_id=topup.id,
                )


async def reject_wallet_topup(
    session_factory: async_sessionmaker, topup_id: int, admin_id: int
) -> WalletTopUpResult:
    async with session_factory() as session:
        async with session.begin():
            topup = await session.scalar(
                select(WalletTopUp)
                .where(WalletTopUp.id == topup_id)
                .with_for_update()
            )
            if topup is None:
                return WalletTopUpResult(False, "درخواست شارژ پیدا نشد")
            if topup.status != "PENDING_REVIEW":
                return WalletTopUpResult(False, "این درخواست قبلاً بررسی شده است")
            topup.status = "REJECTED"
            topup.reviewed_at = utcnow()
            topup.reviewed_by = admin_id
            return WalletTopUpResult(
                True,
                "درخواست رد شد",
                user_id=topup.user_id,
                amount_toman=topup.amount_toman,
                topup_id=topup.id,
            )


async def purchase_with_wallet(
    session_factory: async_sessionmaker,
    user_id: int,
    product_id: int,
    discount_code_text: str | None,
) -> WalletPurchaseResult:
    async with _wallet_lock:
        async with _inventory_lock:
            async with session_factory() as session:
                async with session.begin():
                    await cancel_open_card_orders(session, user_id)

                    product = await session.scalar(
                        select(Product)
                        .where(Product.id == product_id)
                        .with_for_update()
                    )
                    if product is None or not product.active or product.price_toman <= 0:
                        return WalletPurchaseResult(False, "این بسته در دسترس نیست")

                    discount = None
                    if discount_code_text:
                        discount = await validate_discount(
                            session, discount_code_text, user_id
                        )
                        if discount is None:
                            return WalletPurchaseResult(
                                False, "کد تخفیف نامعتبر یا استفاده‌شده است"
                            )

                    discount_amount = (
                        product.price_toman * discount.percent // 100
                        if discount
                        else 0
                    )
                    final_price = max(0, product.price_toman - discount_amount)
                    account = await _get_or_create_wallet_account(
                        session, user_id, lock=True
                    )
                    if account.balance_toman < final_price:
                        return WalletPurchaseResult(
                            False,
                            "موجودی کیف پول کافی نیست",
                            user_id=user_id,
                            final_price=final_price,
                            balance_after=account.balance_toman,
                        )

                    item = await session.scalar(
                        select(InventoryItem)
                        .where(
                            InventoryItem.product_id == product_id,
                            InventoryItem.is_used.is_(False),
                        )
                        .order_by(InventoryItem.id)
                        .with_for_update(skip_locked=True)
                    )
                    if item is None:
                        return WalletPurchaseResult(False, "موجودی این بسته تمام شده است")

                    order = await create_order(session, user_id, product, discount)
                    order.status = "APPROVED"
                    order.reviewed_at = utcnow()
                    order.reviewed_by = None
                    await mark_order_discount_used(session, order)

                    item.is_used = True
                    item.used_at = utcnow()
                    item.used_by_user_id = user_id
                    item.order_id = order.id
                    item.used_reason = "PURCHASE"

                    account.balance_toman -= order.final_price
                    account.updated_at = utcnow()
                    session.add(
                        WalletTransaction(
                            user_id=user_id,
                            amount_toman=-order.final_price,
                            kind="PURCHASE",
                            balance_after=account.balance_toman,
                            order_id=order.id,
                            source_ref=f"ORDER:{order.id}",
                        )
                    )
                    user = await session.get(User, user_id)
                    await session.flush()
                    return WalletPurchaseResult(
                        True,
                        "خرید با کیف پول انجام شد",
                        link=item.link,
                        user_id=user_id,
                        product_title=product.title,
                        order_id=order.id,
                        final_price=order.final_price,
                        balance_after=account.balance_toman,
                        referrer_id=user.referrer_id if user else None,
                    )


async def create_referral_purchase_rewards(
    session: AsyncSession, referrer_id: int
) -> int:
    referrer = await session.get(User, referrer_id)
    if referrer is None:
        return 0

    qualified_count = await session.scalar(
        select(func.count(distinct(User.id)))
        .join(Order, Order.user_id == User.id)
        .where(User.referrer_id == referrer_id, Order.status == "APPROVED")
    )
    target = int(qualified_count or 0) // 3
    created = 0
    while referrer.referral_link_rewards_granted < target:
        milestone = referrer.referral_link_rewards_granted + 1
        exists = await session.scalar(
            select(RewardGrant).where(
                RewardGrant.user_id == referrer_id,
                RewardGrant.kind == "REFERRAL_3_PURCHASES",
                RewardGrant.milestone == milestone,
            )
        )
        if exists is None:
            session.add(
                RewardGrant(
                    user_id=referrer_id,
                    kind="REFERRAL_3_PURCHASES",
                    milestone=milestone,
                )
            )
            created += 1
        referrer.referral_link_rewards_granted = milestone
    await session.flush()
    return created


async def fulfill_pending_rewards(
    session_factory: async_sessionmaker,
) -> list[tuple[int, str]]:
    deliveries: list[tuple[int, str]] = []
    async with _inventory_lock:
        async with session_factory() as session:
            async with session.begin():
                product_10 = await session.scalar(
                    select(Product)
                    .where(Product.volume_gb == 10, Product.active.is_(True))
                    .order_by(Product.id)
                )
                if product_10 is None:
                    return []

                rewards = (
                    await session.scalars(
                        select(RewardGrant)
                        .where(
                            RewardGrant.kind == "REFERRAL_3_PURCHASES",
                            RewardGrant.status == "PENDING",
                        )
                        .order_by(RewardGrant.id)
                        .with_for_update(skip_locked=True)
                    )
                ).all()

                for reward in rewards:
                    item = await session.scalar(
                        select(InventoryItem)
                        .where(
                            InventoryItem.product_id == product_10.id,
                            InventoryItem.is_used.is_(False),
                        )
                        .order_by(InventoryItem.id)
                        .with_for_update(skip_locked=True)
                    )
                    if item is None:
                        break
                    item.is_used = True
                    item.used_at = utcnow()
                    item.used_by_user_id = reward.user_id
                    item.used_reason = "REFERRAL_REWARD"
                    reward.status = "DELIVERED"
                    reward.inventory_item_id = item.id
                    reward.delivered_at = utcnow()
                    deliveries.append((reward.user_id, item.link))
    return deliveries


async def create_admin_discount(
    session: AsyncSession, percent: int, owner_user_id: int
) -> DiscountCode:
    if percent not in {5, 10, 15, 20, 25}:
        raise ValueError("Discount percent must be 5, 10, 15, 20 or 25")
    code = DiscountCode(
        code=generate_code(percent),
        percent=percent,
        owner_user_id=owner_user_id,
        expires_at=utcnow() + timedelta(days=30),
        source="ADMIN",
    )
    session.add(code)
    await session.flush()
    return code
