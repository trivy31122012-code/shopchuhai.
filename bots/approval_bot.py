from __future__ import annotations

from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from database.connection import DatabaseManager
from keyboards.menus import approval_main_menu, deposit_approval_kb, order_approval_kb
from services.shop_service import decide_deposit, decide_order, log_admin_action
from states.flows import ApprovalStates
from utils.formatting import ORDER_STATUS_VI, esc, fmt_vnd

router = Router(name="approval_bot")


async def _render_dashboard(db: DatabaseManager, message: Message, edit: bool = False) -> None:
    conn = await db.connect()
    try:
        new_o = (await (await conn.execute("SELECT COUNT(*) AS c FROM orders WHERE status = 'pending_approval';")).fetchone())["c"]
        dep_p = (await (await conn.execute("SELECT COUNT(*) AS c FROM deposits WHERE status = 'pending_approval';")).fetchone())["c"]
        fr_p = (await (await conn.execute("SELECT COUNT(*) AS c FROM fruit_collection_requests WHERE status = 'pending_approval';")).fetchone())["c"]
    finally:
        await conn.close()

    text = (
        "🔔 <b>CHÚ HẢI | DUYỆT ĐƠN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "📊 <b>TÌNH TRẠNG HỆ THỐNG</b>\n\n"
        f"📦 Đơn mới: <b>{new_o}</b>\n"
        f"⏳ Thu trái chờ duyệt: <b>{fr_p}</b>\n"
        f"💳 Nạp tiền chờ duyệt: <b>{dep_p}</b>\n\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Chọn thao tác:"
    )
    if edit:
        await message.edit_text(text, reply_markup=approval_main_menu())
    else:
        await message.answer(text, reply_markup=approval_main_menu())


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, db: DatabaseManager) -> None:
    await state.clear()
    await _render_dashboard(db, message, edit=False)


@router.callback_query(F.data == "a:home")
async def cb_home(call: CallbackQuery, state: FSMContext, db: DatabaseManager) -> None:
    await state.clear()
    await _render_dashboard(db, call.message, edit=True)
    await call.answer()


APP_ORDER_LABELS = {
    "service_sae": "🥚 CÀY STEAL A EGG",
    "service_bf": "⚔️ CÀY BLOX FRUITS",
    "account": "🛒 BÁN ACC",
}


