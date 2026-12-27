from __future__ import annotations

import secrets
from typing import Any

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from database.connection import DatabaseManager
from keyboards.menus import management_main_menu
from services.rbac import StaffRole, has_permission
from services.shop_service import log_admin_action, next_code
from states.flows import ManagementStates
from utils.formatting import ORDER_STATUS_VI, ROLE_VI, esc, fmt_vnd

router = Router(name="management_bot")


async def _render_dashboard(db: DatabaseManager, message: Message, edit: bool = False) -> None:
    conn = await db.connect()
    try:
        customers = (await (await conn.execute("SELECT COUNT(*) AS c FROM customers;")).fetchone())["c"]
        orders = (await (await conn.execute("SELECT COUNT(*) AS c FROM orders;")).fetchone())["c"]
        processing = (await (await conn.execute("SELECT COUNT(*) AS c FROM orders WHERE status IN ('approved','processing');")).fetchone())["c"]
        completed = (await (await conn.execute("SELECT COUNT(*) AS c FROM orders WHERE status = 'completed';")).fetchone())["c"]
        revenue = (await (await conn.execute("SELECT COALESCE(SUM(total_amount),0) AS s FROM orders WHERE status IN ('approved','processing','completed');")).fetchone())["s"]
    finally:
        await conn.close()

    text = (
        "🛠 <b>CHÚ HẢI | QUẢN LÝ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "📊 <b>TỔNG QUAN</b>\n\n"
        f"👥 Khách hàng: <b>{customers}</b>\n"
        f"📦 Tổng đơn: <b>{orders}</b>\n"
        f"⏳ Đang xử lý: <b>{processing}</b>\n"
        f"✅ Hoàn thành: <b>{completed}</b>\n"
        f"💰 Doanh thu: <b>{fmt_vnd(revenue)}</b>\n\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    if edit:
        await message.edit_text(text, reply_markup=management_main_menu())
    else:
        await message.answer(text, reply_markup=management_main_menu())


@router.message(Command("start"))
async def cmd_start(message: Message, state: FSMContext, db: DatabaseManager) -> None:
    await state.clear()
    await _render_dashboard(db, message, edit=False)


@router.callback_query(F.data == "m:home")
async def cb_home(call: CallbackQuery, state: FSMContext, db: DatabaseManager) -> None:
    await state.clear()
    await _render_dashboard(db, call.message, edit=True)
    await call.answer()


ORDER_TYPE_LABELS = {
    "service_sae": "🥚 ĐƠN CÀY STEAL A EGG",
    "service_bf": "⚔️ ĐƠN CÀY BLOX FRUITS",
    "account": "🛒 ĐƠN BÁN ACC",
}


@router.callback_query(F.data.startswith("m:orders:"))
async def cb_orders(call: CallbackQuery, db: DatabaseManager) -> None:
    parts = call.data.split(":")
    order_type = parts[2] if len(parts) > 2 and parts[2] in ORDER_TYPE_LABELS else "service_bf"
    conn = await db.connect()
    try:
        cur = await conn.execute(
            "SELECT id, order_code, status, progress_text, total_amount FROM orders WHERE order_type = ? ORDER BY id DESC LIMIT 10;",
            (order_type,),
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()
    kb = [
        [InlineKeyboardButton(text=f"{r['order_code']} ({ORDER_STATUS_VI.get(r['status'], r['status'])})", callback_data=f"m:ord_act:{r['id']}:{order_type}")]
        for r in rows
    ]
    kb.append([InlineKeyboardButton(text="➕ TẠO ĐƠN THỦ CÔNG", callback_data=f"m:ord_new:{order_type}")])
    kb.append([InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="m:home")])
    title = ORDER_TYPE_LABELS[order_type]
    lines = [f"<b>{title}</b>", "━━━━━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("Chưa có đơn thuộc mục này.")
    await call.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await call.answer()


@router.callback_query(F.data.startswith("m:ord_new:"))
async def cb_ord_new(call: CallbackQuery, state: FSMContext, staff_role: StaffRole) -> None:
    if not has_permission(staff_role, "manage_orders"):
        await call.answer("⛔ Không có quyền tạo đơn.", show_alert=True)
        return
    order_type = call.data.split(":")[2]
    if order_type not in ORDER_TYPE_LABELS:
        order_type = "service_bf"
    await state.update_data(manual_order_type=order_type)
    await state.set_state(ManagementStates.waiting_manual_order_data)
    await call.message.answer(
        f"➕ Tạo <b>{ORDER_TYPE_LABELS[order_type]}</b> (không cần ID khách):\n"
        "<code>ten_goi | gia_vnd | roblox_username</code>"
    )
    await call.answer()


@router.message(ManagementStates.waiting_manual_order_data)
async def msg_ord_new(message: Message, state: FSMContext, db: DatabaseManager) -> None:
    parts = [p.strip() for p in (message.text or "").split("|")]
    if len(parts) != 3 or not parts[1].isdigit():
        await message.answer("⚠️ Sai cú pháp. Ví dụ: <code>Cày Level | 50000 | Player1</code>")
        return
    data = await state.get_data()
    order_type = data.get("manual_order_type", "service_bf")
    if order_type not in ORDER_TYPE_LABELS:
        order_type = "service_bf"
    name, price, rbx = parts[0], int(parts[1]), parts[2]
    walkin_tg = message.from_user.id
    prefix = "CHH-ACC" if order_type == "account" else "CHH-CAY"
    async with db.transaction() as conn:
        cur = await conn.execute("SELECT id FROM customers WHERE telegram_id = ?;", (walkin_tg,))
        cust = await cur.fetchone()
        if not cust:
            await conn.execute("INSERT INTO customers (telegram_id, customer_code, full_name) VALUES (?, ?, ?);", (walkin_tg, f"KH{walkin_tg}", f"KH #{walkin_tg}"))
            cust = await (await conn.execute("SELECT id FROM customers WHERE telegram_id = ?;", (walkin_tg,))).fetchone()
            await conn.execute("INSERT OR IGNORE INTO wallets (customer_id, balance) VALUES (?, 0);", (cust["id"],))
        code = await next_code(conn, prefix, "orders", "order_code")
        await conn.execute(
            """
            INSERT INTO orders (order_code, order_type, customer_id, roblox_username, total_amount, payment_method, status, progress_text)
            VALUES (?, ?, ?, ?, ?, 'manual', 'processing', 'Tạo thủ công - đang xử lý');
            """,
            (code, order_type, cust["id"], rbx, price),
        )
        await conn.execute(
            "INSERT INTO order_notes (order_id, note_1) VALUES ((SELECT id FROM orders WHERE order_code = ?), ?);",
            (code, f"Gói thủ công: {name}"),
        )
        await log_admin_action(conn, "management_bot", message.from_user.id, "create_manual_order", "order", code, f"{order_type}: {name} - {price}")
    await state.clear()
    await message.answer(f"✅ Đã tạo {ORDER_TYPE_LABELS[order_type]} <code>{code}</code> ({esc(name)} - {fmt_vnd(price)}).")


@router.callback_query(F.data.startswith("m:ord_act:"))
async def cb_ord_act(call: CallbackQuery) -> None:
    parts = call.data.split(":")
    oid = int(parts[2])
    order_type = parts[3] if len(parts) > 3 and parts[3] in ORDER_TYPE_LABELS else "service_bf"
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✏️ CẬP NHẬT TIẾN ĐỘ", callback_data=f"m:ord_prog:{oid}")],
            [InlineKeyboardButton(text="✅ HOÀN THÀNH", callback_data=f"m:ord_done:{oid}")],
            [InlineKeyboardButton(text="🗑 HỦY ĐƠN", callback_data=f"m:ord_cancel:{oid}")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data=f"m:orders:{order_type}:0")],
        ]
    )
    await call.message.edit_text(f"⚙️ Thao tác cho đơn ID #{oid} ({ORDER_TYPE_LABELS[order_type]}):", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("m:ord_prog:"))
