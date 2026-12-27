from __future__ import annotations

from typing import Any, Awaitable, Callable
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from database.connection import DatabaseManager
from services.rbac import StaffRole, get_staff_role


class StaffAuthMiddleware(BaseMiddleware):
    def __init__(
        self,
        db: DatabaseManager,
        super_admin_ids: set[int],
        allowed_roles: set[StaffRole] | None = None,
    ) -> None:
        self.db = db
        self.super_admin_ids = super_admin_ids
        self.allowed_roles = allowed_roles

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user") or getattr(event, "from_user", None)
        if not user:
            return None

        role = await get_staff_role(self.db, user.id, self.super_admin_ids)
        if role is None or (self.allowed_roles is not None and role not in self.allowed_roles):
            text = "⛔ Bạn không có quyền truy cập bot nội bộ này."
            if isinstance(event, Message):
                await event.answer(text)
            elif isinstance(event, CallbackQuery):
                await event.answer(text, show_alert=True)
            return None

        data["staff_role"] = role
        return await handler(event, data)
