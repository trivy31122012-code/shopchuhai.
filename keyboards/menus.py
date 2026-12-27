from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def customer_main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🛒 MUA ACC ROBLOX", callback_data="c:acc_list:0")],
            [InlineKeyboardButton(text="⚔️ CÀY THUÊ BLOX FRUITS", callback_data="c:srv:blox_fruits:0")],
            [InlineKeyboardButton(text="🥚 CÀY THUÊ STEAL A EGG", callback_data="c:srv:steal_a_egg:0")],
            [InlineKeyboardButton(text="🍇 ĐẶT LỊCH THU TRÁI", callback_data="c:fruit_start")],
            [InlineKeyboardButton(text="💰 NẠP TIỀN", callback_data="c:deposit_menu")],
            [InlineKeyboardButton(text="📦 ĐƠN HÀNG CỦA TÔI", callback_data="c:orders:0")],
            [
                InlineKeyboardButton(text="👤 TÀI KHOẢN", callback_data="c:profile"),
                InlineKeyboardButton(text="🎧 HỖ TRỢ", callback_data="c:support"),
            ],
        ]
    )


def back_customer_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="c:home")]]
    )


def deposit_amounts_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="20.000đ", callback_data="c:dep_amt:20000"),
                InlineKeyboardButton(text="50.000đ", callback_data="c:dep_amt:50000"),
                InlineKeyboardButton(text="100.000đ", callback_data="c:dep_amt:100000"),
            ],
            [
                InlineKeyboardButton(text="200.000đ", callback_data="c:dep_amt:200000"),
                InlineKeyboardButton(text="500.000đ", callback_data="c:dep_amt:500000"),
            ],
            [InlineKeyboardButton(text="✏️ Nhập số khác", callback_data="c:dep_custom")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="c:home")],
        ]
    )


def approval_main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📦 ĐƠN HÀNG MỚI", callback_data="a:orders:0")],
            [InlineKeyboardButton(text="💰 YÊU CẦU NẠP TIỀN", callback_data="a:deposits:0")],
            [InlineKeyboardButton(text="🍇 YÊU CẦU THU TRÁI", callback_data="a:fruits:0")],
            [InlineKeyboardButton(text="📋 LỊCH SỬ DUYỆT", callback_data="a:logs:0")],
            [InlineKeyboardButton(text="🔄 LÀM MỚI", callback_data="a:home")],
        ]
    )


def order_approval_kb(order_id: int, customer_tg_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ DUYỆT ĐƠN", callback_data=f"a:ord_ok:{order_id}"),
                InlineKeyboardButton(text="❌ TỪ CHỐI", callback_data=f"a:ord_no:{order_id}"),
            ],
            [
                InlineKeyboardButton(text="🔎 CHI TIẾT", callback_data=f"a:ord_info:{order_id}"),
                InlineKeyboardButton(text="💬 NHẮN KHÁCH", callback_data=f"a:msg:{customer_tg_id}"),
            ],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="a:orders:0")],
        ]
    )


def deposit_approval_kb(deposit_id: int, customer_tg_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ DUYỆT NẠP", callback_data=f"a:dep_ok:{deposit_id}"),
                InlineKeyboardButton(text="❌ TỪ CHỐI", callback_data=f"a:dep_no:{deposit_id}"),
            ],
            [InlineKeyboardButton(text="💬 NHẮN KHÁCH", callback_data=f"a:msg:{customer_tg_id}")],
            [InlineKeyboardButton(text="⬅️ QUAY LẠI", callback_data="a:deposits:0")],
        ]
    )


def management_main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="🥚 ĐƠN STEAL A EGG", callback_data="m:orders:service_sae:0"),
                InlineKeyboardButton(text="⚔️ ĐƠN BLOX FRUITS", callback_data="m:orders:service_bf:0"),
            ],
            [InlineKeyboardButton(text="🛒 ĐƠN BÁN ACC", callback_data="m:orders:account:0")],
            [InlineKeyboardButton(text="👥 KHÁCH HÀNG", callback_data="m:customers:0")],
            [InlineKeyboardButton(text="🎮 QUẢN LÝ SẢN PHẨM", callback_data="m:products:0")],
            [InlineKeyboardButton(text="🍇 QUẢN LÝ LỊCH THU TRÁI", callback_data="m:fruits:0")],
            [InlineKeyboardButton(text="💳 GIAO DỊCH", callback_data="m:tx:0")],
            [InlineKeyboardButton(text="👨‍💻 NHÂN VIÊN", callback_data="m:staff:0")],
            [InlineKeyboardButton(text="📊 THỐNG KÊ", callback_data="m:stats")],
            [InlineKeyboardButton(text="⚙️ CÀI ĐẶT", callback_data="m:settings")],
        ]
    )
