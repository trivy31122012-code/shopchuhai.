from __future__ import annotations

from datetime import datetime
from pathlib import Path
import sqlite3
from database.connection import DatabaseManager


def create_backup_sync(db_path: Path, backups_dir: Path, keep_count: int = 14) -> Path:
    backups_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    target = backups_dir / f"chu_hai_roblox_{stamp}.db"

    src = sqlite3.connect(db_path)
    dst = sqlite3.connect(target)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    backups = sorted(backups_dir.glob("chu_hai_roblox_*.db"), reverse=True)
    for old_file in backups[keep_count:]:
        old_file.unlink(missing_ok=True)

    return target


async def create_backup(db: DatabaseManager, backups_dir: Path, keep_count: int = 14) -> Path:
    return create_backup_sync(db.db_path, backups_dir, keep_count)
