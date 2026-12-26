"""Queueing Tally requests for a connector and applying what comes back.

Sync from Tally reads the company's groups, then its ledgers, and fills the same tables Zoho's sync
fills: the chart of accounts (ledger_accounts), Deposit To accounts (bank and cash ledgers) and vendors
(Sundry Creditors with their GSTIN). Writing happens only for "post_bill" jobs (app.tally.post), which a person starts after
a preview, and which the connector passes on only when writing was switched on at its install.
"""

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Bill, BillBatch, BooksFile, Customer, DepositAccount, LedgerAccount, Org, TallyConnector, TallyJob, Vendor, ZohoPost
from app.tally import books, xmlio

ONLINE = timedelta(minutes=3)     # a connector heard from within this is "online"
COMPANIES_EVERY = timedelta(minutes=1)   # how often a connector is asked which companies its Tally has open
WRITES = ("post_bill", "post_sale", "post_eco", "create_ledger")
STUCK = timedelta(minutes=15)     # a job running longer than this is given up


def now() -> datetime:
    return datetime.now(timezone.utc)


def online(c: TallyConnector) -> bool:
    return bool(c.last_seen_at and not c.revoked_at and now() - c.last_seen_at < ONLINE)


def connectors(db: Session, firm_id: int) -> list[TallyConnector]:
    return list(db.scalars(select(TallyConnector).where(TallyConnector.firm_id == firm_id, TallyConnector.revoked_at.is_(None))
                           .order_by(TallyConnector.last_seen_at.desc().nulls_last())))


def _key(name: str | None) -> str:
    return " ".join((name or "").split()).casefold()


def has_open(c: TallyConnector, company: str | None) -> bool:
    """The connector's Tally had this company loaded at its latest company list."""
    k = _key(company)
    return bool(k) and any(_key(x.get("name")) == k for x in (c.companies or []))


def holders(db: Session, org: Org) -> list[TallyConnector]:
    """Every online connector whose Tally has the org's company open (multi-user Tally: often several PCs at once)."""
    return [c for c in connectors(db, org.firm_id) if online(c) and has_open(c, org.tally_company)]


def holder(db: Session, org: Org) -> TallyConnector | None:
    """An online connector whose Tally has the org's company open: the only kind that is given that company's work.

    Each staff PC can run its own connector beside its own Tally, so a password-protected company is opened (with its
    password) only on the PC of the person who works on it, and its work never goes to another PC or to the server."""
    hs = holders(db, org)
    return next((c for c in hs if (c.status or {}).get("writes")), hs[0] if hs else None)  # one that may post, if any


def connector_for(db: Session, org: Org) -> TallyConnector | None:
    """Where to queue the org's work: the connector that has its company open, else the one heard from most recently.
    Queuing there is only a hint: next_job hands a company's job only to a connector that has that company open."""
    h = holder(db, org)
    if h:
        return h
    cs = connectors(db, org.firm_id)
    for c in cs:
        if has_open(c, org.tally_company):
            return c
    return cs[0] if cs else None


def waiting(db: Session, org_id: int) -> int:
    return len(list(db.scalars(select(TallyJob.id).where(TallyJob.org_id == org_id, TallyJob.status == "queued"))))


def queue(db: Session, c: TallyConnector, kind: str, xml: str, org_id: int | None = None, user_id: int | None = None) -> TallyJob:
    j = TallyJob(firm_id=c.firm_id, connector_id=c.id, org_id=org_id, kind=kind, request_xml=xml, created_by=user_id)
    db.add(j)
    db.flush()
    return j


def pending(db: Session, connector_id: int | None, kind: str | None = None, org_id: int | None = None) -> list[TallyJob]:
    """Unfinished jobs of a connector; for an org, its unfinished jobs on any connector (they move to whichever has it open)."""
    q = select(TallyJob).where(TallyJob.status.in_(("queued", "running")))
    if connector_id is not None and not org_id:
        q = q.where(TallyJob.connector_id == connector_id)
    if kind:
        q = q.where(TallyJob.kind == kind)
    if org_id:
        q = q.where(TallyJob.org_id == org_id)
    return list(db.scalars(q))


def ask_companies(db: Session, c: TallyConnector) -> None:
    if not pending(db, c.id, "companies"):
        queue(db, c, "companies", xmlio.companies_request())


def start_sync(db: Session, org: Org, c: TallyConnector, user_id: int | None) -> list[TallyJob]:
    if pending(db, None, org_id=org.id):
        return pending(db, None, org_id=org.id)
    return [queue(db, c, "groups", xmlio.groups_request(org.tally_company), org.id, user_id),
            queue(db, c, "ledgers", xmlio.ledgers_request(org.tally_company), org.id, user_id)]


