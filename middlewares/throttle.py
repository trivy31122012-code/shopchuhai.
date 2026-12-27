from __future__ import annotations

import time
from typing import Any, Awaitable, Callable
from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, TelegramObject


class ThrottleMiddleware(BaseMiddleware):
    def __init__(self, min_interval: float = 0.8) -> None:
        self.min_interval = min_interval
        self._last_seen: dict[int, float] = {}

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get("event_from_user") or getattr(event, "from_user", None)
        if not user:
            return await handler(event, data)

        now = time.monotonic()
        prev = self._last_seen.get(user.id, 0.0)
        if now - prev < self.min_interval:
            if isinstance(event, CallbackQuery):
                await event.answer("⏳ Thao tác quá nhanh, vui lòng đợi.", show_alert=False)
            return None

        self._last_seen[user.id] = now
        return await handler(event, data)
