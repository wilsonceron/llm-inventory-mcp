from tool_errors import BusinessError
from secrets import token_urlsafe
from threading import Lock
from time import monotonic

_pending = {}
_lock = Lock()


def review(user, plan, confirm, preview_id):
    with _lock:
        now = monotonic()
        for key in list(_pending):
            if _pending[key][0] <= now:
                del _pending[key]
        if confirm is False and preview_id is None:
            if len(_pending) >= 1024:
                raise BusinessError("PREVIEW_LIMIT")
            key = token_urlsafe(32)
            _pending[key] = (now + 300, user, plan)
            return {"status": "preview", "preview_id": key, "expires_in": 300, **plan}
        entry = _pending.get(preview_id)
        if confirm is not True or not entry or entry[1:] != (user, plan):
            raise BusinessError("INVALID_CONFIRMATION")
        del _pending[preview_id]