def months(frm: date, to: date) -> list[tuple[date, date]]:
    out, a = [], frm.replace(day=1)
    while a <= to:
        nxt = date(a.year + (a.month == 12), a.month % 12 + 1, 1)
        out.append((max(a, frm), min(nxt - timedelta(days=1), to)))
        a = nxt
    return out


def start_vouchers(db: Session, org: Org, c: TallyConnector, frm: date, to: date, user_id: int | None) -> list[TallyJob]:
    """Read the vouchers of frm..to, a month a job, after a Sync from Tally (which tells party, tax and line ledgers apart)."""
    if pending(db, None, org_id=org.id):
        return pending(db, None, org_id=org.id)
    jobs = start_sync(db, org, c, user_id)
    for a, b in months(frm, to):
        jobs.append(queue(db, c, "vouchers", xmlio.vouchers_request(org.tally_company, a.strftime("%Y%m%d"), b.strftime("%Y%m%d")),
                          org.id, user_id))
        jobs[-1].summary = {"from": a.isoformat(), "to": b.isoformat()}
    return jobs


def _primary(db: Session, org_id: int) -> dict[str, str]:
    j = db.scalar(select(TallyJob).where(TallyJob.org_id == org_id, TallyJob.kind == "ledgers", TallyJob.status == "done")
                  .order_by(TallyJob.id.desc()).limit(1))
    return dict((j.summary or {}).get("primary") or {}) if j else {}


def _parties(db: Session, org_id: int) -> dict[str, dict]:
    return {v.name: {"gstin": v.gstin or "", "gst_type": v.gst_treatment, "state": v.place}
            for v in db.scalars(select(Vendor).where(Vendor.org_id == org_id))}


def keep_vouchers(db: Session, org: Org, j: TallyJob, vouchers: list[dict]) -> dict:
    """A month of vouchers kept as books files (one per kind), replacing what an earlier read of that month kept."""
    from app.audit.registers import LABEL, READER

    frm, to = date.fromisoformat(j.summary["from"]), date.fromisoformat(j.summary["to"])
    built = books.build(vouchers, _primary(db, org.id), _parties(db, org.id))
    for f in db.scalars(select(BooksFile).where(BooksFile.org_id == org.id, BooksFile.date_from == frm, BooksFile.date_to == to)):
        if (f.data or {}).get("source") == "tally":
            db.delete(f)
    counts = {}
    for kind, items in built.items():
        key = "entries" if kind == "itcledger" else "payments" if kind.endswith("payment") else "docs"
        data = {key: items, "gaps": [], "skipped": {}, "reader": READER, "source": "tally", "voucher_job": j.id}
        if kind == "itcledger":
            data["ledgers"] = sorted({e["ledger"] for e in items})
        if not items and kind == "itcledger":
            continue
        db.add(BooksFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind=kind,
                         filename=f"From Tally: {org.tally_company} {frm:%b-%Y}"[:255], upload_id=None, date_from=frm, date_to=to,
                         count=len(items), data=data, warnings=[], uploaded_by=j.created_by))
        counts[kind] = len(items)
    from app.audit.registers import VOUCHER

    raw = books.ledger_lines(vouchers, _primary(db, org.id))
    db.add(BooksFile(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, kind=VOUCHER,
                     filename=f"From Tally: {org.tally_company} {frm:%b-%Y}"[:255], upload_id=None, date_from=frm, date_to=to, count=len(raw),
                     data={"vouchers": raw, "reader": READER, "source": "tally", "voucher_job": j.id}, warnings=[], uploaded_by=j.created_by))
    counts[VOUCHER] = len(raw)
    db.flush()
    prim = _primary(db, org.id)
    return {"from": j.summary["from"], "to": j.summary["to"], "vouchers": len(vouchers), "kept": counts,
            "unclassified": sum(1 for v in vouchers if not books.kind_of(v, prim)), "ledgers_known": len(prim),
            **books.describe(vouchers, prim)}


def next_job(db: Session, c: TallyConnector) -> TallyJob | None:
    for j in db.scalars(select(TallyJob).where(TallyJob.connector_id == c.id, TallyJob.status == "running")):
        if j.started_at and now() - j.started_at > STUCK:
            j.status, j.error, j.finished_at = "failed", "No answer from the connector in time.", now()
            if j.kind == "create_ledger":
                _ledger_done(db, j, "No answer from the connector in time. Check Tally, then press Sync from Tally.")
            if j.kind in ("post_bill", "post_sale", "post_eco"):
                _post_done(db, j, None, "No answer from the connector in time. Check the voucher in Tally; posting again is safe, "
                                        "since Tally takes a document only once.")
    from sqlalchemy import update

    skip: set[int] = set()
    while (j := take(db, c, skip)) is not None:
        # claim it in one conditional UPDATE, so two PCs with the same company open never both take the same job
        won = db.execute(update(TallyJob).where(TallyJob.id == j.id, TallyJob.status == "queued")
                         .values(connector_id=c.id, status="running", started_at=now())).rowcount
        if won:
            db.refresh(j)
            return j
        skip.add(j.id)
    return None


