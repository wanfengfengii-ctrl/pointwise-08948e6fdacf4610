from inspection.recheck import inspect_sheet
from orders.issue import get_sheet_order
from wire import Conflict


def require_delivery_eligibility(db, press, order_id):
    result = inspect_sheet(db, press, get_sheet_order(db, order_id))
    if not result.accepted:
        raise Conflict('incomplete_sheet')
    return result
