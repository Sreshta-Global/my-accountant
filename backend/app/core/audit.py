"""Audit log writer.

Every change calls audit() inside the same database transaction as the change
itself, so an action cannot be committed without its audit line (and a failed
action leaves no audit line behind).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.models import AuditEvent, User


def _jsonable(v: Any) -> Any:
    if isinstance(v, dict):
        return {k: _jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_jsonable(x) for x in v]
    if isinstance(v, Decimal):
        return str(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    return v


def audit(
    db: Session,
    actor: User | None,
    action: str,
    entity_type: str,
    entity_id: Any = None,
    *,
    firm_id: int | None = None,
    client_id: int | None = None,
    org_id: int | None = None,
    before: dict | None = None,
    after: dict | None = None,
    ip: str | None = None,
) -> AuditEvent:
    ev = AuditEvent(
        firm_id=firm_id if firm_id is not None else (actor.firm_id if actor else None),
        client_id=client_id,
        org_id=org_id,
        user_id=actor.id if actor else None,
        user_email=actor.email if actor else None,
        action=action,
        entity_type=entity_type,
        entity_id=None if entity_id is None else str(entity_id),
        before=_jsonable(before),
        after=_jsonable(after),
        ip=ip,
    )
    db.add(ev)
    db.flush()
    return ev