def take(db: Session, c: TallyConnector, skip: set[int] | None = None) -> TallyJob | None:
    """The next job this connector may run: its own company-list requests first, then the oldest queued job of a company
    its Tally has open, whichever connector it was queued on. A company's job never goes to a connector without it open;
    it waits until some connector's Tally has the company loaded."""
    own = db.scalar(select(TallyJob).where(TallyJob.connector_id == c.id, TallyJob.status == "queued", TallyJob.org_id.is_(None))
                    .order_by(TallyJob.id).limit(1))
    if own:
        return own
    if not c.companies:
        return None
    for j in db.scalars(select(TallyJob).where(TallyJob.firm_id == c.firm_id, TallyJob.status == "queued", TallyJob.org_id.is_not(None))
                        .order_by(TallyJob.id)):
        if skip and j.id in skip:
            continue
        if j.kind in WRITES and (c.status or {}).get("writes") is False:
            continue  # posting waits for a connector installed with posting allowed
        org = db.get(Org, j.org_id)
        if org is not None and has_open(c, org.tally_company):
            return j
    return None


def finish(db: Session, j: TallyJob, ok: bool, body_b64: str | None, error: str | None) -> None:
    """Read the connector's answer for one job and apply it."""
    j.finished_at = now()
    org = db.get(Org, j.org_id) if j.org_id else None
    text = ""
    if j.kind in ("post_bill", "post_sale", "post_eco"):
        return _finish_post(db, j, ok, body_b64, error)
    if j.kind == "create_ledger":
        return _finish_ledger(db, j, ok, body_b64, error)
    try:
        if not ok:
            raise xmlio.TallyError(error or "The connector could not reach Tally.")
        text = xmlio.decode(body_b64 or "")
        root = xmlio.parse(text)
        xmlio.check(root)
        if j.kind == "companies":
            c = db.get(TallyConnector, j.connector_id)
            c.companies, c.companies_at = xmlio.read_companies(root), now()
            j.summary = {"companies": len(c.companies)}
            if not c.companies:  # keep the start of Tally's answer, to tell "no company open" from an answer we didn't read
                j.summary["raw"], j.summary["raw_chars"] = text[:4000], len(text)
        elif j.kind == "groups":
            j.summary = {"groups": xmlio.read_groups(root)}
        elif j.kind == "ledgers":
            groups = {}
            g = db.scalar(select(TallyJob).where(TallyJob.org_id == j.org_id, TallyJob.kind == "groups", TallyJob.status == "done")
                          .order_by(TallyJob.id.desc()).limit(1))
            if g and g.summary:
                groups = g.summary.get("groups") or {}
            rows = xmlio.read_ledgers(root)
            j.summary = apply_ledgers(db, org, rows, groups)
            j.summary["primary"] = {r["name"]: (r["primary"] or groups.get(r["parent"] or "", r["parent"] or "")).strip().lower()
                                    for r in rows}
            j.summary["raw"], j.summary["raw_chars"] = text[:4000], len(text)  # a sample of Tally's answer, for diagnosis
            org.tally_sync = {"at": now().isoformat(), **{k: v for k, v in j.summary.items() if not k.startswith("raw") and k != "primary"}}
            from app.bills import service as bs

            bs.refresh_org(db, org.id)  # suppliers just read from Tally are picked on draft bills that had none
            from app.sales import service as ss

            ss.refresh_org(db, org.id)  # and customers on draft sales invoices
        elif j.kind == "vouchers":
            vs = xmlio.read_vouchers(root)
            j.summary = keep_vouchers(db, org, j, vs)
            if not vs:
                j.summary["raw"], j.summary["raw_chars"] = text[:4000], len(text)
        j.status = "done"
    except (xmlio.TallyError, ValueError, SyntaxError) as e:  # ParseError is a SyntaxError
        j.status, j.error = "failed", str(e)[:2000]
        if text:
            j.summary = {**(j.summary or {}), "raw": text[:4000], "raw_chars": len(text)}
            m = __import__("re").search(r"line (\d+)", str(e))
            if m:  # the lines around where reading stopped
                lines = text.splitlines()
                n = int(m.group(1))
                j.summary["raw_at_error"] = "\n".join(lines[max(0, n - 6):n + 5])[:4000]
        if org is not None and j.kind in ("groups", "ledgers"):
            org.tally_sync = {**(org.tally_sync or {}), "error": j.error, "error_at": now().isoformat()}
    db.flush()


