from __future__ import annotations

from pathlib import Path
from typing import Any

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

from config import BotConfig
from database.connection import DatabaseManager
from keyboards.menus import back_customer_menu, customer_main_menu, deposit_amounts_kb
from services.shop_service import (
    create_account_order,
    create_captcha,
    create_deposit_request,
    create_fruit_request,
    create_service_order,
    ensure_customer,
    verify_captcha,
)
from states.flows import CardDepositStates, DepositStates, FruitRequestStates, ServiceOrderStates, SupportStates
from utils.formatting import ACCOUNT_STATUS_VI, ORDER_STATUS_VI, esc, fmt_vnd

router = Router(name="customer_bot")


async def _render_home(db: DatabaseManager, message: Message, tg_user: Any, edit: bool = False) -> None:
    cust = await ensure_customer(db, tg_user.id, tg_user.username, tg_user.full_name)
    if cust["is_blocked"]:
        text = f"⛔ Tài khoản của bạn đã bị khóa. Lý do: {esc(cust['block_reason'] or 'Liên hệ hỗ trợ')}"
        if edit:
            await message.edit_text(text)
        else:
            await message.answer(text)
        return

    text = (
        "🎮 <b>CHÚ HẢI ROBLOX</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        "Chào mừng bạn đến với cửa hàng!\n\n"
        "Chuyên cung cấp:\n"
        "• Tài khoản Roblox.\n"
        "• Cày thuê Blox Fruits.\n"
        "• Cày thuê Steal a Egg.\n"
        "• Dịch vụ thu trái Blox Fruits.\n\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        f"👤 Khách hàng: <b>{esc(cust['full_name'])}</b>\n"
        f"🆔 Mã khách hàng: <code>{esc(cust['customer_code'])}</code>\n"
        f"💰 Số dư: <b>{fmt_vnd(cust['balance'])}</b>\n\n"
        "Vui lòng chọn dịch vụ bên dưới."
    )
    if edit:
        try:
            await message.edit_text(text, reply_markup=customer_main_menu())
            return
        except Exception:
            pass
    await message.answer(text, reply_markup=customer_main_menu())


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext, db: DatabaseManager) -> None:
    await state.clear()
    await _render_home(db, message, message.from_user, edit=False)


@router.callback_query(F.data == "c:home")
async def cb_home(call: CallbackQuery, state: FSMContext, db: DatabaseManager) -> None:
    await state.clear()
    await _render_home(db, call.message, call.from_user, edit=True)
    await call.answer()


@router.callback_query(F.data == "c:profile")
async def cb_profile(call: CallbackQuery, db: DatabaseManager) -> None:
    cust = await ensure_customer(db, call.from_user.id, call.from_user.username, call.from_user.full_name)
    conn = await db.connect()
    try:
        cur = await conn.execute(
            "SELECT tx_code, tx_type, amount, created_at FROM transactions WHERE customer_id = ? ORDER BY id DESC LIMIT 8;",
            (cust["id"],),
        )
        txs = await cur.fetchall()
    finally:
        await conn.close()

    lines = [
        "👤 <b>TÀI KHOẢN & GIAO DỊCH</b>",
        "━━━━━━━━━━━━━━━━━━",
        f"🆔 Mã KH: <code>{esc(cust['customer_code'])}</code>",
        f"💰 Số dư: <b>{fmt_vnd(cust['balance'])}</b>",
        "",
        "📜 <b>Giao dịch gần đây:</b>",
    ]
    if not txs:
        lines.append("• Chưa có giao dịch.")
    for t in txs:
        lines.append(f"• <code>{t['tx_code']}</code> | {t['tx_type']} | <b>{fmt_vnd(t['amount'])}</b> | {t['created_at']}")
    await call.message.edit_text("\n".join(lines), reply_markup=back_customer_menu())
    await call.answer()