async def cb_ord_prog(call: CallbackQuery, state: FSMContext) -> None:
    oid = int(call.data.split(":")[2])
    await state.update_data(prog_order_id=oid)
    await state.set_state(ManagementStates.waiting_order_progress)
    await call.message.answer("✍️ Nhập nội dung tiến độ mới:")
    await call.answer()


@router.message(ManagementStates.waiting_order_progress)
async def msg_ord_prog(message: Message, state: FSMContext, db: DatabaseManager, customer_bot: Any) -> None:
    data = await state.get_data()
    oid = int(data["prog_order_id"])
    prog = (message.text or "").strip()
    async with db.transaction() as conn:
        await conn.execute("UPDATE orders SET status = 'processing', progress_text = ?, updated_at = datetime('now', 'localtime') WHERE id = ?;", (prog, oid))
        row = await (await conn.execute("SELECT o.order_code, c.telegram_id FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.id = ?;", (oid,))).fetchone()
        if row:
            await log_admin_action(conn, "management_bot", message.from_user.id, "update_progress", "order", row["order_code"], prog)
    await state.clear()
    await message.answer("✅ Đã cập nhật tiến độ.")
    if row:
        try:
            await customer_bot.send_message(row["telegram_id"], f"🔄 Đơn <code>{row['order_code']}</code> cập nhật tiến độ: <b>{esc(prog)}</b>")
        except Exception:
            pass


