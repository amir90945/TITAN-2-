from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

if __package__ in {None, ""}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import func, select

from bot.config import normalize_database_url
from bot.db import DEFAULT_PRODUCTS, init_database, make_engine, make_session_factory
from bot.models import (
    DiscountCode,
    InventoryItem,
    Order,
    Product,
    WalletAccount,
    WalletTopUp,
    WalletTransaction,
)
from bot.services import (
    approve_order,
    approve_wallet_topup,
    create_admin_discount,
    create_order,
    create_wallet_topup,
    ensure_user,
    purchase_with_wallet,
    validate_discount,
)


async def run() -> None:
    assert normalize_database_url("postgres://u:p@h/db") == "postgresql+asyncpg://u:p@h/db"
    assert normalize_database_url("postgresql://u:p@h/db") == "postgresql+asyncpg://u:p@h/db"

    with tempfile.TemporaryDirectory() as temp_dir:
        db_path = Path(temp_dir) / "smoke.db"
        engine = make_engine(f"sqlite+aiosqlite:///{db_path}")
        sessions = make_session_factory(engine)
        await init_database(engine, sessions)

        async with sessions() as session:
            async with session.begin():
                count = int(await session.scalar(select(func.count(Product.id))) or 0)
                volumes = set((await session.scalars(select(Product.volume_gb))).all())
                product = await session.scalar(
                    select(Product).where(Product.volume_gb == 10)
                )
                assert product is not None
                product.price_toman = 100_000
                user, created = await ensure_user(
                    session, 1001, "test_user", "Test User"
                )
                assert created and user.id == 1001
                session.add_all(
                    [
                        InventoryItem(product_id=product.id, link="vless://card-test"),
                        InventoryItem(product_id=product.id, link="vless://wallet-test"),
                    ]
                )
                card_code = await create_admin_discount(session, 10, user.id)
                valid_code = await validate_discount(session, card_code.code, user.id)
                assert valid_code is not None
                card_order = await create_order(session, user.id, product, valid_code)
                card_order.status = "PENDING_REVIEW"
                card_order_id = card_order.id
                card_code_id = card_code.id

        card_result = await approve_order(sessions, card_order_id, admin_id=999)
        assert card_result.ok
        assert card_result.link == "vless://card-test"
        assert card_result.user_id == 1001

        async with sessions() as session:
            async with session.begin():
                topup = await create_wallet_topup(session, 1001, 200_000)
                topup.receipt_file_id = "photo-file-id"
                topup.status = "PENDING_REVIEW"
                topup_id = topup.id
                wallet_code = await create_admin_discount(session, 10, 1001)
                wallet_code_text = wallet_code.code

        topup_result = await approve_wallet_topup(sessions, topup_id, admin_id=999)
        assert topup_result.ok
        assert topup_result.balance_after == 200_000

        duplicate_topup = await approve_wallet_topup(sessions, topup_id, admin_id=999)
        assert not duplicate_topup.ok

        wallet_result = await purchase_with_wallet(
            sessions,
            user_id=1001,
            product_id=product.id,
            discount_code_text=wallet_code_text,
        )
        assert wallet_result.ok
        assert wallet_result.link == "vless://wallet-test"
        assert wallet_result.final_price == 90_000
        assert wallet_result.balance_after == 110_000

        async with sessions() as session:
            card_order = await session.get(Order, card_order_id)
            card_code = await session.get(DiscountCode, card_code_id)
            topup = await session.get(WalletTopUp, topup_id)
            account = await session.get(WalletAccount, 1001)
            transactions = (
                await session.scalars(
                    select(WalletTransaction)
                    .where(WalletTransaction.user_id == 1001)
                    .order_by(WalletTransaction.id)
                )
            ).all()
            used_items = (
                await session.scalars(
                    select(InventoryItem).where(InventoryItem.is_used.is_(True))
                )
            ).all()

            assert card_order is not None and card_order.status == "APPROVED"
            assert card_code is not None and card_code.status == "USED"
            assert topup is not None and topup.status == "APPROVED"
            assert account is not None and account.balance_toman == 110_000
            assert [tx.amount_toman for tx in transactions] == [200_000, -90_000]
            assert len(used_items) == 2

        await engine.dispose()

    assert count == len(DEFAULT_PRODUCTS)
    assert set(DEFAULT_PRODUCTS).issubset(volumes)
    print("smoke test passed")


if __name__ == "__main__":
    asyncio.run(run())
