"""What is in a proposal: services, packages, fees and documents. Nothing here reads or writes the database.

A thing that can need documents or wait for another has a key: "svc:registration:3" a service, "grp:a" a group of lines in the
package, "extra:x" an extra of the package."""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from rapidfuzz import fuzz

Line = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
Short = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
Key = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:.-]{1,60}$")]
KeyOrNone = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_:.-]{0,60}$")]
Money = Annotated[Decimal, Field(ge=0, le=Decimal("999999999"), decimal_places=2)]
PAISA = Decimal("0.01")


class M(BaseModel):
    model_config = ConfigDict(extra="ignore")


class Slab(M):
    to: int | None = Field(None, ge=1, le=1000000)  # up to this many; the last one has none
    rate: Money = Decimal(0)


class Fee(M):
    kind: Literal["once", "month", "quarter", "year", "turnover", "employees"] = "once"
    amount: Money = Decimal(0)
    upto: Money = Decimal(1)  # crore, for turnover
    each: Money = Decimal(0)  # for each further crore
    setup: Money = Decimal(0)
    slabs: list[Slab] = Field(default_factory=list, max_length=12)
    note: Short = ""


class Scope(M):
    name: Short = ""
    often: Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] = ""
    lines: list[Line] = Field(default_factory=list, max_length=60)


class SetupDoc(M):
    name: Line
    help: Short = ""
    when: Literal["now", "start"] = "now"  # start = when the monthly work starts
    groups: list[Key] = Field(default_factory=list, max_length=30)  # in a package: which groups need it


class Setup(M):
    """The usual text and fee of a service."""

    scope: list[Scope] = Field(default_factory=list, max_length=20)
    fee: Fee = Field(default_factory=Fee)
    docs: list[SetupDoc] = Field(default_factory=list, max_length=60)
    gives: list[Line] = Field(default_factory=list, max_length=20)  # documents the firm has once this is done
    days: int = Field(15, ge=1, le=1500)


class Own(M):
    """What a service of the firm's own needs beside its set-up. It is not in the tracker."""

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    kind: Literal["onetime", "recurring"] = "recurring"
    task: bool = True  # a task is made in the tracker on acceptance
    gone: bool = False  # deleted, but proposals may still have it


class Service(M):
    ref: Key
    kind: Literal["registration", "onetime", "recurring"]
    name: Short
    scope: list[Scope] = Field(default_factory=list, max_length=20)
    fee: Fee = Field(default_factory=Fee)
    optional: bool = False  # the client may leave it out
    waits: KeyOrNone = ""
    days: int = Field(15, ge=1, le=1500)
    start: date | None = None
    task: bool = True  # only a service of the firm's own can go without a task in the tracker


class PackLine(M):
    key: Key
    name: Line
    on: list[Key] = Field(default_factory=list, max_length=8)
    task: KeyOrNone = ""


class PackTask(M):
    key: Key
    title: Line
    days: int = Field(15, ge=1, le=1500)
    waits: KeyOrNone = ""  # group.task
    due: Literal["days", "agm", "june30"] = "days"  # agm = the last day for the first AGM, june30 = 30 June after the first 31 March
    company: bool = False  # the company is formed by it: its date, CIN and PAN are asked when it is completed


class Group(M):
    key: Key
    name: Line
    lines: list[PackLine] = Field(default_factory=list, max_length=60)
    tasks: list[PackTask] = Field(default_factory=list, max_length=12)


class Option(M):
    key: Key
    name: Line
    about: Short = ""
    fee: Money = Decimal(0)
    best: bool = False
    off: bool = False  # not offered in this proposal


class Extra(M):
    key: Key
    name: Line
    help: Short = ""
    fee: Money = Decimal(0)
    many: bool = False


class Pack(M):
    set_id: int | None = None
    name: Line
    options: list[Option] = Field(min_length=1, max_length=6)
    groups: list[Group] = Field(default_factory=list, max_length=15)
    extras: list[Extra] = Field(default_factory=list, max_length=15)
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] = ""
    excludes: Annotated[str, StringConstraints(strip_whitespace=True, max_length=600)] = ""
    docs: list[SetupDoc] = Field(default_factory=list, max_length=60)
    gives: list[Line] = Field(default_factory=list, max_length=20)


class Doc(M):
    id: Annotated[str, StringConstraints(max_length=320)]
    name: Line
    help: Short = ""
    stage: Annotated[str, StringConstraints(max_length=80)] = "now"  # now, start, or after:<key>
    need: list[Key] = Field(default_factory=list, max_length=60)
    ours: bool = False  # the firm has it or prepares it
    own: bool = False  # added by hand