@router.callback_query(F.data.startswith("c:acc_list:"))
async def cb_acc_list(call: CallbackQuery, db: DatabaseManager) -> None:
    page = int(call.data.split(":")[2])
    limit = 5
    offset = page * limit
    conn = await db.connect()
    try:
        cur = await conn.execute(
            "SELECT id, account_code, title, price, status FROM accounts WHERE status = 'available' ORDER BY id DESC LIMIT ? OFFSET ?;",
            (limit, offset),
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()

    if not rows:
        await call.message.edit_text("🛒 Hiện chưa có tài khoản Roblox nào còn hàng.", reply_markup=back_customer_menu())
        await call.answer()
        return

    kb = [
        [InlineKeyboardButton(text=f"{r['account_code']} - {r['title']} ({fmt_vnd(r['price'])})", callback_data=f"c:acc_view:{r['id']}")]
        for r in rows
    ]
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅️", callback_data=f"c:acc_list:{page - 1}"))
    nav.append(InlineKeyboardButton(text="➡️", callback_data=f"c:acc_list:{page + 1}"))
    kb.append(nav)
    kb.append([InlineKeyboardButton(text="🏠 Trang chủ", callback_data="c:home")])

    await call.message.edit_text(
        "🛒 <b>KHO TÀI KHOẢN ROBLOX</b>\n━━━━━━━━━━━━━━━━━━\nChọn tài khoản để xem chi tiết:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=kb),
    )
    await call.answer()


@router.callback_query(F.data.startswith("c:acc_view:"))
async def cb_acc_view(call: CallbackQuery, db: DatabaseManager) -> None:
    acc_id = int(call.data.split(":")[2])
    conn = await db.connect()
    try:
        cur = await conn.execute("SELECT * FROM accounts WHERE id = ?;", (acc_id,))
        acc = await cur.fetchone()
    finally:
        await conn.close()
    if not acc:
        await call.answer("Không tìm thấy tài khoản.", show_alert=True)
        return

    caption = (
        f"🛒 <b>{esc(acc['title'])}</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"🏷 Mã: <code>{esc(acc['account_code'])}</code>\n"
        f"📌 Trạng thái: <b>{ACCOUNT_STATUS_VI.get(acc['status'], acc['status'])}</b>\n"
        f"💰 Giá: <b>{fmt_vnd(acc['price'])}</b>\n\n"
        f"{esc(acc['description'])}"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ MUA NGAY", callback_data=f"c:acc_buy:{acc['id']}")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="c:acc_list:0")],
        ]
    )
    img = Path(acc["image_path"]) if acc["image_path"] else None
    if img and img.exists():
        await call.message.answer_photo(FSInputFile(img), caption=caption, reply_markup=kb)
    else:
        await call.message.edit_text(caption, reply_markup=kb)
    await call.answer()