@router.callback_query(F.data.startswith("a:orders:"))
async def cb_orders(call: CallbackQuery, db: DatabaseManager) -> None:
    parts = call.data.split(":")
    order_type = parts[2] if len(parts) > 2 and parts[2] in APP_ORDER_LABELS else None
    conn = await db.connect()
    try:
        if order_type is None:
            counts = {}
            for key in APP_ORDER_LABELS:
                row = await (await conn.execute(
                    "SELECT COUNT(*) AS c FROM orders WHERE status = 'pending_approval' AND order_type = ?;",
                    (key,),
                )).fetchone()
                counts[key] = row["c"]
        else:
            cur = await conn.execute(
                """
                SELECT o.id, o.order_code, o.order_type, o.total_amount, c.telegram_id AS customer_tg_id
                FROM orders o JOIN customers c ON c.id = o.customer_id
                WHERE o.status = 'pending_approval' AND o.order_type = ? ORDER BY o.id ASC LIMIT 10;
                """,
                (order_type,),
            )
            rows = await cur.fetchall()
    finally:
        await conn.close()

    if order_type is None:
        kb = [
            [InlineKeyboardButton(text=f"🥚 STEAL A EGG ({counts['service_sae']})", callback_data="a:orders:service_sae:0")],
            [InlineKeyboardButton(text=f"⚔️ BLOX FRUITS ({counts['service_bf']})", callback_data="a:orders:service_bf:0")],
            [InlineKeyboardButton(text=f"🛒 BÁN ACC ({counts['account']})", callback_data="a:orders:account:0")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="a:home")],
        ]
        await call.message.edit_text("📦 <b>CHỌN LOẠI ĐƠN CHỜ DUYỆT</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
        await call.answer()
        return

    if not rows:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="a:orders:0")]])
        await call.message.edit_text(f"📦 Không có <b>{APP_ORDER_LABELS[order_type]}</b> chờ duyệt.", reply_markup=kb)
        await call.answer()
        return

    kb = [
        [InlineKeyboardButton(text=f"{r['order_code']} - {fmt_vnd(r['total_amount'])}", callback_data=f"a:ord_info:{r['id']}")]
        for r in rows
    ]
    kb.append([InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="a:orders:0")])
    await call.message.edit_text(f"📦 <b>{APP_ORDER_LABELS[order_type]} CHỜ DUYỆT</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await call.answer()


@router.callback_query(F.data.startswith("a:ord_info:"))
async def cb_ord_info(call: CallbackQuery, db: DatabaseManager) -> None:
    order_id = int(call.data.split(":")[2])
    conn = await db.connect()
    try:
        cur = await conn.execute(
            """
            SELECT o.*, c.telegram_id AS customer_tg_id, c.customer_code, n.note_1, n.note_2, n.note_3, n.internal_note
            FROM orders o
            JOIN customers c ON c.id = o.customer_id
            LEFT JOIN order_notes n ON n.order_id = o.id
            WHERE o.id = ?;
            """,
            (order_id,),
        )
        o = await cur.fetchone()
    finally:
        await conn.close()
    if not o:
        await call.answer("Không tìm thấy đơn.", show_alert=True)
        return

    text = (
        f"🔎 <b>CHI TIẾT ĐƠN {o['order_code']}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"KH: <code>{o['customer_code']}</code> (TG: <code>{o['customer_tg_id']}</code>)\n"
        f"Loại: {o['order_type']} | Trạng thái: <b>{ORDER_STATUS_VI.get(o['status'], o['status'])}</b>\n"
        f"Roblox: <code>{esc(o['roblox_username'] or '-')}</code>\n"
        f"Số tiền: <b>{fmt_vnd(o['total_amount'])}</b>\n"
        f"Ghi chú 1: {esc(o['note_1'])}\n"
        f"Ghi chú 2: {esc(o['note_2'])}\n"
        f"Ghi chú 3: {esc(o['note_3'])}"
    )
    await call.message.edit_text(text, reply_markup=order_approval_kb(order_id, int(o["customer_tg_id"])))
    await call.answer()


@router.callback_query(F.data.startswith("a:ord_ok:"))
async def cb_ord_ok(call: CallbackQuery, db: DatabaseManager, customer_bot: Any) -> None:
    order_id = int(call.data.split(":")[2])
    ok, msg, info = await decide_order(db, order_id, True, call.from_user.id)
    await call.answer(msg, show_alert=not ok)
    if ok and info:
        try:
            await customer_bot.send_message(info["customer_tg_id"], f"✅ Đơn hàng <code>{info['order_code']}</code> đã được Admin duyệt!")
        except Exception:
            pass
        await _render_dashboard(db, call.message, edit=True)


@router.callback_query(F.data.startswith("a:ord_no:"))
async def cb_ord_no(call: CallbackQuery, state: FSMContext) -> None:
    order_id = int(call.data.split(":")[2])
    await state.update_data(reject_order_id=order_id)
    await state.set_state(ApprovalStates.waiting_reject_order_reason)
    await call.message.answer("✍️ Nhập lý do từ chối đơn:")
    await call.answer()


@router.message(ApprovalStates.waiting_reject_order_reason)
async def msg_reject_order(message: Message, state: FSMContext, db: DatabaseManager, customer_bot: Any) -> None:
    data = await state.get_data()
    order_id = int(data["reject_order_id"])
    reason = (message.text or "").strip()
    ok, msg, info = await decide_order(db, order_id, False, message.from_user.id, reason)
    await state.clear()
    await message.answer(f"{'✅' if ok else '❌'} {msg}")
    if ok and info:
        try:
            await customer_bot.send_message(info["customer_tg_id"], f"❌ Đơn <code>{info['order_code']}</code> bị từ chối. Lý do: {esc(reason)}")
        except Exception:
            pass


@router.callback_query(F.data.startswith("a:deposits:"))
async def cb_deposits(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        cur = await conn.execute(
            """
            SELECT d.*, c.telegram_id AS customer_tg_id
            FROM deposits d JOIN customers c ON c.id = d.customer_id
            WHERE d.status = 'pending_approval' ORDER BY d.id ASC LIMIT 10;
            """
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()
    if not rows:
        await call.message.edit_text("💳 Không có yêu cầu nạp tiền chờ duyệt.", reply_markup=approval_main_menu())
        await call.answer()
        return
    d = rows[0]
    text = (
        f"💳 <b>YÊU CẦU NẠP {d['deposit_code']}</b>\n"
        f"Số tiền: <b>{fmt_vnd(d['amount'])}</b>\n"
        f"Nội dung CK: <code>{d['transfer_content']}</code>\n"
        f"KH TG: <code>{d['customer_tg_id']}</code>"
    )
    await call.message.edit_text(text, reply_markup=deposit_approval_kb(int(d["id"]), int(d["customer_tg_id"])))
    await call.answer()


@router.callback_query(F.data.startswith("a:dep_ok:"))
async def cb_dep_ok(call: CallbackQuery, db: DatabaseManager, customer_bot: Any) -> None:
    dep_id = int(call.data.split(":")[2])
    ok, msg, info = await decide_deposit(db, dep_id, True, call.from_user.id)
    await call.answer(msg, show_alert=not ok)
    if ok and info:
        try:
            await customer_bot.send_message(
                info["customer_tg_id"],
                f"✅ Nạp tiền <code>{info['deposit_code']}</code> thành công (+<b>{fmt_vnd(info['amount'])}</b>). Số dư mới: <b>{fmt_vnd(info['balance_after'])}</b>.",
            )
        except Exception:
            pass
        await _render_dashboard(db, call.message, edit=True)


@router.callback_query(F.data.startswith("a:dep_no:"))
async def cb_dep_no(call: CallbackQuery, state: FSMContext) -> None:
    dep_id = int(call.data.split(":")[2])
    await state.update_data(reject_dep_id=dep_id)
    await state.set_state(ApprovalStates.waiting_reject_deposit_reason)
    await call.message.answer("✍️ Nhập lý do từ chối nạp tiền:")
    await call.answer()


@router.message(ApprovalStates.waiting_reject_deposit_reason)
async def msg_reject_dep(message: Message, state: FSMContext, db: DatabaseManager, customer_bot: Any) -> None:
    data = await state.get_data()
    dep_id = int(data["reject_dep_id"])
    reason = (message.text or "").strip()
    ok, msg, info = await decide_deposit(db, dep_id, False, message.from_user.id, reason)
    await state.clear()
    await message.answer(f"{'✅' if ok else '❌'} {msg}")
    if ok and info:
        try:
            await customer_bot.send_message(info["customer_tg_id"], f"❌ Yêu cầu nạp <code>{info['deposit_code']}</code> bị từ chối: {esc(reason)}")
        except Exception:
            pass


@router.callback_query(F.data.startswith("a:fruits:"))
async def cb_fruits(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        cur = await conn.execute(
            """
            SELECT f.*, c.telegram_id AS customer_tg_id
            FROM fruit_collection_requests f JOIN customers c ON c.id = f.customer_id
            WHERE f.status = 'pending_approval' ORDER BY f.id ASC LIMIT 10;
            """
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()
    if not rows:
        await call.message.edit_text("🍇 Không có yêu cầu thu trái chờ duyệt.", reply_markup=approval_main_menu())
        await call.answer()
        return
    f_row = rows[0]
    text = (
        f"🍇 <b>YÊU CẦU THU TRÁI {f_row['request_code']}</b>\n"
        f"Trái: <b>{esc(f_row['fruit_name'])}</b> x{f_row['quantity']}\n"
        f"Giá dự kiến: <b>{fmt_vnd(f_row['total_price'] if 'total_price' in f_row.keys() else 0)}</b>\n"
        f"Roblox: <code>{esc(f_row['roblox_username'])}</code>\n"
        f"Mong muốn: {esc(f_row['preferred_date'])} | {esc(f_row['preferred_slot'])}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ DUYỆT & ĐẶT LỊCH", callback_data=f"a:fr_ok:{f_row['id']}:{f_row['customer_tg_id']}"),
                InlineKeyboardButton(text="❌ TỪ CHỐI", callback_data=f"a:fr_no:{f_row['id']}:{f_row['customer_tg_id']}"),
            ],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="a:home")],
        ]
    )
    await call.message.edit_text(text, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("a:fr_ok:"))
