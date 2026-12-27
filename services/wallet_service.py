from __future__ import annotations

import logging
import secrets
from typing import Any

import aiosqlite

from database.connection import DatabaseManager

logger = logging.getLogger("wallet_service")


def generate_tx_code() -> str:
    return f"TX-{secrets.token_hex(6).upper()}"


class WalletService:
    """Shared atomic wallet operations for all payment methods."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    async def get_balance(self, customer_id: int) -> int:
        async with self.db.connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT balance FROM wallets WHERE customer_id = ?;",
                    (customer_id,),
                )
            ).fetchone()
            return int(row["balance"]) if row else 0

    async def credit_wallet_in_tx(
        self,
        conn: aiosqlite.Connection,
        customer_id: int,
        amount: int,
        tx_type: str = "deposit",
        reference_code: str | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        """Credit customer wallet inside an existing DB transaction.

        Caller is responsible for idempotency / deduplication before calling.
        """
        if amount <= 0:
            raise ValueError("Số tiền cộng ví phải lớn hơn 0")

        await conn.execute(
            "INSERT OR IGNORE INTO wallets (customer_id, balance) VALUES (?, 0);",
            (customer_id,),
        )
        row = await (
            await conn.execute(
                "SELECT balance, total_deposited, version FROM wallets WHERE customer_id = ?;",
                (customer_id,),
            )
        ).fetchone()
        if not row:
            raise RuntimeError(f"Không tìm thấy ví của khách hàng #{customer_id}")

        balance_before = int(row["balance"])
        balance_after = balance_before + amount
        total_deposited = int(row["total_deposited"]) + (amount if tx_type == "deposit" else 0)
        version = int(row["version"])

        cur = await conn.execute(
            """
            UPDATE wallets
            SET balance = ?, total_deposited = ?, version = version + 1, updated_at = datetime('now', 'localtime')
            WHERE customer_id = ? AND version = ?;
            """,
            (balance_after, total_deposited, customer_id, version),
        )
        if cur.rowcount != 1:
            raise RuntimeError("Xung đột cập nhật ví (optimistic lock), vui lòng thử lại")

        tx_code = generate_tx_code()
        await conn.execute(
            """
            INSERT INTO transactions (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note),
        )
        logger.info(
            "Wallet credited: customer_id=%s amount=%s before=%s after=%s ref=%s tx_code=%s",
            customer_id,
            amount,
            balance_before,
            balance_after,
            reference_code,
            tx_code,
        )
        return {
            "tx_code": tx_code,
            "balance_before": balance_before,
            "balance_after": balance_after,
        }