class Person(M):
    tracker_id: int | None = None
    name: Short = ""
    entity: Short = ""
    contact: Short = ""
    mobile: Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] = ""
    email: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    address: Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)] = ""


class Pages(M):
    intro: bool = True
    scope: bool = True
    docs: bool = True
    payment: bool = True


class Data(M):
    client: Person = Field(default_factory=Person)
    pack: Pack | None = None
    services: list[Service] = Field(default_factory=list, max_length=40)
    docs: list[Doc] = Field(default_factory=list, max_length=120)
    docs_off: list[str] = Field(default_factory=list, max_length=200)
    docs_same: dict[str, str] = Field(default_factory=dict)
    docs_apart: list[str] = Field(default_factory=list, max_length=200)
    terms: list[Line] = Field(default_factory=list, max_length=30)
    remarks: Annotated[str, StringConstraints(strip_whitespace=True, max_length=1500)] = ""
    advance: Literal["none", "half", "full", "amount"] = "half"
    advance_amount: Money = Decimal(0)
    advance_year: bool = False  # the first year of the yearly fees is counted too; on in every new proposal
    gst_rate: Annotated[Decimal, Field(ge=0, le=40, decimal_places=2)] = Decimal(18)
    valid_until: date | None = None
    pages: Pages = Field(default_factory=Pages)


class Choice(M):
    option: KeyOrNone = ""
    extras: dict[Key, Annotated[int, Field(ge=0, le=50)]] = Field(default_factory=dict)
    services: list[Key] = Field(default_factory=list, max_length=40)  # the optional ones that are taken


# ---- what is chosen --------------------------------------------------------------------------------------------------
def offered(d: Data) -> list[Option]:
    return [o for o in d.pack.options if not o.off] if d.pack else []


def tidy(d: Data, c: Choice) -> Choice:
    """The choice with only what is offered. Without a package asked for, the only one on offer is taken."""
    keys = [o.key for o in offered(d)]
    option = c.option if c.option in keys else keys[0] if len(keys) == 1 else ""
    extras = {x.key: min(c.extras.get(x.key, 0), 50 if x.many else 1) for x in (d.pack.extras if d.pack else [])}
    return Choice(option=option, extras={k: n for k, n in extras.items() if n}, services=[s.ref for s in d.services if s.optional and s.ref in c.services])


def taken(d: Data, c: Choice) -> list[Service]:
    return [s for s in d.services if not s.optional or s.ref in c.services]


def sources(d: Data, c: Choice | None = None) -> set[str]:
    """The keys of what is taken; everything on offer when nothing is chosen."""
    out = {f"svc:{s.ref}" for s in (taken(d, c) if c else d.services)}
    if d.pack:
        on = {c.option} if c and c.option else {o.key for o in offered(d)}
        out |= {f"grp:{g.key}" for g in d.pack.groups if any(on & set(x.on) for x in g.lines)}
    return out


# ---- money -----------------------------------------------------------------------------------------------------------
def inr(v: Decimal | int) -> str:
    """₹1,25,000 as it is written here; paise only when there are any."""
    v = Decimal(v).quantize(PAISA, ROUND_HALF_UP)
    whole, _, paise = f"{v:.2f}".partition(".")
    head, tail = whole[:-3], whole[-3:]
    parts = []
    while head:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return "₹" + ",".join([*parts, tail]) + ("" if paise == "00" else f".{paise}")


def crore(v: Decimal) -> str:
    return f"₹{v.normalize():f} crore"


EVERY = {"once": "One time", "month": "Every month", "quarter": "Every quarter", "year": "Every year"}


def fee_rows(f: Fee) -> list[tuple[str, str]]:
    """How it is charged, in words, and how much."""
    rows = [("Set-up, once", inr(f.setup))] if f.setup and f.kind != "once" else []
    if f.kind == "turnover":
        rows.append((f"Every month, turnover up to {crore(f.upto)} a year", inr(f.amount)))
        if f.each:
            rows.append(("For each further crore", "+ " + inr(f.each)))
    elif f.kind == "employees":
        if f.amount:
            rows.append(("Every month, fixed", inr(f.amount)))
        low = 1
        for s in f.slabs:
            rows.append((f"Each employee a month, {f'up to {s.to}' if low == 1 and s.to else f'{low} to {s.to}' if s.to else f'above {low - 1}' if low > 1 else 'any number'}", inr(s.rate)))
            low = (s.to or low) + 1
    else:
        rows.append((EVERY[f.kind], inr(f.amount)))
    return rows


