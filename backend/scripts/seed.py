"""Seed a local database: built-in profiles and rule sets, the first firm, users and the Horizon pilot client.

    python scripts/seed.py            # idempotent; prints the sign-ins it created
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import create_engine, select, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.ingest.builtins import PROFILES, RULE_SETS  # noqa: E402
from app.models import Client, Firm, Grant, Org, RuleSet, SourceProfile, User  # noqa: E402

DEV_PASSWORD = os.environ.get("MA_SEED_PASSWORD", "ChangeMe-2026!")


def seed(db: Session) -> list[tuple[str, str]]:
    db.execute(text("select set_config('app.platform_admin', 'on', true)"))
    created = []

    for p in PROFILES:
        row = db.scalar(select(SourceProfile).where(SourceProfile.key == p["key"], SourceProfile.firm_id.is_(None)))
        if row is None:
            db.add(SourceProfile(firm_id=None, **p))
        else:
            row.name, row.kind, row.config = p["name"], p["kind"], p["config"]
    for r in RULE_SETS:
        row = db.scalar(select(RuleSet).where(RuleSet.key == r["key"], RuleSet.firm_id.is_(None)))
        if row is None:
            db.add(RuleSet(firm_id=None, **r))
        else:
            row.name, row.config = r["name"], r["config"]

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
    if client is None:
        client = Client(firm_id=firm.id, name="Horizon Tech Trading LLP", state="Karnataka")
        db.add(client)
        db.flush()
        db.add(Org(firm_id=firm.id, client_id=client.id, name="Horizon Tech Trading LLP (Zoho Books)",
                   provider="zoho", external_org_id="60011079555", fy_start_month=4))
    # Staff can prepare and view reco for Horizon, but not approve or export.
    for action in ("view", "prepare"):
        if not db.scalar(select(Grant).where(Grant.user_id == staff.id, Grant.client_id == client.id, Grant.module == "reco", Grant.action == action)):
            db.add(Grant(firm_id=firm.id, user_id=staff.id, client_id=client.id, module="reco", action=action))
    return created


if __name__ == "__main__":
    eng = create_engine(get_settings().database_admin_url)
    with Session(eng) as db:
        made = seed(db)
        db.commit()
    for email, role in made:
        print(f"created {role:15} {email}  password: {DEV_PASSWORD}")
    print("seed done")