@router.callback_query(F.data.startswith("m:ord_done:"))
async def cb_ord_done(call: CallbackQuery, db: DatabaseManager, customer_bot: Any) -> None:
    oid = int(call.data.split(":")[2])
    async with db.transaction() as conn:
        await conn.execute("UPDATE orders SET status = 'completed', progress_text = 'Hoàn thành', updated_at = datetime('now', 'localtime') WHERE id = ?;", (oid,))
        row = await (await conn.execute("SELECT o.order_code, c.telegram_id FROM orders o JOIN customers c ON c.id = o.customer_id WHERE o.id = ?;", (oid,))).fetchone()
        if row:
            await log_admin_action(conn, "management_bot", call.from_user.id, "complete_order", "order", row["order_code"], None)
    if row:
        try:
            await customer_bot.send_message(row["telegram_id"], f"🎉 Đơn <code>{row['order_code']}</code> đã <b>HOÀN THÀNH</b>!")
        except Exception:
            pass
    await call.answer("Đã hoàn thành đơn.")
    await _render_dashboard(db, call.message, edit=True)


@router.callback_query(F.data.startswith("m:ord_cancel:"))
async def cb_ord_cancel(call: CallbackQuery, db: DatabaseManager, customer_bot: Any) -> None:
    oid = int(call.data.split(":")[2])
    async with db.transaction() as conn:
        o = await (await conn.execute("SELECT * FROM orders WHERE id = ?;", (oid,))).fetchone()
        if o and o["status"] not in ("completed", "cancelled"):
            await conn.execute("UPDATE orders SET status = 'cancelled', progress_text = 'Đã hủy', updated_at = datetime('now', 'localtime') WHERE id = ?;", (oid,))
            if o["payment_method"] == "wallet" and int(o["total_amount"]) > 0:
                w = await (await conn.execute("SELECT balance FROM wallets WHERE customer_id = ?;", (o["customer_id"],))).fetchone()
                before = int(w["balance"]) if w else 0
                after = before + int(o["total_amount"])
                await conn.execute("UPDATE wallets SET balance = ?, version = version + 1 WHERE customer_id = ?;", (after, o["customer_id"]))
                await conn.execute(
                    "INSERT INTO transactions (tx_code, customer_id, tx_type, amount, balance_before, balance_after, reference_code, note) VALUES (?, ?, 'order_refund', ?, ?, ?, ?, 'Hoàn tiền hủy đơn');",
                    (f"TX{secrets.token_hex(4).upper()}", o["customer_id"], int(o["total_amount"]), before, after, o["order_code"]),
                )
            await log_admin_action(conn, "management_bot", call.from_user.id, "cancel_order", "order", o["order_code"], None)
            c_row = await (await conn.execute("SELECT telegram_id FROM customers WHERE id = ?;", (o["customer_id"],))).fetchone()
            if c_row:
                try:
                    await customer_bot.send_message(c_row["telegram_id"], f"⚠️ Đơn <code>{o['order_code']}</code> đã bị hủy và hoàn tiền (nếu có).")
                except Exception:
                    pass
    await call.answer("Đã hủy đơn.")
    await _render_dashboard(db, call.message, edit=True)