def _type(primary: str | None) -> str | None:
    return xmlio.PRIMARY_TYPE.get((primary or "").strip().lower())


def apply_ledgers(db: Session, org: Org, ledgers: list[dict], groups: dict[str, str]) -> dict:
    accounts = {a.name: a for a in db.scalars(select(LedgerAccount).where(LedgerAccount.org_id == org.id))}
    by_ext = {a.external_account_id: a for a in accounts.values() if a.external_account_id}
    deps = {d.name: d for d in db.scalars(select(DepositAccount).where(DepositAccount.org_id == org.id))}
    vendors = {v.name: v for v in db.scalars(select(Vendor).where(Vendor.org_id == org.id))}
    customers = {x.name: x for x in db.scalars(select(Customer).where(Customer.org_id == org.id))}
    added = updated = dep_added = ven_added = cus_added = cus_seen = 0
    seen = set()
    for r in ledgers:
        primary = r["primary"] or groups.get(r["parent"] or "", r["parent"])
        t = _type(primary)
        if t == "Accounts Payable":  # a supplier: goes to vendors, not the chart of accounts
            v = vendors.get(r["name"])
            if v is None:
                v = Vendor(firm_id=org.firm_id, org_id=org.id, name=r["name"][:200])
                db.add(v)
                vendors[v.name] = v
                ven_added += 1
            v.external_contact_id = (r["guid"] or "")[:60] or v.external_contact_id
            if r["gstin"]:
                v.gstin, v.pan = r["gstin"], r["gstin"][2:12]
            elif r.get("pan") and len(r["pan"]) == 10:
                v.pan = r["pan"]
            if r.get("gst_type"):
                v.gst_treatment = r["gst_type"][:60]
            if r.get("state"):
                v.place = r["state"][:60]
            continue
        if t == "Accounts Receivable":  # a customer (Sundry Debtors): to the customer list, not the chart of accounts
            cus_seen += 1
            cu = customers.get(r["name"])
            if cu is None:
                cu = Customer(firm_id=org.firm_id, org_id=org.id, name=r["name"][:200])
                db.add(cu)
                customers[cu.name] = cu
                cus_added += 1
            cu.external_contact_id = (r["guid"] or "")[:60] or cu.external_contact_id
            cu.is_active = True
            if r["gstin"]:
                cu.gstin, cu.pan = r["gstin"], r["gstin"][2:12]
            elif r.get("pan") and len(r["pan"]) == 10:
                cu.pan = r["pan"]
            if r.get("gst_type"):
                cu.gst_treatment = r["gst_type"][:60]
            if r.get("state"):
                cu.place = r["state"][:60]
            continue
        a = by_ext.get(r["guid"]) or accounts.get(r["name"])
        if a is None:
            a = LedgerAccount(firm_id=org.firm_id, org_id=org.id, name=r["name"][:200])
            db.add(a)
            accounts[a.name] = a
            added += 1
        else:
            updated += 1
        a.name, a.account_type, a.parent, a.is_active = r["name"][:200], t, (r["parent"] or None), True
        a.external_account_id = (r["guid"] or "")[:60] or None
        seen.add(a.name)
        if t in ("Bank", "Cash"):
            d = deps.get(r["name"])
            if d is None:
                d = DepositAccount(firm_id=org.firm_id, org_id=org.id, name=r["name"][:200])
                db.add(d)
                deps[d.name] = d
                dep_added += 1
            d.account_type, d.external_account_id, d.is_active = t, a.external_account_id, True
    gone = 0
    for a in accounts.values():
        if a.name not in seen and a.external_account_id and a.is_active:
            a.is_active, gone = False, gone + 1
    db.flush()
    return {"accounts": len(seen), "added": added, "updated": updated, "deactivated": gone,
            "deposit_accounts_added": dep_added, "vendors": sum(1 for r in ledgers if _type(r["primary"] or groups.get(r["parent"] or "", r["parent"])) == "Accounts Payable"),
            "vendors_added": ven_added, "customers": cus_seen, "customers_added": cus_added}


# ---- posting bills -----------------------------------------------------------------------
REFUSED_HELP = ("The connector on the Tally PC is set to read only. To let it post, run install.cmd again on that PC and answer "
                "Yes to \"Allow posting into Tally\" (or: powershell -ExecutionPolicy Bypass -File .\\install.ps1 -AllowWrites).")