@router.callback_query(F.data.startswith("c:srv:"))
async def cb_srv_list(call: CallbackQuery, db: DatabaseManager) -> None:
    _, _, category, page_s = call.data.split(":")
    page = int(page_s)
    limit = 5
    offset = page * limit
    conn = await db.connect()
    try:
        cur = await conn.execute(
            "SELECT id, code, name, price, eta_text FROM products WHERE category = ? AND is_active = 1 ORDER BY id DESC LIMIT ? OFFSET ?;",
            (category, limit, offset),
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()

    title = "⚔️ CÀY THUÊ BLOX FRUITS" if category == "blox_fruits" else "🥚 CÀY THUÊ STEAL A EGG"
    if not rows:
        await call.message.edit_text(f"{title}\n\nHiện chưa có gói dịch vụ hoạt động.", reply_markup=back_customer_menu())
        await call.answer()
        return

    purpose = "service_bf" if category == "blox_fruits" else "service_sae"
    kb = [
        [InlineKeyboardButton(text=f"{r['name']} - {fmt_vnd(r['price'])}", callback_data=f"c:srv_buy:{purpose}:{r['id']}")]
        for r in rows
    ]
    kb.append([InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="c:home")])
    await call.message.edit_text(f"<b>{title}</b>\n━━━━━━━━━━━━━━━━━━\nChọn gói dịch vụ:", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    await call.answer()


@router.callback_query(F.data.startswith("c:cap_start:"))
async def cb_cap_start(call: CallbackQuery, state: FSMContext, db: DatabaseManager, config: BotConfig) -> None:
    _, _, purpose, target_id_s = call.data.split(":")
    target_id = int(target_id_s)
    cap = await create_captcha(db, call.from_user.id, purpose, config.captcha_ttl_seconds, config.captcha_max_attempts)
    await state.update_data(cap_purpose=purpose, cap_target_id=target_id, cap_token=cap["token"])

    buttons = [
        [InlineKeyboardButton(text=opt, callback_data=f"c:cap_ans:{cap['token']}:{opt}")]
        for opt in cap["options"]
    ]
    buttons.append([InlineKeyboardButton(text="❌ HỦY", callback_data="c:home")])
    await call.message.answer(
        f"🛡 <b>XÁC MINH CAPTCHA</b>\n━━━━━━━━━━━━━━━━━━\n{esc(cap['question'])}\nHiệu lực: {config.captcha_ttl_seconds}s",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )
    await call.answer()


@router.callback_query(F.data.startswith("c:cap_ans:"))
async def cb_cap_ans(call: CallbackQuery, state: FSMContext, db: DatabaseManager, approval_bot: Any) -> None:
    _, _, token, choice = call.data.split(":", 3)
    ok, msg = await verify_captcha(db, call.from_user.id, token, choice)
    if not ok:
        await call.answer(msg, show_alert=True)
        return

    data = await state.get_data()
    purpose = data.get("cap_purpose")
    target_id = int(data.get("cap_target_id", 0))
    cust = await ensure_customer(db, call.from_user.id, call.from_user.username, call.from_user.full_name)

    if purpose == "account":
        try:
            order = await create_account_order(db, cust["id"], target_id)
        except ValueError as exc:
            await call.message.edit_text(f"❌ {esc(str(exc))}", reply_markup=back_customer_menu())
            await call.answer()
            return
        await call.message.edit_text(
            f"✅ <b>ĐẶT MUA TÀI KHOẢN THÀNH CÔNG</b>\nMã đơn: <code>{order['order_code']}</code>\nSố tiền: <b>{fmt_vnd(order['total_amount'])}</b>\nTrạng thái: Chờ Admin duyệt.",
            reply_markup=back_customer_menu(),
        )
        for admin_tg in await _get_approval_targets(db):
            try:
                await approval_bot.send_message(admin_tg, f"🔔 Đơn mua acc mới <code>{order['order_code']}</code> từ KH <code>{cust['customer_code']}</code>.")
            except Exception:
                pass
        await call.answer()
        return

    if purpose in ("service_bf", "service_sae"):
        await state.update_data(srv_id=target_id, srv_type=purpose)
        await state.set_state(ServiceOrderStates.waiting_roblox_username)
        await call.message.answer("👤 <b>Ô 1 – TÊN TÀI KHOẢN ROBLOX</b>\nNhập username Roblox (không nhập mật khẩu/OTP):")
        await call.answer()
        return

    if purpose == "fruit_collection":
        await state.set_state(FruitRequestStates.waiting_fruit_name)
        await call.message.answer("🍇 Nhập tên loại trái Blox Fruits muốn thu (VD: Dough, Leopard):")
        await call.answer()


@router.message(ServiceOrderStates.waiting_roblox_username)
async def srv_username(message: Message, state: FSMContext) -> None:
    username = (message.text or "").strip()
    if len(username) < 2 or len(username) > 40:
        await message.answer("⚠️ Username không hợp lệ. Vui lòng nhập lại:")
        return
    await state.update_data(roblox_username=username)
    await state.set_state(ServiceOrderStates.waiting_note_1)
    await message.answer("📝 <b>Ô 2 – GHI CHÚ 1</b> (Yêu cầu cày thuê):")


@router.message(ServiceOrderStates.waiting_note_1)
async def srv_note1(message: Message, state: FSMContext) -> None:
    await state.update_data(note_1=(message.text or "").strip())
    await state.set_state(ServiceOrderStates.waiting_note_2)
    await message.answer("📝 <b>Ô 3 – GHI CHÚ 2</b> (Thông tin bổ sung):")


@router.message(ServiceOrderStates.waiting_note_2)
async def srv_note2(message: Message, state: FSMContext) -> None:
    await state.update_data(note_2=(message.text or "").strip())
    await state.set_state(ServiceOrderStates.waiting_note_3)
    await message.answer("📝 <b>Ô 4 – GHI CHÚ 3</b> (Lời nhắn riêng cho shop):")


@router.message(ServiceOrderStates.waiting_note_3)
async def srv_note3(message: Message, state: FSMContext, db: DatabaseManager) -> None:
    note_3 = (message.text or "").strip()
    data = await state.get_data()
    conn = await db.connect()
    try:
        cur = await conn.execute("SELECT * FROM products WHERE id = ?;", (int(data["srv_id"]),))
        prod = await cur.fetchone()
    finally:
        await conn.close()
    if not prod:
        await message.answer("❌ Không tìm thấy gói dịch vụ.", reply_markup=back_customer_menu())
        await state.clear()
        return

    await state.update_data(note_3=note_3)
    text = (
        "📋 <b>XÁC NHẬN ĐƠN CÀY THUÊ</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        f"🎮 Dịch vụ: <b>{esc(prod['name'])}</b>\n"
        f"👤 Username: <code>{esc(data['roblox_username'])}</code>\n\n"
        f"📝 GHI CHÚ 1:\n{esc(data['note_1'])}\n\n"
        f"📝 GHI CHÚ 2:\n{esc(data['note_2'])}\n\n"
        f"📝 GHI CHÚ 3:\n{esc(note_3)}\n\n"
        f"💰 Tổng tiền: <b>{fmt_vnd(prod['price'])}</b>\n\n"
        "━━━━━━━━━━━━━━━━━━"
    )
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ XÁC NHẬN ĐẶT ĐƠN", callback_data="c:srv_confirm")],
            [InlineKeyboardButton(text="❌ HỦY", callback_data="c:home")],
        ]
    )
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "c:srv_confirm")
async def cb_srv_confirm(call: CallbackQuery, state: FSMContext, db: DatabaseManager, approval_bot: Any) -> None:
    data = await state.get_data()
    conn = await db.connect()
    try:
        cur = await conn.execute("SELECT * FROM products WHERE id = ?;", (int(data["srv_id"]),))
        prod = await cur.fetchone()
    finally:
        await conn.close()
    if not prod:
        await call.answer("Gói không tồn tại.", show_alert=True)
        return

    cust = await ensure_customer(db, call.from_user.id, call.from_user.username, call.from_user.full_name)
    try:
        order = await create_service_order(
            db,
            customer_id=cust["id"],
            order_type=data["srv_type"],
            product=dict(prod),
            roblox_username=data["roblox_username"],
            note_1=data.get("note_1", ""),
            note_2=data.get("note_2", ""),
            note_3=data.get("note_3", ""),
        )
    except ValueError as exc:
        await call.message.edit_text(f"❌ {esc(str(exc))}", reply_markup=back_customer_menu())
        await state.clear()
        await call.answer()
        return

    await state.clear()
    await call.message.edit_text(
        f"✅ Đã tạo đơn cày thuê <code>{order['order_code']}</code>! Vui lòng chờ Admin duyệt.",
        reply_markup=back_customer_menu(),
    )
    for admin_tg in await _get_approval_targets(db):
        try:
            await approval_bot.send_message(admin_tg, f"🔔 Đơn cày thuê mới <code>{order['order_code']}</code> ({esc(prod['name'])}) - {fmt_vnd(order['total_amount'])}.")
        except Exception:
            pass
    await call.answer()