async def cb_fr_ok(call: CallbackQuery, state: FSMContext) -> None:
    _, _, req_id, cust_tg = call.data.split(":")
    await state.update_data(fr_id=int(req_id), fr_cust_tg=int(cust_tg))
    await state.set_state(ApprovalStates.waiting_fruit_schedule_date)
    await call.message.answer("📅 Nhập ngày chốt lịch thu trái (VD: 2026-12-27):")
    await call.answer()


@router.message(ApprovalStates.waiting_fruit_schedule_date)
async def fr_date(message: Message, state: FSMContext) -> None:
    await state.update_data(fr_date=(message.text or "").strip())
    await state.set_state(ApprovalStates.waiting_fruit_schedule_slot)
    await message.answer("⏰ Nhập khung giờ chốt lịch (VD: 20:30 - 21:00):")


@router.message(ApprovalStates.waiting_fruit_schedule_slot)
async def fr_slot(message: Message, state: FSMContext, db: DatabaseManager, customer_bot: Any) -> None:
    slot = (message.text or "").strip()
    data = await state.get_data()
    req_id = int(data["fr_id"])
    cust_tg = int(data["fr_cust_tg"])
    date_str = data["fr_date"]

    async with db.transaction() as conn:
        await conn.execute(
            "UPDATE fruit_collection_requests SET status = 'awaiting_customer_confirm', updated_at = datetime('now', 'localtime') WHERE id = ?;",
            (req_id,),
        )
        await conn.execute(
            """
            INSERT INTO schedules (fruit_request_id, scheduled_date, scheduled_slot, customer_confirmed)
            VALUES (?, ?, ?, 0)
            ON CONFLICT(fruit_request_id) DO UPDATE SET
                scheduled_date = excluded.scheduled_date,
                scheduled_slot = excluded.scheduled_slot,
                updated_at = datetime('now', 'localtime');
            """,
            (req_id, date_str, slot),
        )
        await log_admin_action(conn, "approval_bot", message.from_user.id, "approve_fruit_schedule", "fruit_request", str(req_id), f"{date_str} {slot}")

    await state.clear()
    await message.answer(f"✅ Đã gửi lịch {date_str} ({slot}) cho khách.")
    try:
        await customer_bot.send_message(cust_tg, f"🍇 Lịch thu trái của bạn đã được duyệt: <b>{date_str}</b> | <b>{slot}</b>.")
    except Exception:
        pass


