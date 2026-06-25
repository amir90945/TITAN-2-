from aiogram.fsm.state import State, StatesGroup


class PurchaseStates(StatesGroup):
    waiting_discount_code = State()
    choosing_payment = State()
    waiting_receipt = State()


class WalletStates(StatesGroup):
    waiting_topup_amount = State()
    waiting_topup_receipt = State()


class TicketStates(StatesGroup):
    waiting_subject = State()
    waiting_message = State()
    waiting_reply = State()


class AdminStates(StatesGroup):
    waiting_card_number = State()
    waiting_card_holder = State()
    waiting_product_title = State()
    waiting_product_volume = State()
    waiting_product_price = State()
    waiting_edit_price = State()
    waiting_stock_links = State()
    waiting_ticket_reply = State()
    waiting_user_query = State()
    waiting_message_user_query = State()
    waiting_personal_message = State()
    waiting_discount_target = State()
    waiting_discount_lookup = State()