def start_bill_posts(db: Session, org: Org, c: TallyConnector, bills: list[Bill], user_id: int) -> list[dict]:
    """Queue one Import job per bill that is ready, each with its row in the posts log (status posting until Tally answers)."""
    from sqlalchemy.exc import IntegrityError

    from app.tally import post as tp

    plans = {p.bill_id: p for p in tp.plan(db, org, bills)}
    out = []
    for b in bills:
        p = plans[b.id]
        if p.problem or p.done:
            out.append({"bill_id": b.id, "label": p.label, "result": "skipped", "message": p.problem or "Already posted"})
            continue
        xml = tp.import_xml(org.tally_company, [tp.voucher_xml(b, p, tp.party_of(db, b))])
        try:
            with db.begin_nested():
                row = ZohoPost(firm_id=b.firm_id, client_id=b.client_id, org_id=b.org_id, entity_type="bill", entity_id=b.id,
                               action=tp.ACTION, status="posting", posted_by=user_id,
                               request={"how": "connector", "remote_id": tp.remote_id(b), "voucher_type": p.vtype,
                                        "company": org.tally_company, "entries": [{**e, "amount": str(e["amount"])} for e in p.entries]})
                db.add(row)
                db.flush()
        except IntegrityError:
            out.append({"bill_id": b.id, "label": p.label, "result": "skipped", "message": "Already being posted"})
            continue
        j = queue(db, c, "post_bill", xml, org.id, user_id)
        j.summary = {"bill_id": b.id, "post_id": row.id}
        out.append({"bill_id": b.id, "label": p.label, "result": "queued", "job_id": j.id})
    db.flush()
    return out


def start_sale_posts(db: Session, org: Org, c: TallyConnector, invs: list, user_id: int) -> list[dict]:
    """Sales: one Import job per invoice / credit note that is ready, logged like bills (entity sales_invoice, action tally)."""
    from sqlalchemy.exc import IntegrityError

    from app.tally import post as tp
    from app.tally import sales_post as sp

    plans = {p.bill_id: p for p in sp.plan(db, org, invs)}
    out = []
    for inv in invs:
        p = plans[inv.id]
        if p.problem or p.done:
            out.append({"id": inv.id, "label": p.label, "result": "skipped", "message": p.problem or "Already posted"})
            continue
        xml = tp.import_xml(org.tally_company, [sp.voucher_xml(inv, p, sp.party_of(db, inv))])
        try:
            with db.begin_nested():
                row = ZohoPost(firm_id=inv.firm_id, client_id=inv.client_id, org_id=inv.org_id, entity_type=sp.ENTITY, entity_id=inv.id,
                               action=tp.ACTION, status="posting", posted_by=user_id,
                               request={"how": "connector", "remote_id": sp.remote_id(inv), "voucher_type": p.vtype,
                                        "company": org.tally_company, "entries": [{**e, "amount": str(e["amount"])} for e in p.entries]})
                db.add(row)
                db.flush()
        except IntegrityError:
            out.append({"id": inv.id, "label": p.label, "result": "skipped", "message": "Already being posted"})
            continue
        j = queue(db, c, "post_sale", xml, org.id, user_id)
        j.summary = {"sale_id": inv.id, "post_id": row.id}
        out.append({"id": inv.id, "label": p.label, "result": "queued", "job_id": j.id})
    db.flush()
    return out


def start_eco_posts(db: Session, org: Org, c: TallyConnector, items: list, user_id: int) -> list[dict]:
    """Marketplace settlements: one Import job per voucher that is ready (app.tally.eco_post), logged in zoho_posts."""
    from sqlalchemy.exc import IntegrityError

    from app.tally import eco_post as ep
    from app.tally import post as tp

    out = []
    for it in items:
        if it.problem or it.done or not it.entries:
            out.append({"id": it.id, "label": it.label, "result": "skipped", "message": it.problem or "Already posted"})
            continue
        xml = tp.import_xml(org.tally_company, [ep.voucher_xml(org.firm_id, it)])
        req = {"how": "connector", "remote_id": it.remote_id(org.firm_id), "voucher_type": it.vtype, "company": org.tally_company,
               "amount": str(it.amount), "entries": [{k: str(v) if k == "amount" else v for k, v in e.items() if k != "bills"} for e in it.entries]}
        if it.kind == "receipt":
            req["alloc"] = it.alloc
        elif it.kind == "billpay":
            req.update(it.alloc)
        try:
            with db.begin_nested():
                row = ZohoPost(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, entity_type=it.entity_type,
                               entity_id=it.entity_id, action=it.log_action, status="posting", posted_by=user_id, request=req)
                db.add(row)
                db.flush()
        except IntegrityError:
            out.append({"id": it.id, "label": it.label, "result": "skipped", "message": "Already being posted"})
            continue
        j = queue(db, c, "post_eco", xml, org.id, user_id)
        j.summary = {"eco": it.id, "post_id": row.id, **({"payout_id": it.entity_id} if it.kind == "receipt" else {})}
        out.append({"id": it.id, "label": it.label, "result": "queued", "job_id": j.id})
    db.flush()
    return out