@router.callback_query(F.data == "c:fruit_start")
async def cb_fruit_start(call: CallbackQuery, state: FSMContext, db: DatabaseManager) -> None:
    conn = await db.connect()
    try:
        rows = await (await conn.execute(
            "SELECT fruit_name, unit_price, image_path FROM fruit_pricing WHERE is_active = 1 ORDER BY fruit_name ASC;"
        )).fetchall()
    finally:
        await conn.close()

    lines = ["🍇 <b>ĐẶT LỊCH THU TRÁI BLOX FRUITS</b>", "━━━━━━━━━━━━━━━━━━", "📋 <b>Bảng giá thu trái hiện tại:</b>"]
    if not rows:
        lines.append("• Chưa cấu hình bảng giá (nhập tên trái bất kỳ).")
    else:
        for r in rows:
            lines.append(f"• <b>{esc(r['fruit_name'])}</b>: <b>{fmt_vnd(r['unit_price'])}</b>/trái")
    lines.append("\nNhập tên loại trái Blox Fruits muốn thu:")

    await state.set_state(FruitRequestStates.waiting_fruit_name)
    await call.message.edit_text("\n".join(lines), reply_markup=back_customer_menu())
    await call.answer()


@router.callback_query(F.data.startswith("c:acc_buy:"))
async def cb_acc_buy(call: CallbackQuery, db: DatabaseManager, approval_bot: Any) -> None:
    acc_id = int(call.data.split(":")[2])
    cust = await ensure_customer(db, call.from_user.id, call.from_user.username, call.from_user.full_name)
    try:
        order = await create_account_order(db, cust["id"], acc_id)
    except ValueError as exc:
        await call.message.edit_text(f"❌ {esc(str(exc))}", reply_markup=back_customer_menu())
        await call.answer()
        return
    await call.message.edit_text(
        f"✅ <b>ĐẶT MUA TÀI KHOẢN THÀNH CÔNG</b>\nMã đơn: <code>{order['order_code']}</code>\nSố tiền: <b>{fmt_vnd(order['total_amount'])}</b>\nTrạng thái: Chờ Admin duyệt.",
        reply_markup=back_customer_menu(),
    )
    for admin_tg in await _get_approval_targets(db):
        try:
            await approval_bot.send_message(admin_tg, f"🔔 Đơn mua acc mới <code>{order['order_code']}</code> từ KH <code>{cust['customer_code']}</code>.")
        except Exception:
            pass
    await call.answer()


