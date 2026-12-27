from __future__ import annotations

import secrets
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import aiosqlite
from config import BotConfig
from database.connection import DatabaseManager


async def log_admin_action(
    conn: aiosqlite.Connection,
    bot_source: str,
    staff_telegram_id: int,
    action: str,
    target_type: str,
    target_code: str | None = None,
    detail: str | None = None,
) -> None:
    await conn.execute(
        """
        INSERT INTO admin_logs (bot_source, staff_telegram_id, action, target_type, target_code, detail)
        VALUES (?, ?, ?, ?, ?, ?);
        """,
        (bot_source, staff_telegram_id, action, target_type, target_code, detail),
    )


async def ensure_customer(
    db: DatabaseManager,
    telegram_id: int,
    username: str | None,
    full_name: str,
) -> dict[str, Any]:
    async with db.transaction() as conn:
        cur = await conn.execute(
            "SELECT * FROM customers WHERE telegram_id = ?;",
            (telegram_id,),
        )
        row = await cur.fetchone()
        if not row:
            code = f"KH{telegram_id}"
            await conn.execute(
                """
                INSERT INTO customers (telegram_id, customer_code, username, full_name)
                VALUES (?, ?, ?, ?);
                """,
                (telegram_id, code, username, full_name or f"Khách #{telegram_id}"),
            )
            cur = await conn.execute("SELECT * FROM customers WHERE telegram_id = ?;", (telegram_id,))
            row = await cur.fetchone()
            await conn.execute(
                "INSERT OR IGNORE INTO wallets (customer_id, balance) VALUES (?, 0);",
                (row["id"],),
            )
        else:
            await conn.execute(
                """
                UPDATE customers
                SET username = ?, full_name = ?, updated_at = datetime('now', 'localtime')
                WHERE id = ?;
                """,
                (username, full_name or row["full_name"], row["id"]),
            )
            await conn.execute(
                "INSERT OR IGNORE INTO wallets (customer_id, balance) VALUES (?, 0);",
                (row["id"],),
            )

        cur_w = await conn.execute("SELECT * FROM wallets WHERE customer_id = ?;", (row["id"],))
        wallet = await cur_w.fetchone()
        return {
            "id": row["id"],
            "telegram_id": row["telegram_id"],
            "customer_code": row["customer_code"],
            "username": row["username"],
            "full_name": row["full_name"],
            "is_blocked": bool(row["is_blocked"]),
            "block_reason": row["block_reason"],
            "balance": int(wallet["balance"]) if wallet else 0,
        }