def _post_done(db: Session, j: TallyJob, voucher_id: str | None, error: str | None, response: dict | None = None) -> None:
    s = j.summary or {}
    row = db.get(ZohoPost, s.get("post_id")) if s.get("post_id") else None
    bill = db.get(Bill, s.get("bill_id")) if s.get("bill_id") else None
    if row is not None and row.status == "posting":
        row.response = response
        if error:
            row.status, row.error = "failed", error[:2000]
        else:
            row.status, row.zoho_id = "posted", (voucher_id or (row.request or {}).get("remote_id") or "")[:60]
    if bill is not None and not error:
        bill.status = "posted"
        b = db.get(BillBatch, bill.batch_id)
        if b is not None:
            from app.bills import service as bs

            bs.stats(db, b)
    if s.get("payout_id") and not error:
        from app.models import EcoPayout

        p = db.get(EcoPayout, s["payout_id"])
        if p is not None and p.status == "approved":
            p.status = "posted"
    if s.get("sale_id") and not error:
        from app.models import SalesBatch, SalesInvoice
        from app.sales import service as ss

        inv = db.get(SalesInvoice, s["sale_id"])
        if inv is not None:
            inv.status = "posted"
            sb = db.get(SalesBatch, inv.batch_id)
            if sb is not None:
                ss.stats(db, sb)


def _finish_post(db: Session, j: TallyJob, ok: bool, body_b64: str | None, error: str | None) -> None:
    from app.tally import post as tp

    text = ""
    try:
        if not ok:
            msg = error or "The connector could not reach Tally."
            raise xmlio.TallyError(REFUSED_HELP if "Refused by the connector" in msg else msg)
        text = xmlio.decode(body_b64 or "")
        r = tp.read_result(xmlio.parse(text))
        if r["errors"] or r["exceptions"] or not (r["created"] or r["altered"] or r["combined"]):
            why = "; ".join(r["lines"]) or f"Tally didn't take the voucher (created {r['created']}, errors {r['errors']})."
            if not r["created"] and not r["errors"] and r["ignored"]:
                why = "Tally ignored the voucher; it may already be there. " + why
            raise xmlio.TallyError(why)
        j.summary = {**(j.summary or {}), "result": r}
        j.status = "done"
        _post_done(db, j, r["voucher_id"], None, r)
    except (xmlio.TallyError, ValueError, SyntaxError) as e:
        j.status, j.error = "failed", str(e)[:2000]
        j.summary = {**(j.summary or {}), **({"raw": text[:4000]} if text else {})}
        _post_done(db, j, None, j.error, {"raw": text[:4000]} if text else None)
    db.flush()


# ---- supplier ledgers created from Bills ------------------------------------------------------
def create_vendors(db: Session, org: Org, c: TallyConnector, b: BillBatch, asks: list[dict], user_id: int) -> list[dict]:
    """asks: [{gstin?, name, bill_ids?}]. A supplier already in the app's list from Tally (by GSTIN, else exact name) is just
    picked on the bills; otherwise one Import job per supplier creates its ledger under Sundry Creditors. Once Tally answers,
    the supplier is added to the vendor list and picked on those bills."""
    from sqlalchemy.exc import IntegrityError

    from app.bills.gstr2b import clean_gstin
    from app.export.sales_batch import NAMES
    from app.tally import post as tp

    vendors = db.scalars(select(Vendor).where(Vendor.org_id == org.id, Vendor.is_active)).all()
    by_gstin = {v.gstin: v for v in vendors if v.gstin}
    by_name = {v.name.strip().lower(): v for v in vendors}
    drafts = db.scalars(select(Bill).where(Bill.batch_id == b.id, Bill.status == "draft")).all()
    out = []
    for a in asks:
        g, name = clean_gstin(a.get("gstin")), (a.get("name") or "").strip()[:200]
        ids = [x.id for x in drafts if x.vendor_id is None and ((g and clean_gstin(x.vendor_gstin) == g) or x.id in set(a.get("bill_ids") or []))]
        res = {"gstin": g, "name": name}
        v = by_gstin.get(g) if g else None
        if v is None and name.lower() in by_name and (not g or not by_name[name.lower()].gstin):
            v = by_name[name.lower()]
        if v is not None:
            n = _pick(db, v, ids)
            out.append({**res, "result": "found", "vendor_id": v.id, "bills": n, "message": f"Already in Tally as {v.name}; picked on the bills"})
            continue
        if not name:
            out.append({**res, "result": "skipped", "message": "Type the supplier's name"})
            continue
        if name.lower() in by_name:
            out.append({**res, "result": "skipped", "message": f"Tally already has a ledger named {name} ({by_name[name.lower()].gstin}). "
                                                              "Change the name if it's a different supplier"})
            continue
        action = f"tally:{g or name.lower()}"[:40]
        try:
            with db.begin_nested():
                row = ZohoPost(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, entity_type="vendor", entity_id=org.id,
                               action=action, status="posting", posted_by=user_id, request={"how": "connector", "name": name, "gstin": g})
                db.add(row)
                db.flush()
        except IntegrityError:
            out.append({**res, "result": "skipped", "message": "Already sent to Tally; press Sync from Tally if it doesn't show"})
            continue
        state = NAMES.get(g[:2]) if g else None
        j = queue(db, c, "create_ledger", tp.ledger_xml(org.tally_company, name, g, state), org.id, user_id)
        j.summary = {"post_id": row.id, "name": name, "gstin": g, "state": state, "bill_ids": ids}
        out.append({**res, "result": "queued", "bills": len(ids), "message": "Sent to Tally; picked on the bills once Tally creates it"})
    db.flush()
    return out