def totals(d: Data, c: Choice) -> dict:
    """once, month, quarter, year; grows = the monthly amount is only where it starts. advance is what is asked on acceptance."""
    out = {k: Decimal(0) for k in ("once", "month", "quarter", "year")}
    grows = False
    parts: list[tuple[str, Decimal]] = []  # what the advance is counted on
    if d.pack:
        parts += [(f"{d.pack.name}, {o.name}", o.fee) for o in offered(d) if o.key == c.option]
        parts += [(x.name + (f" x {n}" if n > 1 else ""), x.fee * n) for x in d.pack.extras if (n := c.extras.get(x.key, 0))]
        out["once"] += sum((v for _, v in parts), Decimal(0))
    for s in taken(d, c):
        f = s.fee
        out["once"] += f.setup if f.kind != "once" else Decimal(0)
        if f.kind in ("turnover", "employees"):
            out["month"] += f.amount
            grows = grows or bool(f.each if f.kind == "turnover" else f.slabs)
        else:
            out[f.kind] += f.amount
        if first := f.amount if f.kind == "once" else f.setup:
            parts.append((s.name if f.kind == "once" else f"{s.name}, set-up", first))
        if d.advance_year and f.kind == "year" and f.amount:
            parts.append((f"{s.name}, first year", f.amount))
    parts = [x for x in parts if x[1]] if d.advance in ("half", "full") else []
    counted = sum((v for _, v in parts), Decimal(0))
    base = {"none": Decimal(0), "half": counted / 2, "full": counted, "amount": d.advance_amount}[d.advance].quantize(PAISA, ROUND_HALF_UP)
    of = "one-time and first-year fees" if any(x.endswith(", first year") for x, _ in parts) else "one-time fees"
    gst = (base * d.gst_rate / 100).quantize(PAISA, ROUND_HALF_UP)
    once_gst = (out["once"] * d.gst_rate / 100).quantize(PAISA, ROUND_HALF_UP)
    return {**out, "grows": grows, "advance": base, "advance_gst": gst, "advance_total": base + gst, "advance_for": {"none": "", "half": f"Half of the {of}", "full": f"The {of}", "amount": "Advance"}[d.advance], "advance_parts": [[x, str(v)] for x, v in parts], "once_gst": once_gst, "once_total": out["once"] + once_gst}


def money_out(t: dict) -> dict:
    return {k: v if isinstance(v, (bool, list)) else str(v) for k, v in t.items()}


# ---- documents -------------------------------------------------------------------------------------------------------
_PEOPLE = {"proprietor", "partner", "director", "promoter", "owner", "member", "applicant", "employer", "shareholder"}
_SKIP = {"of", "the", "each", "every", "all", "a", "an", "copy", "copies", "card", "and", "or", "for", "self", "attested", "latest", "recent"}
_SAME = {"aadhar": "aadhaar", "adhar": "aadhaar", "photograph": "photo", "passport-size": "", "aadhaars": "aadhaar", "company": "entity", "business": "entity",
         "establishment": "entity", "enterprise": "entity", "firm": "entity", "certified": ""}


def doc_id(name: str) -> str:
    """The same for the same document written in two ways. It must never be the same for two different ones, so it is careful:
    'Address proof of each director' and 'Address proof' stay apart."""
    words = []
    for w in re.findall(r"[a-z0-9-]+", name.lower().replace("&", " and ")):
        w = w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        w = "person" if w in _PEOPLE else _SAME.get(w, w)
        if w and w not in _SKIP and w not in words:
            words.append(w)
    return " ".join(sorted(words))[:300] or name.lower()[:300]


