"""Ready messages for WhatsApp: their wording, WhatsApp's approval through MSG91, and filling them in."""

import re
import secrets
from datetime import timedelta

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import decrypt
from app.models import WaAccount, WaTemplate, utcnow

CREATE = "https://api.msg91.com/api/v5/whatsapp/client-panel-template/"
ASK = "https://control.msg91.com/api/v5/whatsapp/get-template-client/"
EVERY = timedelta(seconds=60)
BLANK = re.compile(r"\[([^\[\]\n]{1,60})\]")
SAMPLES = {"name": "Amit Shah", "company": "Sample Industries", "staff": "Priya Nair", "firm": "Sample and Associates"}  # filled by the app
EXAMPLES = {"what do you need?": "Bank statement, current account", "for which period?": "November 2026", "what is pending?": "Bank statement for November 2026",
            "which return?": "GSTR-3B", "about what?": "your GST return for November 2026"}
FIRST = [  # what a firm starts with; every word can be changed
    ("Documents needed", "Ask for a document for a period",
     "Dear [Name], we need this for [Company]: [What do you need?], for [For which period?]. You can send it here as a PDF or photo.\n\nFrom [Staff], [Firm]. Thank you."),
    ("Reminder", "Something asked earlier is still pending",
     "Dear [Name], this is a reminder for [Company]. We are still waiting for: [What is pending?]. Please send it here so that we can complete the work in time.\n\nFrom [Staff], [Firm]. Thank you."),
    ("Return filed", "Tell the client that a return is completed",
     "Dear [Name], the return [Which return?] of [Company] for [For which period?] has been filed. Reply here if you need a copy.\n\nFrom [Staff], [Firm]. Thank you."),
    ("Please reply here", "Ask the client to continue the chat",
     "Dear [Name], we would like to write to you about [About what?] for [Company]. Please reply to this message so that we can continue here.\n\nFrom [Staff], [Firm]. Thank you."),
]


def all_of(db: Session, firm_id: int) -> list[WaTemplate]:
    q = select(WaTemplate).where(WaTemplate.firm_id == firm_id).order_by(WaTemplate.id)
    return list(db.scalars(q))


def begin(db: Session, firm_id: int) -> None:
    if not db.scalar(select(WaTemplate.id).where(WaTemplate.firm_id == firm_id).limit(1)):
        for title, hint, body in FIRST:
            db.add(WaTemplate(firm_id=firm_id, title=title, hint=hint, body=body))
            db.flush()


def blanks(body: str) -> list[str]:
    """What is filled in, in order, each once."""
    out: dict[str, str] = {}
    for b in BLANK.findall(body):
        out.setdefault(b.strip().lower(), b.strip())
    return list(out.values())


def check(body: str) -> str:
    body = re.sub(r"\n{3,}", "\n\n", body.replace("\r", "")).strip()
    if not 20 <= len(body) <= 900:
        raise HTTPException(400, "Write between 20 and 900 letters")
    if "{{" in body or "}}" in body:
        raise HTTPException(400, "Use square brackets for what is filled in, like [Name]")
    if BLANK.match(body) or re.search(r"\]\s*[.!,]?\s*$", body):
        raise HTTPException(400, "WhatsApp wants words before the first and after the last [blank]. End with something like: Thank you.")
    if re.search(r"\]\s*\[", body):
        raise HTTPException(400, "Put a word between two [blanks]")
    if len(blanks(body)) > 8:
        raise HTTPException(400, "At most 8 [blanks]")
    return body


def _numbered(body: str) -> tuple[str, list[str]]:
    names = [b.lower() for b in blanks(body)]
    return BLANK.sub(lambda m: "{{%d}}" % (names.index(m[1].strip().lower()) + 1), body), names


def _call(method: str, url: str, a: WaAccount, body: dict | None = None) -> dict:
    try:
        r = httpx.request(method, url, json=body, headers={"authkey": decrypt(a.authkey_enc), "accept": "application/json"}, timeout=20)
        out = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise HTTPException(502, "MSG91 did not answer. Try again in a few minutes.") from e
    out = out if isinstance(out, dict) else {}
    if r.status_code >= 400 or out.get("hasError") or str(out.get("status") or out.get("type") or "").lower() in ("fail", "error"):
        raise HTTPException(502, f"MSG91 answered: {out.get('errors') or out.get('message') or out.get('data') or r.status_code}"[:300])
    return out


def submit(a: WaAccount, t: WaTemplate) -> None:
    text, names = _numbered(check(t.body))
    name = f"{re.sub(r'[^a-z0-9]+', '_', t.title.lower()).strip('_')[:40] or 'message'}_{secrets.token_hex(3)}"
    part = {"type": "BODY", "text": text}
    if names:
        part["example"] = {"body_text": [[SAMPLES.get(n) or EXAMPLES.get(n) or n.rstrip("?").capitalize() for n in names]]}
    _call("POST", CREATE, a, {"integrated_number": a.number, "template_name": name, "language": "en", "category": "UTILITY", "button_url": "false", "components": [part]})
    t.name, t.namespace, t.status, t.reason = name, None, "pending", None


def refresh(db: Session, a: WaAccount, ts: list[WaTemplate]) -> None:
    """Asks which are approved, at most once a minute and only while it matters."""
    mine = {t.name: t for t in ts if t.name and t.status != "draft"}
    late = EVERY if any(t.status == "pending" for t in mine.values()) else timedelta(hours=6)
    if not mine or (a.asked_at and utcnow() - a.asked_at < late):
        return
    a.asked_at = utcnow()
    try:
        rows = _call("GET", ASK + a.number, a).get("data")
    except HTTPException:
        return
    for row in rows if isinstance(rows, list) else []:
        t = mine.get(row.get("name")) if isinstance(row, dict) else None
        lang = next((x for x in row.get("languages") or [] if isinstance(x, dict)), None) if t else None
        if lang is None:
            continue
        now = str(lang.get("status") or "").lower()
        t.namespace = str(lang.get("namespace") or row.get("namespace") or "")[:120] or None
        t.status = "approved" if now == "approved" else "rejected" if now in ("rejected", "paused", "disabled") else "pending"
        why = lang.get("rejection_reason") or lang.get("reason")
        t.reason = (str(why) if why and str(why).upper() != "NONE" else f"WhatsApp has {now} it")[:300] if t.status == "rejected" else None


def fill(t: WaTemplate, given: dict[str, str]) -> tuple[str, list[str]]:
    """The message as it will be read, and its values in order."""
    values = {}
    for b in blanks(t.body):
        v = " ".join(str(given.get(b.lower()) or "").split())[:300]
        if not v:
            raise HTTPException(400, f"Fill in: {b}")
        values[b.lower()] = v
    return BLANK.sub(lambda m: values[m[1].strip().lower()], t.body), list(values.values())
