from __future__ import annotations

import logging
from typing import Any

from database.connection import DatabaseManager
from utils.formatting import esc, fmt_vnd

logger = logging.getLogger("notification_service")


class NotificationService:
    """Broadcasts payment events across Customer, Approval, and Management bots."""

    def __init__(
        self,
        db: DatabaseManager,
        customer_bot: Any,
        approval_bot: Any,
        management_bot: Any,
        super_admin_ids: set[int] | None = None,
    ) -> None:
        self.db = db
        self.customer_bot = customer_bot
        self.approval_bot = approval_bot
        self.management_bot = management_bot
        self.super_admin_ids = super_admin_ids or set()

    async def _get_staff_tg_ids(self, roles: tuple[str, ...]) -> list[int]:
        placeholders = ",".join("?" for _ in roles)
        async with self.db.connect() as conn:
            rows = await (
                await conn.execute(
                    f"SELECT telegram_id FROM staff WHERE is_active = 1 AND role IN ({placeholders});",
                    roles,
                )
            ).fetchall()
        ids = {int(r["telegram_id"]) for r in rows}
        ids.update(self.super_admin_ids)
        return sorted(ids)

    async def _get_customer_tg_id(self, customer_id: int) -> int | None:
        async with self.db.connect() as conn:
            row = await (
                await conn.execute("SELECT telegram_id FROM customers WHERE id = ?;", (customer_id,))
            ).fetchone()
        return int(row["telegram_id"]) if row else None

    async def notify_payment_pending(
        self,
        *,
        customer_id: int,
        tx_id: str,
        provider: str,
        amount: int,
        reference_code: str,
        detail: str = "",
    ) -> None:
        """Notify Approval Bot when a new payment transaction needs tracking/review."""
        msg = (
            f"🔔 <b>GIAO DỊCH MỚI [{esc(provider.upper())}]</b>\n"
            f"Mã GD: <code>{esc(tx_id)}</code>\n"
            f"Tham chiếu: <code>{esc(reference_code)}</code>\n"
            f"Số tiền: <b>{fmt_vnd(amount)}</b>\n"
            f"Trạng thái: <i>Đang chờ xác thực</i>"
        )
        if detail:
            msg += f"\nChi tiết: {esc(detail)}"

        for tg_id in await self._get_staff_tg_ids(("super_admin", "manager", "order_staff")):
            try:
                await self.approval_bot.send_message(tg_id, msg)
            except Exception as exc:
                logger.warning("Failed to notify approval_bot(%s): %s", tg_id, exc)

    async def notify_payment_result(
        self,
        *,
        customer_id: int,
        tx_id: str,
        provider: str,
        status: str,
        amount: int,
        credited_amount: int = 0,
        balance_after: int | None = None,
        reason: str = "",
    ) -> None:
        """Sync final/updated payment result to Customer, Approval, and Management bots."""
        provider_label = "SEPAY (Ngân hàng)" if provider == "sepay" else "DOITHE.VN (Thẻ cào)"

        # 1. Customer Bot
        cust_tg = await self._get_customer_tg_id(customer_id)
        if cust_tg:
            if status == "success":
                c_msg = (
                    f"✅ <b>NẠP TIỀN THÀNH CÔNG</b>\n"
                    f"Cổng: {esc(provider_label)}\n"
                    f"Mã GD: <code>{esc(tx_id)}</code>\n"
                    f"Cộng ví: +<b>{fmt_vnd(credited_amount)}</b>"
                )
                if balance_after is not None:
                    c_msg += f"\nSố dư mới: <b>{fmt_vnd(balance_after)}</b>"
            elif status == "mismatch":
                c_msg = (
                    f"⚠️ <b>GIAO DỊCH LỆCH SỐ TIỀN</b>\n"
                    f"Mã GD: <code>{esc(tx_id)}</code>\n"
                    f"Hệ thống đã ghi nhận và chuyển nhân viên đối soát."
                )
            else:
                c_msg = (
                    f"❌ <b>NẠP TIỀN THẤT BẠI</b>\n"
                    f"Cổng: {esc(provider_label)}\n"
                    f"Mã GD: <code>{esc(tx_id)}</code>\n"
                    f"Lý do: {esc(reason or 'Nhà cung cấp từ chối')}"
                )
            try:
                await self.customer_bot.send_message(cust_tg, c_msg)
            except Exception as exc:
                logger.warning("Failed to notify customer_bot(%s): %s", cust_tg, exc)

        # 2. Approval Bot
        a_msg = (
            f"📌 <b>CẬP NHẬT GD [{esc(provider.upper())}]</b>\n"
            f"Mã GD: <code>{esc(tx_id)}</code> | Trạng thái: <b>{esc(status.upper())}</b>\n"
            f"Khai báo: {fmt_vnd(amount)} | Thực nhận: <b>{fmt_vnd(credited_amount)}</b>"
        )
        if reason:
            a_msg += f"\nGhi chú: {esc(reason)}"
        for tg_id in await self._get_staff_tg_ids(("super_admin", "manager", "order_staff")):
            try:
                await self.approval_bot.send_message(tg_id, a_msg)
            except Exception as exc:
                logger.warning("Failed to notify approval_bot(%s): %s", tg_id, exc)

        # 3. Management Bot (reconciliation & stats)
        m_msg = (
            f"📊 <b>ĐỐI SOÁT THANH TOÁN [{esc(provider.upper())}]</b>\n"
            f"Mã GD: <code>{esc(tx_id)}</code> | KH #{customer_id}\n"
            f"Trạng thái: <b>{esc(status.upper())}</b> | Cộng ví: <b>{fmt_vnd(credited_amount)}</b>"
        )
        for tg_id in await self._get_staff_tg_ids(("super_admin", "manager")):
            try:
                await self.management_bot.send_message(tg_id, m_msg)
            except Exception as exc:
                logger.warning("Failed to notify management_bot(%s): %s", tg_id, exc)
