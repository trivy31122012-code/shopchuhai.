# CHÚ HẢI ROBLOX – Hệ thống Telegram Shop 3 Bot (Hoàn chỉnh)

## Thành phần
1. **BOT 1 (Khách hàng):** `/start`, mua acc Roblox (chống trùng, giữ kho an toàn), cày thuê Blox Fruits & Steal a Egg (đúng 4 ô: username + 3 ghi chú riêng biệt), đặt lịch thu trái Blox Fruits, nạp tiền QR (duyệt tay), đơn hàng của tôi, tài khoản & giao dịch, hỗ trợ.
2. **BOT 2 (Duyệt đơn):** dashboard lấy từ DB, nhận thông báo đơn/nạp/thu trái mới, duyệt/từ chối đơn, duyệt/từ chối nạp tiền, duyệt lịch thu trái, nhắn khách, lịch sử duyệt.
3. **BOT 3 (Quản lý):** dashboard tổng quan, quản lý đơn (tạo đơn thủ công, cập nhật tiến độ, hoàn thành, hủy), quản lý khách hàng (khóa/mở khóa, gửi tin), quản lý sản phẩm & kho acc, quản lý lịch thu trái & đổi lịch, quản lý nhân viên & RBAC, thống kê, lịch sử hoạt động.

## Chạy trên Windows (Python 3.12)
```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy .env.example .env
# Sửa .env điền 3 token và SUPER_ADMIN_IDS
py -3.12 main.py
```