@router.callback_query(F.data.startswith("m:customers:"))
async def cb_customers(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        rows = await (await conn.execute("SELECT c.telegram_id, c.customer_code, c.full_name, c.is_blocked, COALESCE(w.balance,0) AS balance FROM customers c LEFT JOIN wallets w ON w.customer_id = c.id ORDER BY c.id DESC LIMIT 10;")).fetchall()
    finally:
        await conn.close()
    lines = ["👥 <b>KHÁCH HÀNG</b>"]
    kb = []
    for r in rows:
        status = "🔒" if r["is_blocked"] else "✅"
        lines.append(f"{status} <code>{r['telegram_id']}</code> | {esc(r['full_name'])} | <b>{fmt_vnd(r['balance'])}</b>")
        kb.append([InlineKeyboardButton(text=f"{'Mở khóa' if r['is_blocked'] else 'Khóa'} {r['telegram_id']}", callback_data=f"m:blk:{r['telegram_id']}:{0 if r['is_blocked'] else 1}")])
    kb.append([InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="m:home")])
    await call.message.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await call.answer()


@router.callback_query(F.data.startswith("m:blk:"))
async def cb_blk(call: CallbackQuery, db: DatabaseManager) -> None:
    _, _, tg_id_s, flag_s = call.data.split(":")
    async with db.transaction() as conn:
        await conn.execute("UPDATE customers SET is_blocked = ?, updated_at = datetime('now', 'localtime') WHERE telegram_id = ?;", (int(flag_s), int(tg_id_s)))
    await call.answer("Đã cập nhật trạng thái khách.")
    await _render_dashboard(db, call.message, edit=True)


@router.callback_query(F.data.startswith("m:products:"))
async def cb_products(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ManagementStates.waiting_add_product_data)
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ THÊM ACC (dùng lệnh /addacc)", callback_data="m:home")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="m:home")],
        ]
    )
    await call.message.edit_text(
        "🎮 <b>QUẢN LÝ SẢN PHẨM</b>\n\n"
        "Thêm gói cày thuê (nhập ngay tin nhắn):\n"
        "<code>blox_fruits | Cày Level 2600 | 50000 | 1-2 ngày</code>\n"
        "hoặc <code>steal_a_egg | Gói VIP | 80000 | 1 ngày</code>\n\n"
        "Thêm acc Roblox: dùng <code>/addacc CODE | Tên acc | Giá | Mô tả</code>",
        reply_markup=kb,
    )
    await call.answer()


@router.message(ManagementStates.waiting_add_product_data)
async def msg_add_product(message: Message, state: FSMContext, db: DatabaseManager) -> None:
    parts = [p.strip() for p in (message.text or "").split("|")]
    if len(parts) < 3 or parts[0] not in ("blox_fruits", "steal_a_egg") or not parts[2].isdigit():
        await message.answer("⚠️ Sai cú pháp. Ví dụ: <code>blox_fruits | Cày Level | 50000 | 1 ngày</code>")
        return
    cat, name, price = parts[0], parts[1], int(parts[2])
    eta = parts[3] if len(parts) > 3 else ""
    code = f"SRV-{secrets.token_hex(3).upper()}"
    async with db.transaction() as conn:
        await conn.execute("INSERT INTO products (code, category, name, price, eta_text, is_active) VALUES (?, ?, ?, ?, ?, 1);", (code, cat, name, price, eta))
        await log_admin_action(conn, "management_bot", message.from_user.id, "add_product", "product", code, name)
    await state.clear()
    await message.answer(f"✅ Đã thêm gói <b>{esc(name)}</b> ({code}).")


@router.message(Command("addacc"))
async def cmd_addacc(message: Message, db: DatabaseManager) -> None:
    raw = (message.text or "").replace("/addacc", "", 1).strip()
    parts = [p.strip() for p in raw.split("|")]
    if len(parts) < 3 or not parts[2].isdigit():
        await message.answer("Cú pháp: <code>/addacc ACC01 | Acc Max Level | 150000 | Mô tả</code>")
        return
    code, title, price = parts[0], parts[1], int(parts[2])
    desc = parts[3] if len(parts) > 3 else ""
    async with db.transaction() as conn:
        await conn.execute("INSERT INTO accounts (account_code, title, description, price, status) VALUES (?, ?, ?, ?, 'available');", (code, title, desc, price))
        await log_admin_action(conn, "management_bot", message.from_user.id, "add_account", "account", code, title)
    await message.answer(f"✅ Đã thêm tài khoản <code>{esc(code)}</code> vào kho.")