@router.callback_query(F.data.startswith("c:srv_buy:"))
async def cb_srv_buy(call: CallbackQuery, state: FSMContext) -> None:
    _, _, purpose, target_id_s = call.data.split(":")
    await state.update_data(srv_id=int(target_id_s), srv_type=purpose)
    await state.set_state(ServiceOrderStates.waiting_roblox_username)
    await call.message.answer("👤 <b>Ô 1 – TÊN TÀI KHOẢN ROBLOX</b>\nNhập username Roblox (không nhập mật khẩu/OTP):")
    await call.answer()


@router.message(FruitRequestStates.waiting_fruit_name)
async def fruit_name(message: Message, state: FSMContext) -> None:
    await state.update_data(fruit_name=(message.text or "").strip())
    await state.set_state(FruitRequestStates.waiting_quantity)
    await message.answer("🔢 Nhập số lượng trái (VD: 2):")


@router.message(FruitRequestStates.waiting_quantity)
async def fruit_qty(message: Message, state: FSMContext) -> None:
    raw = (message.text or "").strip()
    if not raw.isdigit() or int(raw) <= 0:
        await message.answer("⚠️ Vui lòng nhập số nguyên dương.")
        return
    await state.update_data(quantity=int(raw))
    await state.set_state(FruitRequestStates.waiting_roblox_username)
    await message.answer("👤 Nhập username Roblox:")


@router.message(FruitRequestStates.waiting_roblox_username)
async def fruit_user(message: Message, state: FSMContext) -> None:
    await state.update_data(roblox_username=(message.text or "").strip())
    await state.set_state(FruitRequestStates.waiting_date)
    await message.answer("📅 Nhập ngày mong muốn (VD: 2026-12-27):")


@router.message(FruitRequestStates.waiting_date)
async def fruit_date(message: Message, state: FSMContext) -> None:
    await state.update_data(preferred_date=(message.text or "").strip())
    await state.set_state(FruitRequestStates.waiting_slot)
    await message.answer("⏰ Nhập khung giờ mong muốn (VD: 20:00 - 21:00):")


@router.message(FruitRequestStates.waiting_slot)
async def fruit_slot(message: Message, state: FSMContext) -> None:
    await state.update_data(preferred_slot=(message.text or "").strip())
    await state.set_state(FruitRequestStates.waiting_note)
    await message.answer("📝 Nhập ghi chú cho shop (hoặc gõ -):")


