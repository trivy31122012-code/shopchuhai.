from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class ServiceOrderStates(StatesGroup):
    waiting_roblox_username = State()
    waiting_note_1 = State()
    waiting_note_2 = State()
    waiting_note_3 = State()


class FruitRequestStates(StatesGroup):
    waiting_fruit_name = State()
    waiting_quantity = State()
    waiting_roblox_username = State()
    waiting_date = State()
    waiting_slot = State()
    waiting_note = State()


class DepositStates(StatesGroup):
    waiting_custom_amount = State()


class SupportStates(StatesGroup):
    waiting_message = State()


class ApprovalStates(StatesGroup):
    waiting_reject_order_reason = State()
    waiting_reject_deposit_reason = State()
    waiting_reply_customer_text = State()
    waiting_fruit_schedule_date = State()
    waiting_fruit_schedule_slot = State()


class ManagementStates(StatesGroup):
    waiting_add_product_data = State()
    waiting_add_account_data = State()
    waiting_add_staff_data = State()
    waiting_order_progress = State()
    waiting_customer_notify = State()
    waiting_manual_order_data = State()
    waiting_add_fruit_data = State()
    waiting_add_fruit_photo = State()


class CardDepositStates(StatesGroup):
    waiting_serial = State()
    waiting_code = State()
