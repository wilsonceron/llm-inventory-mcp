from functools import wraps
import logging


class BusinessError(ValueError):
    pass


_MESSAGES = {
    "INVALID_QUANTITY": "Enter an integer from 1 to 2147483647.",
    "BALANCE_OVERFLOW": "The final balance cannot exceed 2147483647 units.",
    "ACCESS_DENIED": "Access denied.",
    "INVALID_REQUEST_ID": "request_id must be a lowercase UUIDv4.",
    "DUPLICATE_REQUEST": "Request already processed.",
    "BALANCE_CONFLICT": "Balance changed. Request a new preview.",
    "INVALID_ITEM_IDENTITY": "Provide the item ID and exact name.",
    "INVALID_ITEM": "Invalid or inactive item. Check stock again.",
    "EMPTY_DESTINATION": "Empty destination.",
    "INVALID_ORIGIN": "Omit the destination for a stock write-off.",
    "PREVIEW_LIMIT": "Preview limit reached.",
    "INVALID_CONFIRMATION": "Invalid confirmation. Request a new preview.",
    "INTERNAL_ERROR": "Could not complete the operation.",
    "UNCERTAIN": "Outcome uncertain. Check history before retrying.",
}


def error_response(exc, outcome=None):
    code = "INTERNAL_ERROR"
    if outcome == "UNCERTAIN":
        code = "UNCERTAIN"
    elif isinstance(exc, BusinessError) and exc.args and exc.args[0] in _MESSAGES:
        code = exc.args[0]
    return {"status": "error", "code": code, "message": _MESSAGES[code]}


def protect_tool(func):
    @wraps(func)
    def guarded(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except Exception as exc:
            return error_response(exc)
    return guarded


def cleanup(action):
    try:
        action()
    except Exception:
        logging.getLogger(__name__).error("Database session cleanup failed")