async def create_captcha(
    db: DatabaseManager,
    telegram_id: int,
    purpose: str,
    ttl_seconds: int,
    max_attempts: int,
) -> dict[str, Any]:
    challenges = [
        ("2 + 5 bằng mấy?", ["5", "7", "8", "9"], "7"),
        ("12 - 4 bằng mấy?", ["6", "7", "8", "10"], "8"),
        ("3 x 4 bằng mấy?", ["7", "10", "12", "14"], "12"),
        ("Trái Ác Quỷ nào hệ Logia nổi tiếng ở Blox Fruits?", ["Magma", "Spin", "Rocket", "Chop"], "Magma"),
        ("Sea 1 trong Blox Fruits còn gọi là gì?", ["Old World", "New World", "Third Sea", "Void Sea"], "Old World"),
    ]
    question, options, correct = secrets.choice(challenges)
    token = secrets.token_hex(8)
    expires_at = (datetime.now() + timedelta(seconds=ttl_seconds)).strftime("%Y-%m-%d %H:%M:%S")

    async with db.transaction() as conn:
        await conn.execute(
            """
            INSERT INTO captcha_sessions (
                session_token, telegram_id, purpose, question, correct_option, max_attempts, expires_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            (token, telegram_id, purpose, question, correct, max_attempts, expires_at),
        )
    return {"token": token, "question": question, "options": options}


async def verify_captcha(
    db: DatabaseManager,
    telegram_id: int,
    token: str,
    choice: str,
) -> tuple[bool, str]:
    async with db.transaction() as conn:
        cur = await conn.execute(
            "SELECT * FROM captcha_sessions WHERE session_token = ? AND telegram_id = ?;",
            (token, telegram_id),
        )
        row = await cur.fetchone()
        if not row:
            return False, "Phiên CAPTCHA không hợp lệ."
        if row["used_at"] is not None:
            return False, "Phiên CAPTCHA đã được sử dụng."
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        if now_str > row["expires_at"]:
            return False, "Phiên CAPTCHA đã hết hạn. Vui lòng thử lại."
        if row["attempts"] >= row["max_attempts"]:
            return False, "Bạn đã vượt quá số lần thử CAPTCHA."

        new_attempts = row["attempts"] + 1
        if choice != row["correct_option"]:
            await conn.execute(
                "UPDATE captcha_sessions SET attempts = ? WHERE id = ?;",
                (new_attempts, row["id"]),
            )
            remain = max(0, row["max_attempts"] - new_attempts)
            return False, f"Sai đáp án CAPTCHA. Còn {remain} lần thử."

        await conn.execute(
            "UPDATE captcha_sessions SET attempts = ?, used_at = datetime('now', 'localtime') WHERE id = ?;",
            (new_attempts, row["id"]),
        )
        return True, "Xác minh CAPTCHA thành công."


async def next_code(conn: aiosqlite.Connection, prefix: str, table: str, col: str) -> str:
    cur = await conn.execute(f"SELECT MAX(id) AS max_id FROM {table};")
    row = await cur.fetchone()
    num = int(row["max_id"] or 0) + 1
    return f"{prefix}-{num:04d}"


async def create_service_order(
    db: DatabaseManager,
    customer_id: int,
    order_type: str,
    product: dict[str, Any],
    roblox_username: str,
    note_1: str,
    note_2: str,
    note_3: str,
    created_by_staff_id: int | None = None,
) -> dict[str, Any]:
    price = int(product["price"])
    async with db.transaction() as conn:
        cur_w = await conn.execute("SELECT balance, total_spent FROM wallets WHERE customer_id = ?;", (customer_id,))
        wallet = await cur_w.fetchone()
        balance = int(wallet["balance"]) if wallet else 0
        if balance < price:
            raise ValueError("Số dư ví không đủ để đặt đơn.")

        new_balance = balance - price
        await conn.execute(
            """
            UPDATE wallets
            SET balance = ?, total_spent = total_spent + ?, version = version + 1, updated_at = datetime('now', 'localtime')
            WHERE customer_id = ?;
            """,
            (new_balance, price, customer_id),
        )

        order_code = await next_code(conn, "CHH-CAY", "orders", "order_code")
        await conn.execute(
            """
            INSERT INTO orders (
                order_code, order_type, customer_id, roblox_username, total_amount,
                payment_method, status, progress_text, created_by_staff_id
            ) VALUES (?, ?, ?, ?, ?, 'wallet', 'pending_approval', 'Chờ Admin duyệt', ?);
            """,
            (order_code, order_type, customer_id, roblox_username, price, created_by_staff_id),
        )
        cur_o = await conn.execute("SELECT id FROM orders WHERE order_code = ?;", (order_code,))
        order_id = (await cur_o.fetchone())["id"]

        await conn.execute(
            """
            INSERT INTO order_items (order_id, product_id, item_name, quantity, unit_price)
            VALUES (?, ?, ?, 1, ?);
            """,
            (order_id, product["id"], product["name"], price),
        )
        await conn.execute(
            """
            INSERT INTO order_notes (order_id, note_1, note_2, note_3)
            VALUES (?, ?, ?, ?);
            """,
            (order_id, note_1, note_2, note_3),
        )

        tx_code = f"TX{secrets.token_hex(4).upper()}"
        await conn.execute(
            """
            INSERT INTO transactions (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note)
            VALUES (?, ?, 'order_hold', ?, ?, ?, ?, ?);
            """,
            (tx_code, customer_id, -price, balance, new_balance, order_code, f"Tạm giữ tiền đơn {order_code}"),
        )

        return {"id": order_id, "order_code": order_code, "total_amount": price}


async def create_account_order(
    db: DatabaseManager,
    customer_id: int,
    account_id: int,
) -> dict[str, Any]:
    async with db.transaction() as conn:
        cur_a = await conn.execute("SELECT * FROM accounts WHERE id = ?;", (account_id,))
        acc = await cur_a.fetchone()
        if not acc or acc["status"] != "available":
            raise ValueError("Tài khoản không còn trống hoặc đã được khách khác giữ.")

        price = int(acc["price"])
        cur_w = await conn.execute("SELECT balance FROM wallets WHERE customer_id = ?;", (customer_id,))
        wallet = await cur_w.fetchone()
        balance = int(wallet["balance"]) if wallet else 0
        if balance < price:
            raise ValueError("Số dư ví không đủ để mua tài khoản này.")

        updated = await conn.execute(
            """
            UPDATE accounts
            SET status = 'reserved', reserved_by_customer_id = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'available';
            """,
            (customer_id, account_id),
        )
        if updated.rowcount != 1:
            raise ValueError("Tài khoản vừa được khách khác đặt mua.")

        new_balance = balance - price
        await conn.execute(
            """
            UPDATE wallets
            SET balance = ?, total_spent = total_spent + ?, version = version + 1, updated_at = datetime('now', 'localtime')
            WHERE customer_id = ?;
            """,
            (new_balance, price, customer_id),
        )

        order_code = await next_code(conn, "CHH-ACC", "orders", "order_code")
        await conn.execute(
            """
            INSERT INTO orders (
                order_code, order_type, customer_id, account_id, total_amount,
                payment_method, status, progress_text
            ) VALUES (?, 'account', ?, ?, ?, 'wallet', 'pending_approval', 'Đang giữ kho - chờ duyệt');
            """,
            (order_code, customer_id, account_id, price),
        )
        cur_o = await conn.execute("SELECT id FROM orders WHERE order_code = ?;", (order_code,))
        order_id = (await cur_o.fetchone())["id"]

        await conn.execute(
            "INSERT INTO order_items (order_id, item_name, quantity, unit_price) VALUES (?, ?, 1, ?);",
            (order_id, f"Acc {acc['account_code']} - {acc['title']}", price),
        )
        await conn.execute("INSERT INTO order_notes (order_id) VALUES (?);", (order_id,))

        tx_code = f"TX{secrets.token_hex(4).upper()}"
        await conn.execute(
            """
            INSERT INTO transactions (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note)
            VALUES (?, ?, 'order_hold', ?, ?, ?, ?, ?);
            """,
            (tx_code, customer_id, -price, balance, new_balance, order_code, f"Giữ tiền mua acc {acc['account_code']}"),
        )

        return {"id": order_id, "order_code": order_code, "account_code": acc["account_code"], "total_amount": price}


async def create_fruit_request(
    db: DatabaseManager,
    customer_id: int,
    fruit_name: str,
    quantity: int,
    roblox_username: str,
    preferred_date: str,
    preferred_slot: str,
    customer_note: str,
) -> dict[str, Any]:
    async with db.transaction() as conn:
        req_code = await next_code(conn, "CHH-THU", "fruit_collection_requests", "request_code")
        await conn.execute(
            """
            INSERT INTO fruit_collection_requests (
                request_code, customer_id, fruit_name, quantity, roblox_username,
                preferred_date, preferred_slot, customer_note, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending_approval');
            """,
            (req_code, customer_id, fruit_name, quantity, roblox_username, preferred_date, preferred_slot, customer_note),
        )
        cur = await conn.execute("SELECT id FROM fruit_collection_requests WHERE request_code = ?;", (req_code,))
        req_id = (await cur.fetchone())["id"]
        return {"id": req_id, "request_code": req_code}


async def create_deposit_request(
    db: DatabaseManager,
    config: BotConfig,
    customer_id: int,
    amount: int,
) -> dict[str, Any]:
    async with db.transaction() as conn:
        dep_code = await next_code(conn, "CHH-NAP", "deposits", "deposit_code")
        suffix = secrets.token_hex(3).upper()
        content = f"{config.deposit_prefix}{customer_id}{suffix}"
        await conn.execute(
            """
            INSERT INTO deposits (deposit_code, customer_id, amount, transfer_content, status)
            VALUES (?, ?, ?, ?, 'pending_approval');
            """,
            (dep_code, customer_id, amount, content),
        )
        qr_url = ""
        if config.bank_account:
            qr_url = (
                f"https://img.vietqr.io/image/{quote(config.bank_code)}-{quote(config.bank_account)}-compact2.png"
                f"?amount={amount}&addInfo={quote(content)}&accountName={quote(config.bank_account_name)}"
            )
        return {"deposit_code": dep_code, "amount": amount, "transfer_content": content, "qr_url": qr_url}


async def decide_deposit(
    db: DatabaseManager,
    deposit_id: int,
    approve: bool,
    staff_telegram_id: int,
    reason: str = "",
) -> tuple[bool, str, dict[str, Any] | None]:
    async with db.transaction() as conn:
        cur = await conn.execute(
            """
            SELECT d.*, c.telegram_id AS customer_tg_id
            FROM deposits d
            JOIN customers c ON c.id = d.customer_id
            WHERE d.id = ?;
            """,
            (deposit_id,),
        )
        dep = await cur.fetchone()
        if not dep:
            return False, "Không tìm thấy yêu cầu nạp.", None
        if dep["status"] != "pending_approval":
            return False, f"Yêu cầu {dep['deposit_code']} đã được xử lý trước đó.", None

        cur_s = await conn.execute("SELECT id FROM staff WHERE telegram_id = ?;", (staff_telegram_id,))
        staff_row = await cur_s.fetchone()
        staff_id = staff_row["id"] if staff_row else None

        if not approve:
            await conn.execute(
                """
                UPDATE deposits
                SET status = 'rejected', reviewed_by_staff_id = ?, review_reason = ?, reviewed_at = datetime('now', 'localtime')
                WHERE id = ? AND status = 'pending_approval';
                """,
                (staff_id, reason or "Từ chối bởi Admin", deposit_id),
            )
            await log_admin_action(conn, "approval_bot", staff_telegram_id, "reject_deposit", "deposit", dep["deposit_code"], reason)
            return True, "Đã từ chối yêu cầu nạp.", dict(dep)

        upd = await conn.execute(
            """
            UPDATE deposits
            SET status = 'approved', reviewed_by_staff_id = ?, reviewed_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'pending_approval';
            """,
            (staff_id, deposit_id),
        )
        if upd.rowcount != 1:
            return False, "Yêu cầu nạp vừa được duyệt bởi người khác.", None

        cur_w = await conn.execute("SELECT balance FROM wallets WHERE customer_id = ?;", (dep["customer_id"],))
        w = await cur_w.fetchone()
        before = int(w["balance"]) if w else 0
        amt = int(dep["amount"])
        after = before + amt

        await conn.execute(
            """
            UPDATE wallets
            SET balance = ?, total_deposited = total_deposited + ?, version = version + 1, updated_at = datetime('now', 'localtime')
            WHERE customer_id = ?;
            """,
            (after, amt, dep["customer_id"]),
        )
        tx_code = f"TX{secrets.token_hex(4).upper()}"
        await conn.execute(
            """
            INSERT INTO transactions (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note)
            VALUES (?, ?, 'deposit', ?, ?, ?, ?, ?);
            """,
            (tx_code, dep["customer_id"], amt, before, after, dep["deposit_code"], f"Nạp tiền {dep['deposit_code']}"),
        )
        await log_admin_action(conn, "approval_bot", staff_telegram_id, "approve_deposit", "deposit", dep["deposit_code"], f"+{amt}đ")
        return True, "Đã duyệt nạp và cộng ví thành công.", {**dict(dep), "balance_after": after}


async def decide_order(
    db: DatabaseManager,
    order_id: int,
    approve: bool,
    staff_telegram_id: int,
    reason: str = "",
) -> tuple[bool, str, dict[str, Any] | None]:
    async with db.transaction() as conn:
        cur = await conn.execute(
            """
            SELECT o.*, c.telegram_id AS customer_tg_id
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            WHERE o.id = ?;
            """,
            (order_id,),
        )
        order = await cur.fetchone()
        if not order:
            return False, "Không tìm thấy đơn hàng.", None
        if order["status"] != "pending_approval":
            return False, f"Đơn {order['order_code']} đã được xử lý trước đó.", None

        cur_s = await conn.execute("SELECT id FROM staff WHERE telegram_id = ?;", (staff_telegram_id,))
        staff_row = await cur_s.fetchone()
        staff_id = staff_row["id"] if staff_row else None

        if approve:
            upd = await conn.execute(
                """
                UPDATE orders
                SET status = 'approved', progress_text = 'Đã duyệt - chờ xử lý',
                    approved_by_staff_id = ?, approved_at = datetime('now', 'localtime'),
                    updated_at = datetime('now', 'localtime')
                WHERE id = ? AND status = 'pending_approval';
                """,
                (staff_id, order_id),
            )
            if upd.rowcount != 1:
                return False, "Đơn vừa được duyệt bởi người khác.", None
            if order["order_type"] == "account" and order["account_id"]:
                await conn.execute(
                    "UPDATE accounts SET status = 'sold', sold_to_customer_id = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;",
                    (order["customer_id"], order["account_id"]),
                )
            await log_admin_action(conn, "approval_bot", staff_telegram_id, "approve_order", "order", order["order_code"], None)
            return True, "Đã duyệt đơn hàng.", {**dict(order), "new_status": "approved"}

        # Reject -> refund wallet if paid via wallet
        upd = await conn.execute(
            """
            UPDATE orders
            SET status = 'rejected', progress_text = ?, updated_at = datetime('now', 'localtime')
            WHERE id = ? AND status = 'pending_approval';
            """,
            (f"Từ chối: {reason or 'Không đạt yêu cầu'}", order_id),
        )
        if upd.rowcount != 1:
            return False, "Đơn vừa được xử lý bởi người khác.", None

        if order["order_type"] == "account" and order["account_id"]:
            await conn.execute(
                """
                UPDATE accounts
                SET status = 'available', reserved_by_customer_id = NULL, updated_at = datetime('now', 'localtime')
                WHERE id = ? AND status = 'reserved';
                """,
                (order["account_id"],),
            )

        refund_amt = int(order["total_amount"])
        if order["payment_method"] == "wallet" and refund_amt > 0:
            cur_w = await conn.execute("SELECT balance FROM wallets WHERE customer_id = ?;", (order["customer_id"],))
            w = await cur_w.fetchone()
            before = int(w["balance"]) if w else 0
            after = before + refund_amt
            await conn.execute(
                "UPDATE wallets SET balance = ?, version = version + 1, updated_at = datetime('now', 'localtime') WHERE customer_id = ?;",
                (after, order["customer_id"]),
            )
            tx_code = f"TX{secrets.token_hex(4).upper()}"
            await conn.execute(
                """
                INSERT INTO transactions (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note)
                VALUES (?, ?, 'order_refund', ?, ?, ?, ?, ?);
                """,
                (tx_code, order["customer_id"], refund_amt, before, after, order["order_code"], f"Hoàn tiền đơn từ chối {order['order_code']}"),
            )

        await log_admin_action(conn, "approval_bot", staff_telegram_id, "reject_order", "order", order["order_code"], reason)
        return True, "Đã từ chối đơn và hoàn tiền (nếu có).", {**dict(order), "new_status": "rejected"}
