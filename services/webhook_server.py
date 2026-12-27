from __future__ import annotations

import hmac
import logging
from aiohttp import web

from config import BotConfig
from services.payment_service import PaymentService

logger = logging.getLogger("webhook_server")


def create_webhook_app(config: BotConfig, payment_service: PaymentService) -> web.Application:
    app = web.Application()

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True})

    async def sepay_webhook(request: web.Request) -> web.Response:
        if not config.sepay_api_key:
            logger.error("SEPAY_API_KEY is not configured")
            return web.json_response({"success": False, "message": "Webhook not configured"}, status=503)

        auth_header = request.headers.get("Authorization", "")
        if not auth_header.startswith("Apikey "):
            return web.json_response({"success": False, "message": "Unauthorized"}, status=401)

        provided_key = auth_header[7:].strip()
        if not hmac.compare_digest(provided_key, config.sepay_api_key):
            return web.json_response({"success": False, "message": "Unauthorized"}, status=401)

        try:
            payload = await request.json()
        except Exception:
            return web.json_response({"success": False, "message": "Invalid JSON"}, status=400)

        result = await payment_service.process_sepay_webhook(payload)
        logger.info("SePay webhook processed: %s", result)
        return web.json_response({"success": True, "result": result})

    async def doithe_callback(request: web.Request) -> web.Response:
        try:
            if request.content_type == "application/json":
                payload = await request.json()
            else:
                post_data = await request.post()
                payload = dict(post_data)
        except Exception:
            return web.json_response({"success": False, "message": "Invalid payload"}, status=400)

        result = await payment_service.process_doithe_callback(payload)
        status_code = 401 if result.get("status") == "invalid_sign" else 200
        return web.json_response({"success": status_code == 200, "result": result}, status=status_code)

    app.router.add_get("/health", health)
    app.router.add_post("/webhooks/sepay", sepay_webhook)
    app.router.add_post("/webhooks/doithe", doithe_callback)
    return app
