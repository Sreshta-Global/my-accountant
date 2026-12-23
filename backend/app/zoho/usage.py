"""How many Zoho API calls the app has made for a company today, against the allowance on the company's Zoho plan.

Zoho counts calls per organization per day. Every call the app makes (sync, posting, audit reads) is counted here in
memory and saved on the org row by the long readers; a run that reads documents one by one may use what is left of
the day's allowance after keeping RESERVE back for Zoho's own screens, other integrations and the app's posting.
Without an allowance set, a run stops at DEFAULT_RUN calls, as before.
"""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

DEFAULT_RUN = 1500  # per run when the company's allowance isn't set (Zoho's smallest paid plans allow 2,000 a day)
RESERVE = 0.10  # share of the day's allowance never used by a reading run
IST = timezone(timedelta(hours=5, minutes=30))

_lock = threading.Lock()
_used: dict[tuple[int, str], int] = {}


def today() -> str:
    return datetime.now(IST).date().isoformat()


def add(org_id: int | None, n: int = 1) -> None:
    if not org_id:
        return
    with _lock:
        k = (org_id, today())
        _used[k] = _used.get(k, 0) + n


def limit_of(org) -> int | None:
    v = (getattr(org, "zoho_calls", None) or {}).get("limit")
    return int(v) if v else None


def used_today(org) -> int:
    saved = getattr(org, "zoho_calls", None) or {}
    stored = int(saved.get("used") or 0) if saved.get("day") == today() else 0
    with _lock:
        mem = _used.get((org.id, today()), 0)
    return max(stored, mem)


def run_budget(org) -> int:
    """Calls a reading run may make now."""
    lim = limit_of(org)
    if not lim:
        return DEFAULT_RUN
    return max(0, int(lim * (1 - RESERVE)) - used_today(org))


def save(org) -> None:
    """Keep today's count on the org row (survives a restart); the caller commits. Other keys kept on the row (a limit or the ITC
    ledger mapping set while a run was going) are read fresh, so the run doesn't put back what it loaded."""
    from sqlalchemy import select
    from sqlalchemy.orm import object_session
    from sqlalchemy.orm.exc import UnmappedInstanceError

    from app.models import Org

    try:
        s = object_session(org)
    except UnmappedInstanceError:  # a stand-in, not an Org row
        s = None
    fresh = s.execute(select(Org.zoho_calls).where(Org.id == org.id)).scalar() if s is not None and org.id else None
    cur = dict(fresh if fresh is not None else (getattr(org, "zoho_calls", None) or {}))
    cur.update({"day": today(), "used": used_today(org)})
    org.zoho_calls = cur


def status(org) -> dict:
    lim = limit_of(org)
    return {"limit": lim, "used_today": used_today(org), "reserve": RESERVE,
            "run_budget": run_budget(org), "default_run": DEFAULT_RUN}