def _wanted(d: Data, setups: dict[str, Setup]) -> dict[str, Doc]:
    """Every document that the services and the package ask for, each one once, at the earliest time that one of them needs it."""
    out: dict[str, Doc] = {}
    have = sources(d)
    gives = {f"svc:{s.ref}": {doc_id(x) for x in setups[s.ref].gives} for s in d.services if s.ref in setups}
    if d.pack:
        first = next((g.key for g in d.pack.groups if any(t.company for t in g.tasks)), d.pack.groups[0].key if d.pack.groups else "")
        gives[f"grp:{first}"] = {doc_id(x) for x in d.pack.gives}

    def add(x: SetupDoc, key: str, waits: str, start: date | None) -> None:
        waits = waits if waits in have else ""
        i = doc_id(x.name)
        ours = bool(waits) and i in gives.get(waits, set())
        i = d.docs_same.get(i, i)
        stage = f"after:{waits}" if waits else "start" if x.when == "start" or start else "now"
        help_ = "We will have this" if ours else x.help
        old = out.get(i)
        if old is None:
            out[i] = Doc(id=i, name=x.name, help=help_, stage=stage, need=[key], ours=ours)
            return
        if key not in old.need:
            old.need.append(key)
        old.ours = old.ours and ours
        rank = {"now": 0, "start": 2}
        if rank.get(stage, 1) < rank.get(old.stage, 1):
            old.stage, old.help = stage, x.help or old.help

    if d.pack:
        for x in d.pack.docs:
            for g in d.pack.groups:
                if f"grp:{g.key}" in have and (g.key in x.groups or not x.groups):
                    waits = g.tasks[0].waits.split(".")[0] if g.tasks and g.tasks[0].waits else ""
                    add(x, f"grp:{g.key}", f"grp:{waits}" if waits else "", None)
                    if not x.groups:
                        break
    for s in d.services:
        for x in setups[s.ref].docs if s.ref in setups else []:
            add(x, f"svc:{s.ref}", s.waits, s.start if s.kind == "recurring" else None)
    return out


def refresh_docs(d: Data, setups: dict[str, Setup]) -> None:
    """New services bring their documents and removed ones take theirs. What a person wrote, moved or removed stays that way."""
    want, have, keep = _wanted(d, setups), sources(d), []
    known = {x.id for x in d.docs}
    for x in d.docs:
        if x.own:
            x.need = [k for k in x.need if k in have]
            if x.stage.startswith("after:") and x.stage[6:] not in have:
                x.stage = "now"
            keep.append(x)
        elif x.id in want:
            w = want[x.id]
            if x.need != w.need or x.stage.startswith("after:") and x.stage[6:] not in have:
                x.stage, x.ours = w.stage, w.ours
            x.need = w.need
            keep.append(x)
    keep += [w for i, w in want.items() if i not in known and i not in d.docs_off]
    d.docs = keep[:120]


def alike(d: Data) -> list[dict]:
    """Pairs that may be one document written in two ways, for a person to say."""
    out = []
    for i, a in enumerate(d.docs):
        for b in d.docs[i + 1:]:
            pair = "|".join(sorted((a.id, b.id)))
            if a.own or b.own or a.ours or b.ours or set(a.need) & set(b.need) or pair in d.docs_apart:
                continue
            score = fuzz.token_set_ratio(a.id, b.id)
            if score >= 72 and fuzz.token_sort_ratio(a.id, b.id) >= 55 and len(set(a.id.split()) & set(b.id.split())) >= min(2, len(a.id.split()), len(b.id.split())):
                out.append((score, {"a": a.id, "b": b.id, "a_name": a.name, "b_name": b.name, "pair": pair, "a_need": a.need, "b_need": b.need}))
    return [x for _, x in sorted(out, key=lambda x: -x[0])[:5]]


def names(d: Data) -> dict[str, str]:
    out = {f"svc:{s.ref}": s.name for s in d.services}
    if d.pack:
        out |= {f"grp:{g.key}": g.name for g in d.pack.groups}
    return out


def stages(d: Data, c: Choice | None = None) -> list[dict]:
    """The documents in the order they are asked for, for what is chosen."""
    have, label = sources(d, c), names(d)
    docs = [x for x in d.docs if not x.need or set(x.need) & have]
    after = list(dict.fromkeys(x.stage for x in docs if x.stage.startswith("after:")))
    out = []
    for s in ["now", *after, "start"]:
        rows = [x for x in docs if x.stage == s]
        if rows:
            out.append({"stage": s, "title": "Now" if s == "now" else "When the regular work starts" if s == "start" else f"Later, after {label.get(s[6:], 'the first work')}",
                        "docs": [{"id": x.id, "name": x.name, "help": x.help, "ours": x.ours, "need": [label[k] for k in x.need if k in have and k in label]} for x in rows]})
    return out


