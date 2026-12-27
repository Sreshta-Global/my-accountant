"""Request dependencies: current user, tenant scoping and permission checks.

Every API route goes through current_user (which scopes the transaction for
row-level security) and, for client data, through require() which checks the
user x client x module x action grant.
"""

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.db import get_db, set_tenant
from app.core.security import decode_token
from app.models import ACTIONS, MODULES, Client, Grant, User

bearer = HTTPBearer(auto_error=False)


@dataclass
class Ctx:
    db: Session
    user: User
    ip: str | None

    @property
    def firm_id(self) -> int | None:
        return self.user.firm_id

    @property
    def is_platform_admin(self) -> bool:
        return self.user.role == "platform_admin"

    @property
    def is_firm_admin(self) -> bool:
        return self.user.role in ("firm_admin", "platform_admin")


def current_ctx(
    request: Request,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> Ctx:
    uid = decode_token(creds.credentials) if creds else None
    if uid is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    user = db.get(User, uid)
    if not user or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in")
    set_tenant(db, user.firm_id, user.role == "platform_admin")
    return Ctx(db=db, user=user, ip=request.client.host if request.client else None)


def has_permission(ctx: Ctx, client_id: int, module: str, action: str) -> bool:
    assert module in MODULES and action in ACTIONS
    client = ctx.db.get(Client, client_id)  # RLS hides other firms' clients
    if client is None:
        return False
    if ctx.is_platform_admin:
        return True
    if client.firm_id != ctx.user.firm_id:
        return False
    if ctx.is_firm_admin:
        return True
    return (
        ctx.db.scalar(
            select(Grant.id).where(
                Grant.user_id == ctx.user.id,
                Grant.client_id == client_id,
                Grant.module == module,
                Grant.action == action,
            )
        )
        is not None
    )


def require(ctx: Ctx, client_id: int, module: str, action: str) -> None:
    if not has_permission(ctx, client_id, module, action):
        # 404 rather than 403 when the client is invisible, so ids cannot be probed.
        if ctx.db.get(Client, client_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"You do not have {module}:{action} on this client")


# Modules that read client files (uploads, layouts); any of them grants access to the shared file tools.
FILE_MODULES = ("reco", "banking", "bills", "sales", "compliance")


def require_any(ctx: Ctx, client_id: int, action: str, modules: tuple[str, ...] = FILE_MODULES) -> None:
    if not any(has_permission(ctx, client_id, m, action) for m in modules):
        if ctx.db.get(Client, client_id) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Client not found")
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"You do not have {action} permission on this client")


def require_firm_admin(ctx: Ctx = Depends(current_ctx)) -> Ctx:
    if not ctx.is_firm_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Firm admin only")
    return ctx


def visible_client_ids(ctx: Ctx, module: str | None = None, action: str = "view") -> list[int] | None:
    """None means all clients in the firm (admins). module None = view on any module."""
    if ctx.is_firm_admin:
        return None
    q = select(Grant.client_id).where(Grant.user_id == ctx.user.id, Grant.action == action)
    if module:
        q = q.where(Grant.module == module)
    return list(set(ctx.db.scalars(q)))


def with_access(db: Session, client: Client) -> set[int]:
    """The active staff who can open this client."""
    granted = select(Grant.user_id).where(Grant.client_id == client.id, Grant.action == "view")
    return set(db.scalars(select(User.id).where(User.firm_id == client.firm_id, User.is_active, or_(User.role == "firm_admin", User.id.in_(granted)))))