def create_customers(db: Session, org: Org, c: TallyConnector, b, asks: list[dict], user_id: int) -> list[dict]:
    """Sales: asks [{gstin?, name, invoice_ids?}]. A customer already in the app's list from Tally (by GSTIN, else exact name)
    is just picked on the invoices; otherwise one Import job per customer creates its ledger under Sundry Debtors. Once Tally
    answers, the customer is added to the customer list and picked on those invoices."""
    from sqlalchemy.exc import IntegrityError

    from app.bills.gstr2b import clean_gstin
    from app.export.sales_batch import NAMES
    from app.models import SalesInvoice
    from app.tally import post as tp

    customers = db.scalars(select(Customer).where(Customer.org_id == org.id, Customer.is_active)).all()
    by_gstin = {x.gstin: x for x in customers if x.gstin}
    by_name = {x.name.strip().lower(): x for x in customers}
    drafts = db.scalars(select(SalesInvoice).where(SalesInvoice.batch_id == b.id, SalesInvoice.status == "draft")).all()
    out = []
    for a in asks:
        g, name = clean_gstin(a.get("gstin")), (a.get("name") or "").strip()[:200]
        want = set(a.get("invoice_ids") or [])
        ids = [x.id for x in drafts if x.customer_id is None and ((g and clean_gstin(x.customer_gstin) == g) or x.id in want)]
        res = {"gstin": g, "name": name}
        cu = by_gstin.get(g) if g else None
        if cu is None and name.lower() in by_name and (not g or not by_name[name.lower()].gstin):
            cu = by_name[name.lower()]
        if cu is not None:
            n = _pick_inv(db, cu, ids)
            out.append({**res, "result": "found", "customer_id": cu.id, "invoices": n, "message": f"Already in Tally as {cu.name}; picked on the invoices"})
            continue
        if not name:
            out.append({**res, "result": "skipped", "message": "Type the customer's name"})
            continue
        if name.lower() in by_name:
            out.append({**res, "result": "skipped", "message": f"Tally already has a ledger named {name} ({by_name[name.lower()].gstin}). "
                                                              "Change the name if it's a different customer"})
            continue
        action = f"tally:{g or name.lower()}"[:40]
        try:
            with db.begin_nested():
                row = ZohoPost(firm_id=org.firm_id, client_id=org.client_id, org_id=org.id, entity_type="customer", entity_id=org.id,
                               action=action, status="posting", posted_by=user_id, request={"how": "connector", "name": name, "gstin": g})
                db.add(row)
                db.flush()
        except IntegrityError:
            out.append({**res, "result": "skipped", "message": "Already sent to Tally; press Sync from Tally if it doesn't show"})
            continue
        state = NAMES.get(g[:2]) if g else None
        j = queue(db, c, "create_ledger", tp.ledger_xml(org.tally_company, name, g, state, "Sundry Debtors"), org.id, user_id)
        j.summary = {"post_id": row.id, "party": "customer", "name": name, "gstin": g, "state": state, "invoice_ids": ids}
        out.append({**res, "result": "queued", "invoices": len(ids), "message": "Sent to Tally; picked on the invoices once Tally creates it"})
    db.flush()
    return out