@router.callback_query(F.data.startswith("m:fruits:"))
async def cb_fruits(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        rows = await (await conn.execute("SELECT request_code, fruit_name, quantity, total_price, preferred_date, preferred_slot, status FROM fruit_collection_requests ORDER BY id DESC LIMIT 10;")).fetchall()
        prices = await (await conn.execute("SELECT fruit_name, unit_price, image_path FROM fruit_pricing WHERE is_active = 1 ORDER BY id DESC LIMIT 10;")).fetchall()
    finally:
        await conn.close()
    lines = ["🍇 <b>LỊCH & BẢNG GIÁ THU TRÁI</b>"]
    lines.append("💰 <b>Giá thu trái:</b>")
    if not prices:
        lines.append("• Chưa có. Dùng <code>/addfruit Tên trái | Giá</code> rồi gửi ảnh (hoặc <code>m:fruit_price</code>).")
    for p in prices:
        has_img = "🖼" if p["image_path"] else "—"
        lines.append(f"• {has_img} <b>{esc(p['fruit_name'])}</b>: <b>{fmt_vnd(p['unit_price'])}</b>")
    lines.append("\n📅 <b>Lịch gần đây:</b>")
    for r in rows:
        lines.append(f"• <code>{r['request_code']}</code> | {esc(r['fruit_name'])} x{r['quantity']} ({fmt_vnd(r['total_price'])}) | {r['preferred_date']} {r['preferred_slot']}")
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="➕ THÊM GIÁ & ẢNH THU TRÁI", callback_data="m:fruit_add")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="m:home")],
        ]
    )
    await call.message.edit_text("\n".join(lines), reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "m:fruit_add")
