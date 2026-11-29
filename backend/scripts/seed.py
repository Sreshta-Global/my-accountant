"""Seed a local database: built-in profiles and rule sets, the first firm and its users. No clients:
companies are added in Admin, or from the firm's Zoho Books organizations.

    python scripts/seed.py            # idempotent; prints the sign-ins it created
    python scripts/seed.py --demo     # also the Horizon demo client (used by the tests)
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.ingest.builtins import PROFILES, RETIRED_KEYS, RULE_SETS  # noqa: E402
from app.models import Client, DepositAccount, Firm, Grant, Org, RecoSession, RuleSet, SourceProfile, User  # noqa: E402
from scripts.presets.horizon import DEPOSIT_ACCOUNTS_HORIZON, PROFILES_HORIZON, RULE_SETS_HORIZON  # noqa: E402

# Retired built-in key -> key of the Horizon preset that replaces it.
RETIRED_TO_PRESET = {"horizon_daily_billing": "horizon_daily_billing", "paytm_settlement": "horizon_paytm", "horizon_paytm": "horizon_paytm"}

DEV_PASSWORD = os.environ.get("MA_SEED_PASSWORD", "ChangeMe-2026!")


def seed(db: Session, demo: bool = False) -> list[tuple[str, str]]:
    db.execute(text("select set_config('app.platform_admin', 'on', true)"))
    created = []

    firm = db.scalar(select(Firm).where(Firm.slug == "sreshta"))
    if firm is None:
        firm = Firm(name="Sreshta Business Finance Advisory LLP", slug="sreshta", primary_color="#1F4E79")
        db.add(firm)
        db.flush()

    def user(email, name, role, firm_id):
        u = db.scalar(select(User).where(User.email == email))
        if u is None:
            u = User(email=email, name=name, role=role, firm_id=firm_id, password_hash=hash_password(DEV_PASSWORD))
            db.add(u)
            db.flush()
            created.append((email, role))
        return u

    user("platform@myaccountant.local", "Platform Admin", "platform_admin", None)
    user("admin@sreshta.local", "Firm Admin", "firm_admin", firm.id)
    staff = user("staff@sreshta.local", "Reco Staff", "member", firm.id)

    client = db.scalar(select(Client).where(Client.firm_id == firm.id, Client.name == "Horizon Tech Trading LLP"))
    if client is None and demo:
        client = Client(firm_id=firm.id, name="Horizon Tech Trading LLP", state="Karnataka")
        db.add(client)
        db.flush()
        db.add(Org(firm_id=firm.id, client_id=client.id, name="Horizon Tech Trading LLP (Zoho Books)",
                   provider="zoho", external_org_id="60011079555", fy_start_month=4))
    db.flush()
    org = (client.orgs[0] if client.orgs else db.scalar(select(Org).where(Org.client_id == client.id))) if client else None
    _upsert_settings(db, firm, client, org)

    if client and demo:
        # Staff can prepare and view reco, banking and bills for the demo client, but not approve or export.
        for module in ("reco", "banking", "bills"):
            for action in ("view", "prepare"):
                if not db.scalar(select(Grant).where(Grant.user_id == staff.id, Grant.client_id == client.id, Grant.module == module, Grant.action == action)):
                    db.add(Grant(firm_id=firm.id, user_id=staff.id, client_id=client.id, module=module, action=action))
    return created


def _referenced(db, model, row_id: int) -> bool:
    cols = (RecoSession.left_profile_id, RecoSession.right_profile_id, RecoSession.zoho_profile_id) if model is SourceProfile else (RecoSession.ruleset_id,)
    return any(db.scalar(select(RecoSession.id).where(c == row_id).limit(1)) for c in cols)


def _upsert_settings(db: Session, firm: Firm, client: Client | None, org: Org | None) -> None:
    # Retired Horizon-flavoured built-ins: hand them to the Horizon client if a session uses them, else drop them.
    for model, keys in ((SourceProfile, RETIRED_KEYS["profiles"]), (RuleSet, RETIRED_KEYS["rule_sets"])):
        for row in db.scalars(select(model).where(model.firm_id.is_(None), model.key.in_(keys))):
            if client and _referenced(db, model, row.id) and row.key in RETIRED_TO_PRESET:
                row.firm_id, row.client_id, row.key = firm.id, client.id, RETIRED_TO_PRESET[row.key]
            else:
                if model is SourceProfile:
                    for d in db.scalars(select(DepositAccount).where(DepositAccount.default_profile_id == row.id)):
                        d.default_profile_id = None
                db.delete(row)
    db.flush()

    def upsert(model, items, firm_id, client_id):
        for it in items:
            row = db.scalar(select(model).where(model.key == it["key"], model.firm_id.is_(firm_id) if firm_id is None else model.firm_id == firm_id,
                                                model.client_id.is_(client_id) if client_id is None else model.client_id == client_id))
            if row is None:
                db.add(model(firm_id=firm_id, client_id=client_id, **it))
            else:
                for k, v in it.items():
                    setattr(row, k, v)
        db.flush()

    upsert(SourceProfile, PROFILES, None, None)
    upsert(RuleSet, RULE_SETS, None, None)
    if client is None:  # Horizon's own layouts only exist for a Horizon client
        return
    upsert(SourceProfile, PROFILES_HORIZON, firm.id, client.id)
    upsert(RuleSet, RULE_SETS_HORIZON, firm.id, client.id)
    for name, default_key in DEPOSIT_ACCOUNTS_HORIZON:
        prof = db.scalar(select(SourceProfile).where(SourceProfile.key == default_key, SourceProfile.client_id == client.id)) if default_key else None
        acc = db.scalar(select(DepositAccount).where(DepositAccount.org_id == org.id, DepositAccount.name == name))
        if acc is None:
            db.add(DepositAccount(firm_id=firm.id, org_id=org.id, name=name, default_profile_id=prof.id if prof else None))
        elif prof and acc.default_profile_id is None:
            acc.default_profile_id = prof.id


if __name__ == "__main__":
    eng = create_engine(get_settings().database_admin_url)
    with Session(eng) as db:
        made = seed(db, demo="--demo" in sys.argv)
        db.commit()
    for email, role in made:
        print(f"created {role:15} {email}  password: {DEV_PASSWORD}")
    print("seed done")
