from __future__ import annotations

import hashlib
import json
import logging
import re
import secrets
from typing import Any

import aiohttp

from config import BotConfig
from database.connection import DatabaseManager
from services.notification_service import NotificationService
from services.wallet_service import WalletService

logger = logging.getLogger("payment_service")


def generate_payment_tx_id() -> str:
    return f"PAY-{secrets.token_hex(6).upper()}"


def mask_card_code(code: str) -> str:
    if len(code) <= 4:
        return "*" * len(code)
    return f"{code[:2]}{'*' * (len(code) - 4)}{code[-2:]}"


def compute_doithe_sign(partner_key: str, code: str, serial: str) -> str:
    raw = f"{partner_key}{code}{serial}".encode("utf-8")
    return hashlib.md5(raw).hexdigest()


class PaymentService:
    """Unified Payment Service for SePay (Webhook) and DOITHE.VN (Merchant API)."""

    def __init__(
        self,
        db: DatabaseManager,
        config: BotConfig,
        wallet: WalletService,
        notifier: NotificationService,
    ) -> None:
        self.db = db
        self.config = config
        self.wallet = wallet
        self.notifier = notifier

    async def _credit_once_in_tx(
        self,
        *,
        tx_id: str,
        credited_amount: int,
        provider_tx_id: str | None,
        provider_status: str,
        provider_message: str,
        raw_payload: dict[str, Any],
        note: str,
    ) -> tuple[bool, dict[str, Any]]:
        """Atomically mark payment_transactions as credited and credit wallet once."""
        async with self.db.transaction() as conn:
            row = await (
                await conn.execute(
                    "SELECT * FROM payment_transactions WHERE tx_id = ?;",
                    (tx_id,),
                )
            ).fetchone()
            if not row:
                return False, {"error": "Transaction not found"}
            if int(row["wallet_credited"]) == 1 or row["status"] == "success":
                logger.info("Duplicate credit prevented for tx_id=%s", tx_id)
                return False, {"duplicate": True, "tx_id": tx_id}

            cur = await conn.execute(
                """
                UPDATE payment_transactions
                SET status = 'success',
                    credited_amount = ?,
                    provider_tx_id = COALESCE(?, provider_tx_id),
                    provider_status = ?,
                    provider_message = ?,
                    raw_payload = ?,
                    wallet_credited = 1,
                    updated_at = datetime('now', 'localtime')
                WHERE tx_id = ? AND wallet_credited = 0;
                """,
                (
                    credited_amount,
                    provider_tx_id,
                    provider_status,
                    provider_message,
                    json.dumps(raw_payload, ensure_ascii=False),
                    tx_id,
                ),
            )
            if cur.rowcount != 1:
                return False, {"duplicate": True, "tx_id": tx_id}

            wallet_res = await self.wallet.credit_wallet_in_tx(
                conn,
                customer_id=int(row["customer_id"]),
                amount=credited_amount,
                tx_type="deposit",
                reference_code=tx_id,
                note=note,
            )
            return True, {
                "tx_id": tx_id,
                "customer_id": int(row["customer_id"]),
                "provider": row["provider"],
                "amount": int(row["amount"]),
                "credited_amount": credited_amount,
                "balance_after": wallet_res["balance_after"],
            }

    # ------------------------------------------------------------------
    # 1. SEPAY WEBHOOK
    # ------------------------------------------------------------------
    async def process_sepay_webhook(self, payload: dict[str, Any]) -> dict[str, Any]:
        sepay_id = str(payload.get("id", "")).strip()
        transfer_type = str(payload.get("transferType", "")).strip().lower()
        transfer_amount = int(payload.get("transferAmount") or 0)
        code = str(payload.get("code") or "").strip()
        content = str(payload.get("content") or "").strip()
        reference_code = str(payload.get("referenceCode") or "").strip()

        if transfer_type != "in" or transfer_amount <= 0 or not sepay_id:
            return {"status": "ignored", "reason": "Not an incoming positive transfer"}

        # Deduplicate by SePay transaction id
        async with self.db.connect() as conn:
            existing = await (
                await conn.execute(
                    "SELECT tx_id, status, wallet_credited FROM payment_transactions WHERE provider = 'sepay' AND provider_tx_id = ?;",
                    (sepay_id,),
                )
            ).fetchone()
            if existing:
                logger.info("SePay webhook duplicate ignored: sepay_id=%s tx_id=%s", sepay_id, existing["tx_id"])
                return {"status": "duplicate", "tx_id": existing["tx_id"]}

            # Match deposit by code or content
            dep = None
            if code:
                dep = await (
                    await conn.execute(
                        "SELECT * FROM deposits WHERE transfer_content = ? AND status = 'pending_approval';",
                        (code,),
                    )
                ).fetchone()
            if not dep and content:
                prefix = re.escape(self.config.deposit_prefix)
                m = re.search(rf"({prefix}[A-Z0-9]+)", content.upper())
                if m:
                    dep = await (
                        await conn.execute(
                            "SELECT * FROM deposits WHERE transfer_content = ? AND status = 'pending_approval';",
                            (m.group(1),),
                        )
                    ).fetchone()

        if not dep:
            logger.warning("SePay webhook unmatched: sepay_id=%s code=%s content=%s", sepay_id, code, content)
            return {"status": "unmatched", "sepay_id": sepay_id}

        tx_id = generate_payment_tx_id()
        expected_amount = int(dep["amount"])
        customer_id = int(dep["customer_id"])
        deposit_code = str(dep["deposit_code"])

        # Create payment_transactions record
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO payment_transactions (
                    tx_id, customer_id, provider, method, amount, status,
                    reference_code, provider_tx_id, provider_status, provider_message, raw_payload
                ) VALUES (?, ?, 'sepay', 'bank_webhook', ?, 'pending', ?, ?, 'received', ?, ?);
                """,
                (
                    tx_id,
                    customer_id,
                    expected_amount,
                    deposit_code,
                    sepay_id,
                    f"Bank ref: {reference_code}",
                    json.dumps(payload, ensure_ascii=False),
                ),
            )

        if transfer_amount != expected_amount:
            async with self.db.transaction() as conn:
                await conn.execute(
                    """
                    UPDATE payment_transactions
                    SET status = 'mismatch',
                        provider_message = ?,
                        updated_at = datetime('now', 'localtime')
                    WHERE tx_id = ?;
                    """,
                    (f"Lệch tiền: nhận {transfer_amount} != yêu cầu {expected_amount}", tx_id),
                )
            await self.notifier.notify_payment_result(
                customer_id=customer_id,
                tx_id=tx_id,
                provider="sepay",
                status="mismatch",
                amount=expected_amount,
                credited_amount=0,
                reason=f"Nhận {transfer_amount:,}đ nhưng yêu cầu {expected_amount:,}đ",
            )
            return {"status": "mismatch", "tx_id": tx_id}

        ok, info = await self._credit_once_in_tx(
            tx_id=tx_id,
            credited_amount=transfer_amount,
            provider_tx_id=sepay_id,
            provider_status="matched",
            provider_message=f"SePay #{sepay_id} ({reference_code})",
            raw_payload=payload,
            note=f"Nạp SePay {deposit_code}",
        )
        if ok:
            async with self.db.transaction() as conn:
                await conn.execute(
                    """
                    UPDATE deposits
                    SET status = 'approved',
                        review_reason = ?,
                        reviewed_at = datetime('now', 'localtime')
                    WHERE id = ? AND status = 'pending_approval';
                    """,
                    (f"Auto-verified via SePay #{sepay_id}", int(dep["id"])),
                )
            await self.notifier.notify_payment_result(
                customer_id=customer_id,
                tx_id=tx_id,
                provider="sepay",
                status="success",
                amount=expected_amount,
                credited_amount=transfer_amount,
                balance_after=info["balance_after"],
            )
            return {"status": "success", "tx_id": tx_id}

        return {"status": "duplicate", "tx_id": tx_id}

    # ------------------------------------------------------------------
    # 2. DOITHE.VN MERCHANT API
    # ------------------------------------------------------------------
    def _ensure_doithe_configured(self) -> None:
        if not self.config.doithe_partner_id or not self.config.doithe_partner_key:
            raise RuntimeError("Chưa cấu hình DOITHE_PARTNER_ID hoặc DOITHE_PARTNER_KEY trong .env")

    async def submit_doithe_card(
        self,
        customer_id: int,
        telco: str,
        amount: int,
        serial: str,
        code: str,
    ) -> dict[str, Any]:
        self._ensure_doithe_configured()

        tx_id = generate_payment_tx_id()
        request_id = tx_id
        sign = compute_doithe_sign(self.config.doithe_partner_key, code, serial)

        async with self.db.transaction() as conn:
            await conn.execute(
                """
                INSERT INTO payment_transactions (
                    tx_id, customer_id, provider, method, amount, status,
                    reference_code, telco, card_serial, card_code_masked
                ) VALUES (?, ?, 'doithe', 'card_api', ?, 'pending', ?, ?, ?, ?);
                """,
                (
                    tx_id,
                    customer_id,
                    amount,
                    request_id,
                    telco.upper(),
                    serial,
                    mask_card_code(code),
                ),
            )

        req_body = {
            "partner_id": self.config.doithe_partner_id,
            "command": "charging",
            "telco": telco.upper(),
            "code": code,
            "serial": serial,
            "amount": int(amount),
            "request_id": request_id,
            "sign": sign,
        }

        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
            async with session.post(self.config.doithe_api_url, json=req_body) as resp:
                resp_data = await resp.json(content_type=None)

        p_status = str(resp_data.get("status", ""))
        p_msg = str(resp_data.get("message", ""))
        p_trans_id = str(resp_data.get("trans_id") or "")

        if p_status == "99":
            async with self.db.transaction() as conn:
                await conn.execute(
                    """
                    UPDATE payment_transactions
                    SET status = 'processing',
                        provider_tx_id = ?,
                        provider_status = ?,
                        provider_message = ?,
                        raw_payload = ?,
                        updated_at = datetime('now', 'localtime')
                    WHERE tx_id = ?;
                    """,
                    (p_trans_id, p_status, p_msg, json.dumps(resp_data, ensure_ascii=False), tx_id),
                )
            await self.notifier.notify_payment_pending(
                customer_id=customer_id,
                tx_id=tx_id,
                provider="doithe",
                amount=amount,
                reference_code=request_id,
                detail=f"{telco.upper()} | Serial: {serial}",
            )
            return {"status": "processing", "tx_id": tx_id, "message": p_msg or "Thẻ đang chờ xử lý"}

        if p_status == "1":
            credited = int(resp_data.get("value") or resp_data.get("amount") or amount)
            ok, info = await self._credit_once_in_tx(
                tx_id=tx_id,
                credited_amount=credited,
                provider_tx_id=p_trans_id,
                provider_status=p_status,
                provider_message=p_msg,
                raw_payload=resp_data,
                note=f"Nạp thẻ {telco.upper()} ({tx_id})",
            )
            if ok:
                await self.notifier.notify_payment_result(
                    customer_id=customer_id,
                    tx_id=tx_id,
                    provider="doithe",
                    status="success",
                    amount=amount,
                    credited_amount=credited,
                    balance_after=info["balance_after"],
                )
            return {"status": "success", "tx_id": tx_id, "credited_amount": credited}

        # Failed
        async with self.db.transaction() as conn:
            await conn.execute(
                """
                UPDATE payment_transactions
                SET status = 'failed',
                    provider_tx_id = ?,
                    provider_status = ?,
                    provider_message = ?,
                    raw_payload = ?,
                    updated_at = datetime('now', 'localtime')
                WHERE tx_id = ?;
                """,
                (p_trans_id, p_status, p_msg, json.dumps(resp_data, ensure_ascii=False), tx_id),
            )
        await self.notifier.notify_payment_result(
            customer_id=customer_id,
            tx_id=tx_id,
            provider="doithe",
            status="failed",
            amount=amount,
            credited_amount=0,
            reason=p_msg or f"Mã lỗi {p_status}",
        )
        return {"status": "failed", "tx_id": tx_id, "message": p_msg or f"Mã lỗi {p_status}"}

    async def process_doithe_callback(self, payload: dict[str, Any]) -> dict[str, Any]:
        self._ensure_doithe_configured()

        request_id = str(payload.get("request_id") or "").strip()
        code = str(payload.get("code") or "").strip()
        serial = str(payload.get("serial") or "").strip()
        callback_sign = str(payload.get("callback_sign") or "").strip()
        p_status = str(payload.get("status", ""))
        p_msg = str(payload.get("message", ""))
        p_trans_id = str(payload.get("trans_id") or "")

        expected_sign = compute_doithe_sign(self.config.doithe_partner_key, code, serial)
        if not callback_sign or callback_sign.lower() != expected_sign.lower():
            logger.warning("DOITHE callback invalid sign for request_id=%s", request_id)
            return {"status": "invalid_sign"}

        async with self.db.connect() as conn:
            row = await (
                await conn.execute(
                    "SELECT * FROM payment_transactions WHERE provider = 'doithe' AND reference_code = ?;",
                    (request_id,),
                )
            ).fetchone()
        if not row:
            return {"status": "not_found", "request_id": request_id}

        tx_id = str(row["tx_id"])
        customer_id = int(row["customer_id"])
        declared_amount = int(row["amount"])

        if p_status == "1":
            credited = int(payload.get("value") or payload.get("amount") or declared_amount)
            ok, info = await self._credit_once_in_tx(
                tx_id=tx_id,
                credited_amount=credited,
                provider_tx_id=p_trans_id,
                provider_status=p_status,
                provider_message=p_msg,
                raw_payload=payload,
                note=f"Nạp thẻ {row['telco']} ({tx_id})",
            )
            if ok:
                await self.notifier.notify_payment_result(
                    customer_id=customer_id,
                    tx_id=tx_id,
                    provider="doithe",
                    status="success",
                    amount=declared_amount,
                    credited_amount=credited,
                    balance_after=info["balance_after"],
                )
            return {"status": "success" if ok else "duplicate", "tx_id": tx_id}

        if p_status == "99":
            return {"status": "processing", "tx_id": tx_id}

        async with self.db.transaction() as conn:
            await conn.execute(
                """
                UPDATE payment_transactions
                SET status = 'failed',
                    provider_status = ?,
                    provider_message = ?,
                    raw_payload = ?,
                    updated_at = datetime('now', 'localtime')
                WHERE tx_id = ? AND wallet_credited = 0;
                """,
                (p_status, p_msg, json.dumps(payload, ensure_ascii=False), tx_id),
            )
        await self.notifier.notify_payment_result(
            customer_id=customer_id,
            tx_id=tx_id,
            provider="doithe",
            status="failed",
            amount=declared_amount,
            credited_amount=0,
            reason=p_msg or f"Mã lỗi {p_status}",
        )
        return {"status": "failed", "tx_id": tx_id}
