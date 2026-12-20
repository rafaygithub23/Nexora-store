"""User-activity tracking and system logging (both stored in the document store)."""
import logging

from flask import g, has_request_context, request, session

from .docstore import docs

logger = logging.getLogger("nexora")


def _actor():
    user = getattr(g, "user", None) if has_request_context() else None
    return user.id if user else None


def track(event, product_id=None, **extra):
    """Record one behaviour event: view, click, search, time_spent, add_to_cart, wishlist, purchase."""
    doc = {
        "type": event,
        "user_id": _actor(),
        "sid": session.get("sid") if has_request_context() else None,
        "path": request.path if has_request_context() else None,
        "product_id": product_id,
    }
    doc.update({k: v for k, v in extra.items() if v is not None})
    docs().insert("activity", doc)


def log_event(level, kind, message, **extra):
    """Write a system / audit log entry (auth, errors, admin actions, slow requests...)."""
    doc = {
        "level": level, "kind": kind, "message": message, "user_id": _actor(),
        "ip": request.remote_addr if has_request_context() else None,
    }
    doc.update(extra)
    docs().insert("logs", doc)
    logger.log(getattr(logging, level.upper(), logging.INFO), "[%s] %s", kind, message)


def recently_viewed(n=6):
    """Most recent distinct products viewed by this user (or this anonymous session)."""
    if _actor():
        filters = {"user_id": _actor(), "type": "view"}
    else:
        filters = {"sid": session.get("sid"), "type": "view"}
    seen = []
    for ev in docs().find("activity", filters, limit=60):
        pid = ev.get("product_id")
        if pid and pid not in seen:
            seen.append(pid)
        if len(seen) == n:
            break
    return seen
