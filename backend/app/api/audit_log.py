from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select

from app.core.deps import Ctx, current_ctx, require
from app.models import AuditEvent

router = APIRouter(prefix="/api", tags=["audit"])


@router.get("/audit")
def list_audit(client_id: int | None = None, action: str | None = None, entity_type: str | None = None,
               entity_id: str | None = None, limit: int = 100, offset: int = 0, ctx: Ctx = Depends(current_ctx)):
    """Firm admins see the whole firm; other users only clients they can view."""
    q = select(AuditEvent)
    if client_id is not None:
        require(ctx, client_id, "reco", "view")
        q = q.where(AuditEvent.client_id == client_id)
    elif not ctx.is_firm_admin:
        raise HTTPException(403, "Pick a client")
    if action:
        q = q.where(AuditEvent.action.startswith(action))
    if entity_type:
        q = q.where(AuditEvent.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditEvent.entity_id == entity_id)
    total = ctx.db.scalar(select(func.count()).select_from(q.subquery()))
    rows = ctx.db.scalars(q.order_by(AuditEvent.id.desc()).limit(min(limit, 500)).offset(offset))
    return {
        "total": total,
        "events": [
            {"id": e.id, "at": e.at.isoformat(), "user": e.user_email, "action": e.action, "entity_type": e.entity_type,
             "entity_id": e.entity_id, "client_id": e.client_id, "org_id": e.org_id, "before": e.before, "after": e.after, "ip": e.ip}
            for e in rows
        ],
    }