@router.callback_query(F.data.startswith("a:fr_no:"))
async def cb_fr_no(call: CallbackQuery, db: DatabaseManager, customer_bot: Any) -> None:
    _, _, req_id, cust_tg = call.data.split(":")
    async with db.transaction() as conn:
        await conn.execute("UPDATE fruit_collection_requests SET status = 'rejected', updated_at = datetime('now', 'localtime') WHERE id = ?;", (int(req_id),))
    try:
        await customer_bot.send_message(int(cust_tg), "❌ Yêu cầu thu trái của bạn đã bị từ chối.")
    except Exception:
        pass
    await call.answer("Đã từ chối.")
    await _render_dashboard(db, call.message, edit=True)


@router.callback_query(F.data.startswith("a:msg:"))
async def cb_msg_start(call: CallbackQuery, state: FSMContext) -> None:
    target_tg = int(call.data.split(":")[2])
    await state.update_data(reply_tg=target_tg)
    await state.set_state(ApprovalStates.waiting_reply_customer_text)
    await call.message.answer(f"💬 Nhập tin nhắn gửi tới khách TG <code>{target_tg}</code>:")
    await call.answer()


@router.message(ApprovalStates.waiting_reply_customer_text)
async def msg_send_customer(message: Message, state: FSMContext, customer_bot: Any) -> None:
    data = await state.get_data()
    target_tg = int(data["reply_tg"])
    text = (message.text or "").strip()
    await state.clear()
    try:
        await customer_bot.send_message(target_tg, f"📩 <b>Tin nhắn từ CHÚ HẢI ROBLOX:</b>\n{esc(text)}")
        await message.answer("✅ Đã gửi tin nhắn cho khách.")
    except Exception as exc:
        await message.answer(f"❌ Không gửi được: {esc(str(exc))}")


@router.callback_query(F.data.startswith("a:logs:"))
async def cb_logs(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        cur = await conn.execute("SELECT action, target_code, detail, created_at FROM admin_logs ORDER BY id DESC LIMIT 10;")
        rows = await cur.fetchall()
    finally:
        await conn.close()
    lines = ["📋 <b>LỊCH SỬ DUYỆT GẦN ĐÂY</b>", "━━━━━━━━━━━━━━━━━━"]
    for r in rows:
        lines.append(f"• {r['action']} | <code>{esc(r['target_code'])}</code> | {r['created_at']}")
    await call.message.edit_text("\n".join(lines), reply_markup=approval_main_menu())
    await call.answer()