# ---- the work, for the tracker -----------------------------------------------------------------------------------------
def work(d: Data, c: Choice) -> list[dict]:
    have = sources(d, c)
    first: dict[str, str] = {}
    out = []
    docs: dict[str, list] = {}
    for x in d.docs:
        for k in x.need:
            docs.setdefault(k, []).append({"name": x.name[:200], "ours": x.ours})
    if d.pack:
        for g in d.pack.groups:
            if f"grp:{g.key}" not in have:
                continue
            tasks = g.tasks or [PackTask(key="main", title=g.name)]
            known = {t.key for t in tasks}
            for t in tasks:
                steps = [x.name for x in g.lines if c.option in x.on and (x.task if x.task in known else tasks[0].key) == t.key]
                if not steps:
                    continue
                key = f"{g.key}.{t.key}"
                papers = [] if f"grp:{g.key}" in first else docs.get(f"grp:{g.key}", [])
                first.setdefault(f"grp:{g.key}", key)
                out.append({"key": key, "ref": "", "title": t.title, "steps": steps, "docs": papers, "days": t.days, "due": t.due, "waits": t.waits, "company": t.company, "start": None})
        if out:
            out[0]["steps"] += [f"{x.name}{f' x {n}' if n > 1 else ''}" for x in d.pack.extras if (n := c.extras.get(x.key, 0))]
    for s in taken(d, c):
        if not s.task:
            continue
        k = f"svc:{s.ref}"
        first[k] = k
        out.append({"key": k, "ref": s.ref, "title": s.name, "steps": [x for g in s.scope for x in g.lines][:100], "docs": docs.get(k, []), "days": s.days, "due": "days", "waits": s.waits,
                    "company": False, "start": s.start.isoformat() if s.start else None})
        if s.ref.startswith("own:") and s.start:  # one task there, for the day the work starts
            out[-1]["on"] = s.start.isoformat()
    keys = {x["key"] for x in out}
    for x in out:
        w = first.get(x["waits"], x["waits"])
        x["waits"] = w if w in keys and w != x["key"] else ""
    _uncircle(out)
    return out


def _uncircle(tasks: list[dict]) -> None:
    """Two that wait for each other would never start."""
    by = {x["key"]: x for x in tasks}
    for x in tasks:
        seen, at = {x["key"]}, x
        while at["waits"]:
            if at["waits"] in seen:
                at["waits"] = ""
                break
            at = by[at["waits"]]
            seen.add(at["key"])


PER = {"month": "monthly fee", "quarter": "quarterly fee", "year": "yearly fee", "turnover": "monthly fee", "employees": "monthly fee"}


def fees(d: Data, c: Choice) -> list[dict]:
    """Each fee that was accepted, for an invoice: its key, name, amount, how often, and how much of it is asked in advance."""
    out = []

    def add(key: str, name: str, fee: Decimal, per: str, counted: bool) -> None:
        if fee or per in ("turnover", "employees"):
            part = {"half": fee / 2, "full": fee}.get(d.advance, Decimal(0)) if counted else Decimal(0)
            out.append({"key": key, "name": name[:200], "fee": str(fee), "per": per, "advance": str(part.quantize(PAISA, ROUND_HALF_UP))})

    if d.pack:
        for o in offered(d):
            if o.key == c.option:
                add("pack", f"{d.pack.name}, {o.name}", o.fee, "once", True)
        for x in d.pack.extras:
            if n := c.extras.get(x.key, 0):
                add(f"extra:{x.key}", x.name + (f" x {n}" if n > 1 else ""), x.fee * n, "once", True)
    for s in taken(d, c):
        f = s.fee
        if f.kind == "once":
            add(f"svc:{s.ref}", s.name, f.amount, "once", True)
            continue
        if f.setup:
            add(f"svc:{s.ref}:setup", f"{s.name}, set-up", f.setup, "once", True)
        add(f"svc:{s.ref}", f"{s.name}, {PER[f.kind]}", f.amount, f.kind, d.advance_year and f.kind == "year")
    return out


def ready(d: Data) -> list[str]:
    """What is still missing before it can be sent."""
    out = []
    if not d.client.name:
        out.append("Choose the client, or type the name of a new one")
    if not d.pack and not d.services:
        out.append("Choose at least one service or a package")
    if d.pack and not offered(d):
        out.append("Offer at least one of the packages")
    if d.pack and any(o.fee == 0 for o in offered(d)):
        out.append("Fill the fee of each package you offer")
    out += [f"Fill the fee of {x.name}, or delete it" for x in (d.pack.extras if d.pack else []) if x.fee == 0]
    for s in d.services:
        f = s.fee
        if not (f.amount or f.setup or f.each or any(x.rate for x in f.slabs)):
            out.append(f"Fill the fee of {s.name}")
    return out