async def cb_fruit_add(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(ManagementStates.waiting_add_fruit_data)
    await call.message.answer("🍇 Nhập <code>Tên trái | Giá_VNĐ</code> (VD: <code>Dough | 25000</code>):")
    await call.answer()


@router.message(ManagementStates.waiting_add_fruit_data)
async def msg_fruit_add_data(message: Message, state: FSMContext) -> None:
    parts = [p.strip() for p in (message.text or "").split("|")]
    if len(parts) != 2 or not parts[1].isdigit():
        await message.answer("⚠️ Sai cú pháp. Ví dụ: <code>Dough | 25000</code>")
        return
    await state.update_data(fruit_name=parts[0], fruit_price=int(parts[1]))
    await state.set_state(ManagementStates.waiting_add_fruit_photo)
    await message.answer("🖼 Gửi <b>ảnh minh họa</b> cho trái này (hoặc gõ <code>bo qua</code>):")


@router.message(ManagementStates.waiting_add_fruit_photo)
async def msg_fruit_add_photo(message: Message, state: FSMContext, db: DatabaseManager, config: Any) -> None:
    data = await state.get_data()
    fruit_name = data["fruit_name"]
    fruit_price = int(data["fruit_price"])
    image_path = None

    if message.photo:
        photo = message.photo[-1]
        img_dir = config.assets_dir / "products"
        img_dir.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(ch if ch.isalnum() else "_" for ch in fruit_name.lower())
        target = img_dir / f"fruit_{safe_name}_{photo.file_unique_id}.jpg"
        await message.bot.download(photo, destination=target)
        image_path = str(target)
    elif (message.text or "").strip().lower() not in ("bo qua", "bỏ qua", "-"):
        await message.answer("⚠️ Vui lòng gửi ảnh hoặc gõ <code>bo qua</code>.")
        return

    async with db.transaction() as conn:
        await conn.execute(
            """
            INSERT INTO fruit_pricing (fruit_name, unit_price, image_path, is_active)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(fruit_name) DO UPDATE SET
                unit_price = excluded.unit_price,
                image_path = COALESCE(excluded.image_path, fruit_pricing.image_path),
                is_active = 1,
                updated_at = datetime('now', 'localtime');
            """,
            (fruit_name, fruit_price, image_path),
        )
        await log_admin_action(conn, "management_bot", message.from_user.id, "set_fruit_price", "fruit_pricing", fruit_name, f"{fruit_price}đ")

    await state.clear()
    await message.answer(f"✅ Đã lưu giá thu trái <b>{esc(fruit_name)}</b>: <b>{fmt_vnd(fruit_price)}</b> {'(có ảnh)' if image_path else ''}.")


@router.callback_query(F.data.startswith("m:tx:"))
async def cb_tx(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        rows = await (await conn.execute("SELECT tx_code, tx_type, amount, reference_code, created_at FROM transactions ORDER BY id DESC LIMIT 10;")).fetchall()
    finally:
        await conn.close()
    lines = ["💳 <b>GIAO DỊCH GẦN ĐÂY</b>"]
    for r in rows:
        lines.append(f"• <code>{r['tx_code']}</code> | {r['tx_type']} | <b>{fmt_vnd(r['amount'])}</b> | {r['created_at']}")
    await call.message.edit_text("\n".join(lines), reply_markup=management_main_menu())
    await call.answer()


@router.callback_query(F.data.startswith("m:staff:"))
async def cb_staff(call: CallbackQuery, state: FSMContext, db: DatabaseManager, staff_role: StaffRole) -> None:
    conn = await db.connect()
    try:
        rows = await (await conn.execute("SELECT telegram_id, full_name, role, is_active FROM staff ORDER BY id ASC;")).fetchall()
    finally:
        await conn.close()
    lines = ["👨‍💻 <b>NHÂN VIÊN</b>"]
    for r in rows:
        lines.append(f"• <code>{r['telegram_id']}</code> | {ROLE_VI.get(r['role'], r['role'])} | {'Active' if r['is_active'] else 'Off'}")
    if staff_role == StaffRole.SUPER_ADMIN:
        lines.append("\nThêm nhân viên (nhập tin nhắn): <code>tg_id | manager|order_staff|fruit_staff | Tên</code>")
        await state.set_state(ManagementStates.waiting_add_staff_data)
    await call.message.edit_text("\n".join(lines), reply_markup=management_main_menu())
    await call.answer()


@router.message(ManagementStates.waiting_add_staff_data)
async def msg_add_staff(message: Message, state: FSMContext, db: DatabaseManager, staff_role: StaffRole) -> None:
    if staff_role != StaffRole.SUPER_ADMIN:
        await state.clear()
        return
    parts = [p.strip() for p in (message.text or "").split("|")]
    if len(parts) < 2 or not parts[0].isdigit() or parts[1] not in ("manager", "order_staff", "fruit_staff"):
        await message.answer("⚠️ Sai cú pháp. Ví dụ: <code>123456789 | order_staff | Nhân viên A</code>")
        return
    tg_id, role, name = int(parts[0]), parts[1], (parts[2] if len(parts) > 2 else f"Staff #{parts[0]}")
    async with db.transaction() as conn:
        await conn.execute(
            """
            INSERT INTO staff (telegram_id, full_name, role, is_active, created_by)
            VALUES (?, ?, ?, 1, ?)
            ON CONFLICT(telegram_id) DO UPDATE SET role = excluded.role, is_active = 1;
            """,
            (tg_id, name, role, message.from_user.id),
        )
        await log_admin_action(conn, "management_bot", message.from_user.id, "add_staff", "staff", str(tg_id), role)
    await state.clear()
    await message.answer(f"✅ Đã cấp quyền <b>{ROLE_VI[role]}</b> cho <code>{tg_id}</code>.")


@router.callback_query(F.data == "m:stats")
async def cb_stats(call: CallbackQuery, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        dep_sum = (await (await conn.execute("SELECT COALESCE(SUM(amount),0) AS s FROM deposits WHERE status='approved';")).fetchone())["s"]
        ord_sum = (await (await conn.execute("SELECT COALESCE(SUM(total_amount),0) AS s FROM orders WHERE status='completed';")).fetchone())["s"]
    finally:
        await conn.close()
    await call.message.edit_text(
        f"📊 <b>THỐNG KÊ</b>\n━━━━━━━━━━━━━━━━━━\n💰 Nạp đã duyệt: <b>{fmt_vnd(dep_sum)}</b>\n✅ Đơn hoàn thành: <b>{fmt_vnd(ord_sum)}</b>",
        reply_markup=management_main_menu(),
    )
    await call.answer()


@router.callback_query(F.data == "m:settings")
async def cb_settings(call: CallbackQuery) -> None:
    await call.message.edit_text("⚙️ <b>CÀI ĐẶT</b>\nCấu hình ngân hàng & CAPTCHA đang đọc từ file <code>.env</code>.", reply_markup=management_main_menu())
    await call.answer()
