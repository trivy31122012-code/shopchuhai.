from __future__ import annotations

from enum import StrEnum
from database.connection import DatabaseManager


class StaffRole(StrEnum):
    SUPER_ADMIN = "super_admin"
    MANAGER = "manager"
    ORDER_STAFF = "order_staff"
    FRUIT_STAFF = "fruit_staff"


ROLE_PERMISSIONS: dict[StaffRole, set[str]] = {
    StaffRole.SUPER_ADMIN: {"*"},
    StaffRole.MANAGER: {
        "view_dashboard",
        "approve_orders",
        "approve_deposits",
        "manage_orders",
        "manage_customers",
        "manage_products",
        "manage_accounts",
        "manage_fruits",
        "manage_schedules",
        "view_stats",
    },
    StaffRole.ORDER_STAFF: {
        "view_dashboard",
        "approve_orders",
        "manage_orders",
        "update_order_progress",
    },
    StaffRole.FRUIT_STAFF: {
        "view_dashboard",
        "approve_fruits",
        "manage_fruits",
        "manage_schedules",
    },
}


async def get_staff_role(
    db: DatabaseManager,
    telegram_id: int,
    super_admin_ids: set[int],
) -> StaffRole | None:
    if telegram_id in super_admin_ids:
        return StaffRole.SUPER_ADMIN

    conn = await db.connect()
    try:
        cur = await conn.execute(
            "SELECT role, is_active FROM staff WHERE telegram_id = ?;",
            (telegram_id,),
        )
        row = await cur.fetchone()
        if not row or not row["is_active"]:
            return None
        return StaffRole(row["role"])
    finally:
        await conn.close()


def has_permission(role: StaffRole | None, permission: str) -> bool:
    if role is None:
        return False
    perms = ROLE_PERMISSIONS[role]
    return "*" in perms or permission in perms
