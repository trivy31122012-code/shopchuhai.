from __future__ import annotations

import html


def esc(text: str | None) -> str:
    return html.escape(text or "")


def fmt_vnd(amount: int | float | None) -> str:
    val = int(amount or 0)
    return f"{val:,}".replace(",", ".") + "đ"


ORDER_STATUS_VI = {
    "pending_payment": "Chờ thanh toán",
    "pending_approval": "Chờ duyệt",
    "approved": "Đã duyệt",
    "processing": "Đang xử lý",
    "completed": "Hoàn thành",
    "rejected": "Đã từ chối",
    "cancelled": "Đã hủy",
}

ACCOUNT_STATUS_VI = {
    "available": "Còn hàng",
    "reserved": "Đang giữ",
    "sold": "Đã bán",
}

FRUIT_STATUS_VI = {
    "pending_approval": "Chờ duyệt",
    "approved": "Đã duyệt",
    "awaiting_customer_confirm": "Chờ xác nhận lịch",
    "schedule_confirmed": "Đã xác nhận lịch",
    "in_progress": "Đang thực hiện",
    "completed": "Hoàn thành",
    "cancelled": "Đã hủy",
    "rejected": "Đã từ chối",
}

ROLE_VI = {
    "super_admin": "Admin chính",
    "manager": "Quản lý",
    "order_staff": "Nhân viên xử lý đơn",
    "fruit_staff": "Nhân viên thu trái",
}