def _pick_inv(db: Session, cu: Customer, invoice_ids: list[int]) -> int:
    from app.models import SalesInvoice

    n = 0
    for iid in invoice_ids:
        x = db.get(SalesInvoice, iid)
        if x is not None and x.status == "draft" and x.customer_id is None:
            x.customer_id, n = cu.id, n + 1
    db.flush()
    return n


def _customer_done(db: Session, j: TallyJob, row) -> None:
    from app.models import SalesBatch, SalesInvoice
    from app.sales import service as ss

    s = j.summary or {}
    org = db.get(Org, j.org_id)
    cu = db.scalar(select(Customer).where(Customer.org_id == org.id, Customer.name == s["name"]))
    if cu is None:
        g = s.get("gstin")
        cu = Customer(firm_id=org.firm_id, org_id=org.id, name=s["name"], gstin=g, pan=g[2:12] if g else None,
                      gst_treatment="Regular" if g else "Unregistered/Consumer", place=s.get("state"),
                      external_contact_id=f"tally:{s['name']}"[:60], is_active=True)  # Sync from Tally puts the ledger's GUID here
        db.add(cu)
        db.flush()
    cu.is_active = True
    if row is not None:
        row.zoho_id = str(cu.id)
    _pick_inv(db, cu, s.get("invoice_ids") or [])
    for bid in {x.batch_id for x in (db.get(SalesInvoice, i) for i in s.get("invoice_ids") or []) if x}:
        sb = db.get(SalesBatch, bid)
        ss.refresh(db, sb)
        ss.mark_duplicates(db, sb)
        ss.stats(db, sb)


def _pick(db: Session, v: Vendor, bill_ids: list[int]) -> int:
    n = 0
    for bid in bill_ids:
        x = db.get(Bill, bid)
        if x is not None and x.status == "draft" and x.vendor_id is None:
            x.vendor_id, n = v.id, n + 1
    db.flush()
    return n


def _ledger_done(db: Session, j: TallyJob, error: str | None, response: dict | None = None) -> None:
    s = j.summary or {}
    row = db.get(ZohoPost, s.get("post_id")) if s.get("post_id") else None
    if row is not None and row.status == "posting":
        row.response = response
        row.status, row.error = ("failed", error[:2000]) if error else ("posted", None)
    if error:
        return
    if s.get("party") == "customer":
        _customer_done(db, j, row)
        return
    org = db.get(Org, j.org_id)
    v = db.scalar(select(Vendor).where(Vendor.org_id == org.id, Vendor.name == s["name"]))
    if v is None:
        g = s.get("gstin")
        v = Vendor(firm_id=org.firm_id, org_id=org.id, name=s["name"], gstin=g, pan=g[2:12] if g else None,
                   gst_treatment="Regular" if g else "Unregistered/Consumer", place=s.get("state"),
                   external_contact_id=f"tally:{s['name']}"[:60], is_active=True)  # Sync from Tally puts the ledger's GUID here
        db.add(v)
        db.flush()
    v.is_active = True
    if row is not None:
        row.zoho_id = str(v.id)
    _pick(db, v, s.get("bill_ids") or [])
    for bid in {db.get(Bill, x).batch_id for x in s.get("bill_ids") or [] if db.get(Bill, x)}:
        from app.bills import service as bs

        bb = db.get(BillBatch, bid)
        bs.refresh(db, bb)
        bs.stats(db, bb)


def _finish_ledger(db: Session, j: TallyJob, ok: bool, body_b64: str | None, error: str | None) -> None:
    from app.tally import post as tp

    text = ""
    try:
        if not ok:
            msg = error or "The connector could not reach Tally."
            raise xmlio.TallyError(REFUSED_HELP if "Refused by the connector" in msg else msg)
        text = xmlio.decode(body_b64 or "")
        r = tp.read_result(xmlio.parse(text))
        exists = any("already exist" in x.lower() or "duplicate" in x.lower() for x in r["lines"])
        if not exists and (r["errors"] or r["exceptions"] or not (r["created"] or r["altered"] or r["combined"])):
            raise xmlio.TallyError("; ".join(r["lines"]) or f"Tally didn't create the ledger (created {r['created']}, errors {r['errors']}).")
        j.summary = {**(j.summary or {}), "result": r}
        j.status = "done"
        _ledger_done(db, j, None, r)
    except (xmlio.TallyError, ValueError, SyntaxError) as e:
        j.status, j.error = "failed", str(e)[:2000]
        j.summary = {**(j.summary or {}), **({"raw": text[:4000]} if text else {})}
        _ledger_done(db, j, j.error, {"raw": text[:4000]} if text else None)
    db.flush()
