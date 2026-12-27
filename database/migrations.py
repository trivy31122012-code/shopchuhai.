from __future__ import annotations

from database.connection import DatabaseManager
from database.models import SCHEMA_SQL

PAYMENT_GATEWAYS_SQL = """
CREATE TABLE IF NOT EXISTS payment_transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tx_id TEXT NOT NULL UNIQUE,
    customer_id INTEGER NOT NULL,
    provider TEXT NOT NULL CHECK (provider IN ('sepay', 'doithe')),
    method TEXT NOT NULL CHECK (method IN ('bank_webhook', 'card_api')),
    amount INTEGER NOT NULL CHECK (amount > 0),
    credited_amount INTEGER NOT NULL DEFAULT 0 CHECK (credited_amount >= 0),
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'processing', 'success', 'failed', 'mismatch')),
    reference_code TEXT UNIQUE,
    provider_tx_id TEXT,
    telco TEXT,
    card_serial TEXT,
    card_code_masked TEXT,
    provider_status TEXT,
    provider_message TEXT,
    raw_payload TEXT,
    wallet_credited INTEGER NOT NULL DEFAULT 0 CHECK (wallet_credited IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
    FOREIGN KEY (customer_id) REFERENCES customers(id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_payment_tx_customer ON payment_transactions(customer_id);
CREATE INDEX IF NOT EXISTS idx_payment_tx_provider_tx ON payment_transactions(provider, provider_tx_id);
CREATE INDEX IF NOT EXISTS idx_payment_tx_status ON payment_transactions(status);
"""

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "initial_schema", SCHEMA_SQL),
    (2, "payment_gateways_schema", PAYMENT_GATEWAYS_SQL),
]


async def run_migrations(db: DatabaseManager, super_admin_ids: set[int]) -> None:
    async with db.transaction() as conn:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                applied_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );
            """
        )
        cur = await conn.execute("SELECT version FROM schema_migrations;")
        applied = {row["version"] for row in await cur.fetchall()}

        for version, name, sql in MIGRATIONS:
            if version in applied:
                continue
            await conn.executescript(sql)
            await conn.execute(
                "INSERT INTO schema_migrations (version, name) VALUES (?, ?);",
                (version, name),
            )

        for admin_id in super_admin_ids:
            await conn.execute(
                """
                INSERT INTO staff (telegram_id, full_name, role, is_active)
                VALUES (?, ?, 'super_admin', 1)
                ON CONFLICT(telegram_id) DO UPDATE SET
                    role = 'super_admin',
                    is_active = 1,
                    updated_at = datetime('now', 'localtime');
                """,
                (admin_id, f"Admin #{admin_id}"),
            )
