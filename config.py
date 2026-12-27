from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _parse_int_list(raw: str | None) -> set[int]:
    if not raw:
        return set()
    result: set[int] = set()
    for part in raw.split(","):
        part = part.strip()
        if part.isdigit():
            result.add(int(part))
    return result


@dataclass(frozen=True)
class BotConfig:
    customer_token: str
    approval_token: str
    management_token: str
    super_admin_ids: set[int]
    db_path: Path
    logs_dir: Path
    backups_dir: Path
    assets_dir: Path
    bank_code: str
    bank_account: str
    bank_account_name: str
    deposit_prefix: str
    captcha_ttl_seconds: int
    captcha_max_attempts: int
    rate_limit_seconds: float
    backup_interval_hours: int
    backup_keep_count: int
    log_level: str
    webhook_host: str
    webhook_port: int
    sepay_api_key: str
    sepay_bank_account: str
    doithe_api_url: str
    doithe_partner_id: str
    doithe_partner_key: str
    doithe_callback_url: str


def load_config() -> BotConfig:
    db_raw = os.getenv("DB_PATH", "database/chu_hai_roblox.db")
    db_path = Path(db_raw) if Path(db_raw).is_absolute() else BASE_DIR / db_raw

    config = BotConfig(
        customer_token=os.getenv("CUSTOMER_BOT_TOKEN", "").strip(),
        approval_token=os.getenv("APPROVAL_BOT_TOKEN", "").strip(),
        management_token=os.getenv("MANAGEMENT_BOT_TOKEN", "").strip(),
        super_admin_ids=_parse_int_list(os.getenv("SUPER_ADMIN_IDS")),
        db_path=db_path,
        logs_dir=BASE_DIR / "logs",
        backups_dir=BASE_DIR / "backups",
        assets_dir=BASE_DIR / "assets",
        bank_code=os.getenv("BANK_CODE", "MB").strip(),
        bank_account=os.getenv("BANK_ACCOUNT", "").strip(),
        bank_account_name=os.getenv("BANK_ACCOUNT_NAME", "CHU HAI ROBLOX").strip(),
        deposit_prefix=os.getenv("DEPOSIT_PREFIX", "CHHNAP").strip(),
        captcha_ttl_seconds=int(os.getenv("CAPTCHA_TTL_SECONDS", "180")),
        captcha_max_attempts=int(os.getenv("CAPTCHA_MAX_ATTEMPTS", "3")),
        rate_limit_seconds=float(os.getenv("RATE_LIMIT_SECONDS", "0.8")),
        backup_interval_hours=int(os.getenv("BACKUP_INTERVAL_HOURS", "6")),
        backup_keep_count=int(os.getenv("BACKUP_KEEP_COUNT", "14")),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        webhook_host=os.getenv("WEBHOOK_HOST", "0.0.0.0").strip(),
        webhook_port=int(os.getenv("PORT", os.getenv("WEBHOOK_PORT", "8080"))),
        sepay_api_key=os.getenv("SEPAY_API_KEY", "").strip(),
        sepay_bank_account=os.getenv("SEPAY_BANK_ACCOUNT", os.getenv("BANK_ACCOUNT", "")).strip(),
        doithe_api_url=os.getenv("DOITHE_API_URL", "https://doithe.vn/chargingws/v2").strip(),
        doithe_partner_id=os.getenv("DOITHE_PARTNER_ID", "").strip(),
        doithe_partner_key=os.getenv("DOITHE_PARTNER_KEY", "").strip(),
        doithe_callback_url=os.getenv("DOITHE_CALLBACK_URL", "").strip(),
    )

    for folder in (
        config.db_path.parent,
        config.logs_dir,
        config.backups_dir,
        config.assets_dir / "banners",
        config.assets_dir / "products",
        config.assets_dir / "icons",
    ):
        folder.mkdir(parents=True, exist_ok=True)

    return config