@router.message(FruitRequestStates.waiting_note)
async def fruit_done(message: Message, state: FSMContext, db: DatabaseManager, approval_bot: Any) -> None:
    note = (message.text or "").strip()
    data = await state.get_data()
    cust = await ensure_customer(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
    conn = await db.connect()
    try:
        fp = await (await conn.execute(
            "SELECT unit_price, image_path FROM fruit_pricing WHERE LOWER(fruit_name) = LOWER(?) AND is_active = 1;",
            (data["fruit_name"],),
        )).fetchone()
    finally:
        await conn.close()
    unit_price = int(fp["unit_price"]) if fp else 0
    qty = int(data["quantity"])
    total_price = unit_price * qty
    image_path = fp["image_path"] if fp else None

    async with db.transaction() as conn:
        from services.shop_service import next_code
        req_code = await next_code(conn, "CHH-THU", "fruit_collection_requests", "request_code")
        await conn.execute(
            """
            INSERT INTO fruit_collection_requests (
                request_code, customer_id, fruit_name, quantity, unit_price, total_price, image_path,
                roblox_username, preferred_date, preferred_slot, customer_note, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_approval');
            """,
            (
                req_code, cust["id"], data["fruit_name"], qty, unit_price, total_price, image_path,
                data["roblox_username"], data["preferred_date"], data["preferred_slot"],
                "" if note == "-" else note,
            ),
        )
    req = {"request_code": req_code, "unit_price": unit_price, "total_price": total_price, "image_path": image_path}
    await state.clear()
    await message.answer(f"✅ Đã gửi yêu cầu thu trái <code>{req['request_code']}</code>! Chờ Admin duyệt.", reply_markup=back_customer_menu())
    for admin_tg in await _get_approval_targets(db):
        try:
            await approval_bot.send_message(admin_tg, f"🍇 Yêu cầu thu trái mới <code>{req['request_code']}</code>.")
        except Exception:
            pass


@router.callback_query(F.data == "c:deposit_menu")
async def cb_deposit_menu(call: CallbackQuery) -> None:
    kb = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🏦 Chuyển khoản / QR (SePay)", callback_data="c:deposit_bank")],
            [InlineKeyboardButton(text="💳 Nạp thẻ cào (DOITHE.VN)", callback_data="c:deposit_card")],
            [InlineKeyboardButton(text="⬅️ Quay lại", callback_data="c:home")],
        ]
    )
    await call.message.edit_text("💰 <b>CHỌN PHƯƠNG THỨC NẠP TIỀN</b>", reply_markup=kb)
    await call.answer()


@router.callback_query(F.data == "c:deposit_bank")
async def cb_deposit_bank(call: CallbackQuery) -> None:
    await call.message.edit_text("💰 <b>NẠP TIỀN QUA QR NGÂN HÀNG (SEPAY)</b>\nChọn số tiền cần nạp:", reply_markup=deposit_amounts_kb())
    await call.answer()


@router.callback_query(F.data == "c:deposit_card")
async def cb_deposit_card(call: CallbackQuery) -> None:
    telcos = ["VIETTEL", "VINAPHONE", "MOBIFONE", "ZING", "GARENA"]
    rows = [[InlineKeyboardButton(text=t, callback_data=f"c:card_telco:{t}")] for t in telcos]
    rows.append([InlineKeyboardButton(text="⬅️ Quay lại", callback_data="c:deposit_menu")])
    await call.message.edit_text(
        "💳 <b>NẠP THẺ CÀO (DOITHE.VN)</b>\nChọn nhà mạng:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("c:card_telco:"))
async def cb_card_telco(call: CallbackQuery) -> None:
    telco = call.data.split(":")[2]
    amounts = [10000, 20000, 50000, 100000, 200000, 500000]
    rows = [
        [InlineKeyboardButton(text=fmt_vnd(a), callback_data=f"c:card_amt:{telco}:{a}")]
        for a in amounts
    ]
    rows.append([InlineKeyboardButton(text="⬅️ Quay lại", callback_data="c:deposit_card")])
    await call.message.edit_text(
        f"💳 Nhà mạng: <b>{esc(telco)}</b>\nChọn mệnh giá thẻ:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await call.answer()


@router.callback_query(F.data.startswith("c:card_amt:"))
async def cb_card_amt(call: CallbackQuery, state: FSMContext) -> None:
    _, _, telco, amt_str = call.data.split(":")
    await state.update_data(card_telco=telco, card_amount=int(amt_str))
    await state.set_state(CardDepositStates.waiting_serial)
    await call.message.answer(f"✍️ Nhập <b>Số Serial</b> thẻ {esc(telco)} ({fmt_vnd(int(amt_str))}):")
    await call.answer()


@router.message(CardDepositStates.waiting_serial)
async def msg_card_serial(message: Message, state: FSMContext) -> None:
    serial = (message.text or "").strip()
    if len(serial) < 5:
        await message.answer("⚠️ Số Serial không hợp lệ, vui lòng nhập lại:")
        return
    await state.update_data(card_serial=serial)
    await state.set_state(CardDepositStates.waiting_code)
    await message.answer("✍️ Nhập <b>Mã thẻ (PIN)</b>:")


@router.message(CardDepositStates.waiting_code)
async def msg_card_code(
    message: Message,
    state: FSMContext,
    db: DatabaseManager,
    payment_service: Any,
) -> None:
    code = (message.text or "").strip()
    if len(code) < 5:
        await message.answer("⚠️ Mã thẻ không hợp lệ, vui lòng nhập lại:")
        return
    data = await state.get_data()
    await state.clear()

    cust = await ensure_customer(db, message.from_user)
    try:
        res = await payment_service.submit_doithe_card(
            customer_id=int(cust["id"]),
            telco=data["card_telco"],
            amount=int(data["card_amount"]),
            serial=data["card_serial"],
            code=code,
        )
        if res["status"] == "success":
            await message.answer(
                f"✅ Nạp thẻ thành công! Mã GD: <code>{res['tx_id']}</code> (+<b>{fmt_vnd(res['credited_amount'])}</b>)",
                reply_markup=back_customer_menu(),
            )
        elif res["status"] == "processing":
            await message.answer(
                f"⏳ Thẻ đang được DOITHE.VN xử lý.\nMã GD: <code>{res['tx_id']}</code>\nHệ thống sẽ tự động thông báo khi có kết quả.",
                reply_markup=back_customer_menu(),
            )
        else:
            await message.answer(
                f"❌ Nạp thẻ thất bại: {esc(res.get('message', 'Lỗi không xác định'))}\nMã GD: <code>{res['tx_id']}</code>",
                reply_markup=back_customer_menu(),
            )
    except Exception as exc:
        await message.answer(f"⚠️ Không thể gửi thẻ: {esc(str(exc))}", reply_markup=back_customer_menu())


@router.callback_query(F.data.startswith("c:dep_amt:"))
async def cb_dep_amt(call: CallbackQuery, db: DatabaseManager, config: BotConfig, approval_bot: Any) -> None:
    amount = int(call.data.split(":")[2])
    await _process_deposit(call.message, call.from_user, amount, db, config, approval_bot)
    await call.answer()


@router.callback_query(F.data == "c:dep_custom")
async def cb_dep_custom(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(DepositStates.waiting_custom_amount)
    await call.message.edit_text("✏️ Nhập số tiền muốn nạp (VNĐ, tối thiểu 10.000):")
    await call.answer()


@router.message(DepositStates.waiting_custom_amount)
async def dep_custom_msg(message: Message, state: FSMContext, db: DatabaseManager, config: BotConfig, approval_bot: Any) -> None:
    raw = (message.text or "").replace(".", "").replace(",", "").strip()
    if not raw.isdigit() or int(raw) < 10000:
        await message.answer("⚠️ Số tiền tối thiểu 10.000đ. Nhập lại:")
        return
    await state.clear()
    await _process_deposit(message, message.from_user, int(raw), db, config, approval_bot)


async def _process_deposit(message: Message, tg_user: Any, amount: int, db: DatabaseManager, config: BotConfig, approval_bot: Any) -> None:
    cust = await ensure_customer(db, tg_user.id, tg_user.username, tg_user.full_name)
    dep = await create_deposit_request(db, config, cust["id"], amount)
    text = (
        "💳 <b>THÔNG TIN NẠP TIỀN</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"Mã GD: <code>{dep['deposit_code']}</code>\n"
        f"Số tiền: <b>{fmt_vnd(amount)}</b>\n"
        f"Nội dung CK: <code>{dep['transfer_content']}</code>\n"
        f"Ngân hàng: {esc(config.bank_code)} - <code>{esc(config.bank_account)}</code>\n"
        f"Chủ TK: {esc(config.bank_account_name)}\n\n"
        "⚠️ Hệ thống duyệt thủ công sau khi kiểm tra sao kê (không tự cộng tiền qua ảnh)."
    )
    if dep["qr_url"]:
        try:
            await message.answer_photo(dep["qr_url"], caption=text, reply_markup=back_customer_menu())
        except Exception:
            await message.answer(text, reply_markup=back_customer_menu())
    else:
        await message.answer(text, reply_markup=back_customer_menu())

    for admin_tg in await _get_approval_targets(db):
        try:
            await approval_bot.send_message(admin_tg, f"💳 Yêu cầu nạp mới <code>{dep['deposit_code']}</code> - <b>{fmt_vnd(amount)}</b> - ND: <code>{dep['transfer_content']}</code>.")
        except Exception:
            pass


@router.callback_query(F.data.startswith("c:orders:"))
async def cb_orders(call: CallbackQuery, db: DatabaseManager) -> None:
    cust = await ensure_customer(db, call.from_user.id, call.from_user.username, call.from_user.full_name)
    conn = await db.connect()
    try:
        cur = await conn.execute(
            "SELECT order_code, order_type, total_amount, status, progress_text FROM orders WHERE customer_id = ? ORDER BY id DESC LIMIT 10;",
            (cust["id"],),
        )
        rows = await cur.fetchall()
    finally:
        await conn.close()

    lines = ["📦 <b>ĐƠN HÀNG CỦA TÔI</b>", "━━━━━━━━━━━━━━━━━━"]
    if not rows:
        lines.append("Bạn chưa có đơn hàng nào.")
    for r in rows:
        lines.append(
            f"• <code>{r['order_code']}</code> | <b>{fmt_vnd(r['total_amount'])}</b> | {ORDER_STATUS_VI.get(r['status'], r['status'])}\n  ↳ {esc(r['progress_text'])}"
        )
    await call.message.edit_text("\n".join(lines), reply_markup=back_customer_menu())
    await call.answer()


@router.callback_query(F.data == "c:support")
async def cb_support(call: CallbackQuery, state: FSMContext) -> None:
    await state.set_state(SupportStates.waiting_message)
    await call.message.edit_text("🎧 <b>LIÊN HỆ HỖ TRỢ</b>\nNhập nội dung cần hỗ trợ:")
    await call.answer()


@router.message(SupportStates.waiting_message)
async def support_msg(message: Message, state: FSMContext, db: DatabaseManager, approval_bot: Any) -> None:
    text = (message.text or "").strip()
    cust = await ensure_customer(db, message.from_user.id, message.from_user.username, message.from_user.full_name)
    ticket_code = f"TK{message.message_id}"
    async with db.transaction() as conn:
        await conn.execute(
            "INSERT INTO support_tickets (ticket_code, customer_id, message) VALUES (?, ?, ?);",
            (ticket_code, cust["id"], text),
        )
    await state.clear()
    await message.answer(f"✅ Đã gửi yêu cầu hỗ trợ <code>{ticket_code}</code>.", reply_markup=back_customer_menu())
    for admin_tg in await _get_approval_targets(db):
        try:
            await approval_bot.send_message(admin_tg, f"🎧 Ticket <code>{ticket_code}</code> từ TG <code>{message.from_user.id}</code>: {esc(text)}")
        except Exception:
            pass


async def _get_approval_targets(db: DatabaseManager) -> list[int]:
    conn = await db.connect()
    try:
        cur = await conn.execute("SELECT telegram_id FROM staff WHERE is_active = 1;")
        return [int(r["telegram_id"]) for r in await cur.fetchall()]
    finally:
        await conn.close()
