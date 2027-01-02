"""The transfer of shares held on paper: a sale, a gift, or after a death. What is typed, its checks, the fair value for income tax, and its papers.

Time limits were read in sections 56 and 58 of the Companies Act, and the fair value in rule 57 of the Income-tax Rules, 2026, on 2 January 2027.
What isn't known stays as a [mark]. Nothing is dated back."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from typing import Annotated, Literal

from pydantic import Field, ValidationInfo, field_validator

from app.payroll.payslip import words as in_words
from app.roc.due import _month
from app.roc.paper import BR, E, c, h, p, sign, t
from app.roc.record import Money, Pid, State, Text, Typed, inr, said, spans
from app.roc.yearly import File, Long, Paper, _for, day, joined, letterhead, rs, top

STAMP = D("0.00015")  # of the price, Indian Stamp Act, from 1 July 2020
LIMIT, REFUSE, ENTER = 60, 30, 7  # days: SH-4 to the company, answer of the company, entry in the register
HOW = {"transfer": "Sale", "gift": "Gift", "transmission": "After a death"}
AS = {"nominee": "nominee", "executor": "executor or administrator", "heir": "legal heir"}
PROOF = {"nominee": "Nomination in Form SH-13, registered with the Company", "executor": "Certified copy of the probate or letter of administration", "heir": "Succession certificate, or legal heir certificate"}
KEPT = {"offer": "Replies of the other shareholders", "sh4": "Signed and stamped Form SH-4", "claim": "Papers of the claim after a death", "other": "Other signed papers"}


class Fair(Typed):
    """Rule 57: (A + B + C + D less L) x paid-up value of the share / paid-up equity capital."""
    on: date | None = None
    a: Money = D(0)
    b: Money = D(0)
    c: Money = D(0)
    d: Money = D(0)
    l: Money = D(0)


class Deal(Typed):
    """What is typed. Nothing is needed to save it; the checks tell what is missing."""
    how: Literal["transfer", "gift", "transmission"] = "transfer"
    cls: Text = ""
    giver: Pid | None = None
    to: Pid | None = None
    shares: Annotated[int, Field(gt=0, le=10**11)] | None = None
    nos: Annotated[str, Field(max_length=300)] = ""
    price: Money | None = None  # for all of them
    endorse: bool = False
    by: Pid | None = None  # the Director who signs the letters
    abroad: Literal["yes", "no"] | None = None  # one of the two lives outside India
    relation: Annotated[Text, Field(max_length=100)] = ""  # of a gift
    offer: Literal["yes", "no"] | None = None  # the articles ask to offer the shares to the others first
    article: Annotated[Text, Field(max_length=100)] = ""
    offer_on: date | None = None
    reply_by: date | None = None
    replied_on: date | None = None  # the last of them gave up the right
    sh4_date: date | None = None
    sh4_received: date | None = None
    stamp: Money | None = None
    stamp_how: Literal["e-stamp", "share transfer stamps"] | None = None
    stamp_no: Annotated[Text, Field(max_length=60)] = ""
    witness: Text = ""
    died_on: date | None = None
    claim_on: date | None = None
    claims_as: Literal["nominee", "executor", "heir"] | None = None
    proof: Annotated[Text, Field(max_length=300)] = ""
    board: Literal["approve", "refuse"] = "approve"
    reason: Long = ""
    refuse_article: Annotated[Text, Field(max_length=100)] = ""
    fair: Fair | None = None

    @field_validator("article", "refuse_article")
    @classmethod
    def _article(cls, v: str, info: ValidationInfo) -> str:
        """Typed as 12, article 12, or article 12 of the articles of association: each paper gets the same words."""
        v = re.sub(r",?\s*of (the |its )?articles( of association)?( of the company)?\.?$", "", v.strip(), flags=re.I)
        v = f"article {v}" if v[:1].isdigit() else v
        return f"{v} of the articles of association" if v and info.field_name == "article" and "articles of association" not in v.lower() else v


@dataclass
class Case:
    """A transfer with all that its papers need."""
    id: int
    x: Deal
    f: File
    before: State
    meeting: dict | None = None  # the Board meeting that has it on its agenda
    nos: str = ""
    cert: str = ""  # the new certificate of the one who gets the shares
    rest: dict[str, str] = field(default_factory=dict)  # old certificate: the new one for what is left of it
    bad: str = ""  # why it can't be entered
    folio: str = ""  # of the one who gets the shares, or the next one free
    decided: str | None = None  # approved | refused
    event: int | None = None
    given: date | None = None  # the certificates were handed over

    @property
    def dead(self) -> bool:
        return self.x.how == "transmission"

    @property
    def came(self) -> date | None:
        """The day from which the time of the company runs."""
        return self.x.claim_on if self.dead else self.x.sh4_received

    @property
    def face(self) -> D | None:
        return (self.before.classes.get(self.x.cls) or {}).get("face")

    @property
    def paid(self) -> D | None:
        return next((y.paid for y in self.before.lots if y.who == self.x.giver and y.cls == self.x.cls), None)

    @property
    def old(self) -> list[str]:
        """The certificates the shares are on."""
        if not self.nos:
            return []
        want = spans(self.nos)
        return list(dict.fromkeys(y.cert for y in self.before.lots if y.who == self.x.giver and y.cls == self.x.cls and y.cert and any(a <= y.b and y.a <= b for a, b in want)))

    @property
    def what(self) -> str:
        """2,000 equity shares of Rs. 10 each, fully paid up, bearing distinctive numbers 1 to 2,000"""
        x, n = self.x, inr(self.x.shares) if self.x.shares else "[number]"
        paid = "" if self.paid is None or self.face is None else ", fully paid up" if self.paid == self.face else f", paid up to {rs(self.paid)} each"
        return f"{n} {share(x.cls)} of {rs(self.face) if self.face else '[face value]'} each{paid}, bearing distinctive numbers {self.numbers}"

    @property
    def numbers(self) -> str:
        return said(spans(self.nos)) if self.nos else "[share numbers]"

    def who(self, side: str) -> str:
        i = getattr(self.x, side)
        return self.f.people[i]["name"] if i in self.f.people else {"giver": "[name of the shareholder]", "to": "[name of the one who gets the shares]"}[side]

    def detail(self, side: str, key: str, ask: str) -> str:
        return (self.f.people.get(getattr(self.x, side)) or {}).get(key) or f"[{ask}]"

    @property
    def title(self) -> str:
        return f"{'Transmission' if self.dead else 'Transfer'} of {inr(self.x.shares) if self.x.shares else '[number]'} {share(self.x.cls)} from {self.who('giver')} to {self.who('to')}"


def share(cls: str) -> str:
    return f"{cls.lower()} shares" if cls else "shares"


def others(k: Case) -> dict[int, int]:
    """The other holders of the class with the part each is offered, in proportion."""
    held = {who: n for (who, cls), n in k.before.holders().items() if cls == k.x.cls and who != k.x.giver}
    whole = sum(held.values())
    return {who: (k.x.shares or 0) * n // whole for who, n in sorted(held.items(), key=lambda y: k.f.who(y[0]))}


def stamp(k: Case) -> D | None:
    return None if k.x.price is None else (k.x.price * STAMP).quantize(D("0.01"), ROUND_HALF_UP)


def fair(k: Case) -> dict | None:
    """{net, pe, pv, each, whole, gap}. gap: how much the price is under the fair value of all the shares."""
    v = k.x.fair
    pe = sum(((y.b - y.a + 1) * y.paid for y in k.before.lots if "pref" not in y.cls.lower()), D(0))
    if v is None or not pe or k.paid is None or not k.x.shares:
        return None
    net = v.a + v.b + v.c + v.d - v.l
    whole = max(D(0), net * k.paid * k.x.shares / pe)
    price = D(0) if k.x.how == "gift" else k.x.price
    return {"net": net, "pe": pe, "pv": k.paid, "each": round(whole / k.x.shares, 2), "whole": round(whole, 2), "price": price, "gap": None if price is None else max(D(0), round(whole - price, 2))}


def month(d: date) -> date:
    """One month later: the last day for the certificates."""
    return _month(d, 1)


def lacks(k: Case) -> list[str]:
    """Without these it can't be entered in the register."""
    x = k.x
    need = [("the class of shares", x.cls), ("who gives the shares", x.giver), ("who gets the shares", x.to), ("the number of shares", x.shares)]
    if k.dead:
        need += [("the date of death", x.died_on), ("the date the claim was received", x.claim_on), ("as what the shares are claimed", x.claims_as)]
    else:
        need += [("the date on Form SH-4", x.sh4_date), ("the date the Company received it", x.sh4_received)]
        need += [("the price", x.price)] if x.how == "transfer" else []
    return [text for text, v in need if v in (None, "")]


def checks(k: Case) -> list[dict]:
    x, f, out = k.x, k.f, []
    add = lambda ok, text: out.append({"ok": ok, "text": text})
    miss = lacks(k)
    if miss:
        add(None, f"Still to type: {joined(miss)}")
    if x.giver and x.cls and x.shares:
        have = k.before.held(x.giver, x.cls)
        if k.decided is None:
            add(have >= x.shares and not k.bad, k.bad or f"{k.who('giver')} holds {inr(have)} {share(x.cls)}, enough for this")
    if not k.dead:
        if x.sh4_date and x.sh4_received:
            n = (x.sh4_received - x.sh4_date).days
            add(n <= LIMIT, f"Form SH-4 reached the Company {n} days after it was signed. The limit is {LIMIT}" + ("" if n <= LIMIT else ", so the Board may register it only on an indemnity"))
        elif x.sh4_date:
            by = x.sh4_date + timedelta(days=LIMIT)
            add(None if by >= f.today else False, f"Form SH-4 has to reach the Company by {day(by)}")
        due = stamp(k)
        if x.how == "gift":
            add(None, "Stamp duty on a gift: confirm the amount for your case. Nil is the reading of one writer, not a clear rule")
        elif due is not None:
            add(None if x.stamp is None else x.stamp >= due, f"Stamp duty is {rs(due)}, 0.015% of the price" + ("" if x.stamp is None else "" if x.stamp >= due else f", and {rs(x.stamp)} is typed"))
        if x.offer is None:
            add(None, "Look at the articles: do the other shareholders have the first right to buy? Then choose it here")
        elif x.offer == "yes":
            add(True if x.replied_on else None, "The other shareholders gave up their right to buy" if x.replied_on else "The replies of the other shareholders are not here yet")
        if f.small:
            add(True, "Small company, so paper shares can be transferred")
        else:
            add(False, "Not a small company. Under rule 9B the holder has to put the shares in demat before a transfer. See whether this one may still use paper")
        if k.paid is not None and k.face is not None and k.paid < k.face:
            add(False, "The shares are partly paid. If only the seller applies, send the notice in Form SH-5 to the buyer, and wait two weeks")
    else:
        add(None, f"See the {PROOF[x.claims_as][0].lower() + PROOF[x.claims_as][1:] if x.claims_as else 'nomination, probate or succession certificate'}")
        add(None, "No Form SH-4 and no stamp duty: the shares pass by law. The indemnity needs stamp paper of the State")
        if not f.small:
            add(None, "Not a small company. The shares have to be in demat before they are transferred to anyone else")
    if x.abroad is None:
        add(None, "Choose whether the buyer or the seller lives outside India" if not k.dead else "Choose whether the claimant lives outside India")
    elif x.abroad == "yes":
        add(False, "Someone lives outside India. See the foreign exchange rules: price, Form FC-TRS within 60 days, and tax to be deducted from the seller" if not k.dead else "The claimant lives outside India. See the foreign exchange rules")
    if x.to:
        need = [name for key, name in (("pan", "PAN"), ("father", "father's, mother's or spouse's name"), ("address", "address"), ("occupation", "occupation")) if not f.people[x.to].get(key) and not (f.people[x.to].get("kind") == "body" and key in ("father", "occupation"))]
        if need:
            add(False, f"{k.who('to')}: add {joined(need)}")
    if x.giver and x.to and x.shares and x.cls and not k.bad and k.decided is None:
        left = {y.who for y in k.before.lots} | {x.to}
        if k.before.held(x.giver) == x.shares:
            left.discard(x.giver)
        add(2 <= len(left) <= 200, f"{len(left)} shareholder{'s' if len(left) > 1 else ''} after this. A private company needs 2 and can have 200")
    if k.came and k.decided is None:
        by = k.came + timedelta(days=REFUSE)
        add(None if f.today <= by else False, f"The Company has to approve it, or refuse with the reason, by {day(by)}")
    m = k.meeting
    if m:
        if k.came and m["on"] < k.came:
            add(False, "The Board meeting is before the day the Company received the papers")
        board = {d["who"] for d in f.board(min(m["on"], f.today))}
        mine = [i for i in (x.giver, x.to) if i in board]
        item = next((i for i in m["items"] if i.get("work") == k.id), None)
        if mine and item and not set(mine) <= set(item["interested"]):
            add(False, f"{joined([f.who(i) for i in mine])} is a Director. Choose the interested Director on the page of the meeting")
        elif mine and len(board - set(mine)) < 2:
            add(None, "Fewer than 2 Directors are left without interest. In a private company an interested Director who told the Board of it may still be counted and take part (exemption of 5 June 2015). Check the articles, and the words of the minutes")
        elif not mine:
            add(True, "No Director is the one who gives or gets the shares")
    v = None if k.dead else fair(k)
    if v and v["gap"] is not None:
        if x.how == "gift":
            add(None, f"The fair value of the gift is {rs(v['whole'])}. Over Rs. 50,000 it is income of the receiver under section 92, unless it is from a relative or another exception fits")
        elif v["gap"]:
            add(False, f"The price is {rs(v['gap'])} under the fair value. The seller is taxed on the fair value (section 79)" + (", and the difference is income of the buyer (section 92), unless an exception fits" if v["gap"] > 50000 else ". It is not over Rs. 50,000, so nothing is added for the buyer (section 92)"))
        else:
            add(True, "The price is not under the fair value")
        if x.fair.on != x.sh4_date:
            add(None, "The fair value is asked for the day of the transfer. The figures typed are of another day, so please check them")
    return out


def steps(k: Case, files: dict[str, list]) -> list[dict]:
    """In order: {text, note, by, done, tab}."""
    x, out, today = k.x, [], k.f.today
    add = lambda text, done, note="", by=None, tab="details": out.append({"text": text, "done": bool(done), "note": note, "by": by, "tab": tab, "late": bool(by and not done and by < today)})
    add("Who, what and the price" if x.how == "transfer" else "Who and what", x.giver and x.to and x.shares and x.cls and (x.how != "transfer" or x.price is not None), k.title if x.giver and x.to else "")
    if k.dead:
        add("Claim received, with its papers", x.claim_on, f"Received on {day(x.claim_on)}" if x.claim_on else "Nomination, probate or succession certificate")
    else:
        if x.offer != "no":
            add("Offer to the other shareholders", x.replied_on, f"They gave up their right by {day(x.replied_on)}" if x.replied_on else "Only if the articles ask for it", x.reply_by if x.offer == "yes" else None)
        add("Form SH-4 signed, witnessed and stamped", x.sh4_date and (x.stamp is not None or x.how == "gift"), f"Signed on {day(x.sh4_date)}" if x.sh4_date else "")
        add("Form SH-4 and the certificate received by the Company", x.sh4_received, f"Received on {day(x.sh4_received)}" if x.sh4_received else "", x.sh4_date + timedelta(days=LIMIT) if x.sh4_date else None)
    m = k.meeting
    refused = k.decided == "refused"
    add("Board meeting" if not k.decided else "Refused by the Board" if refused else "Approved by the Board", k.decided, f"Meeting of {day(m['on'])}" + ("" if k.decided else ", held. Its decision is to be recorded" if m["held"] else "") if m else "", k.came + timedelta(days=REFUSE) if k.came else None, "board")
    if refused:
        add("Send the letter of refusal to both", False, "With Form SH-4 and the certificate. Keep the signed copy under Documents", k.came + timedelta(days=REFUSE) if k.came else None, "documents")
        out[-1] |= {"done": bool(files.get("other")), "late": not files.get("other") and bool(k.came) and k.came + timedelta(days=REFUSE) < today}
        return out
    add("Entry in the register of members", k.decided, "Written by the app when the decision is recorded", None, "after")
    add("Share certificates given", k.given, f"Given on {day(k.given)}" if k.given else "", month(k.came) if k.came else None, "after")
    return out


def state(k: Case, files: dict[str, list]) -> dict:
    """For the list: {text, by, tone}."""
    if k.decided and all(s["done"] for s in steps(k, files)):
        return {"text": "Refused" if k.decided == "refused" else "Finished", "by": None, "late": False, "open": False}
    s = next(s for s in steps(k, files) if not s["done"])
    return {"text": s["text"], "by": s["by"], "late": s["late"], "open": True}


# ---- words for the meeting -----------------------------------------------------------------------------------------------------------------
def words(k: Case, m: dict) -> dict[str, str]:
    """{title, note, minutes, resolution} of the item on the agenda."""
    x, f = k.x, k.f
    giver, to = k.who("giver"), k.who("to")
    fg, ft = k.detail("giver", "folio", "folio"), k.folio or "[folio]"
    old = joined(k.old)
    cert = f"share certificate{'s' if len(k.old) > 1 else ''} no. {old}" if old else "[certificate no.]"
    form = f"Form SH-4 dated {day(x.sh4_date) if x.sh4_date else '[date of the form]'}"
    got = day(k.came) if k.came else "[date of receipt]"
    title = k.title
    if k.dead:
        note = f"The claim was received on {got}, with the papers in support. To be considered."
        says = f"The Chairperson placed before the Board the claim of {to}, received by the Company on {got}, for the transmission of {k.what}, comprised in {cert}, which stand in the name of the late {giver} (Folio {fg}), who died on {day(x.died_on) if x.died_on else '[date of death]'}.\n{to} claims the shares as {AS.get(x.claims_as) or '[nominee, executor or legal heir]'}. The death certificate and this proof were placed before the meeting: {x.proof or (PROOF[x.claims_as][0].lower() + PROOF[x.claims_as][1:] if x.claims_as else '[proof of the right]')}."
    else:
        pay = f"for {rs(x.price) if x.price is not None else '[price]'}" if x.how == "transfer" else "as a gift, without any consideration"
        note = f"{form} was received on {got} with {cert}. To be considered."
        says = f"The Chairperson placed before the Board the securities transfer form, {form}, received by the Company on {got}, for the transfer of {k.what}, from {giver} (Folio {fg}) to {to}, {pay}, with {cert}."
        seen = [f"the form is signed and witnessed{f' and stamped with {rs(x.stamp)}' if x.stamp else ''}"]
        if x.sh4_date and x.sh4_received:
            n = (x.sh4_received - x.sh4_date).days
            seen.append("it reached the Company within 60 days of its date" if n <= LIMIT else f"it reached the Company {n} days after its date, and [the indemnity taken for the delay]")
        if x.offer == "yes":
            seen.append(f"the other members were offered the shares under {x.article or 'the articles of association'}" + (" and do not wish to buy them" if x.replied_on else ", and [their replies]"))
        says += f"\nThe Board noted that {joined(seen)}."
    if x.board == "refuse":
        why = x.reason.strip() or "[reason of the Board]"
        return {"title": title, "note": note, "minutes": f"{says}\nThe Board discussed the matter and did not approve it, for this reason: {why}",
                "resolution": f"RESOLVED THAT under section 58 of the Companies Act, 2013 and {x.refuse_article or '[article number]'} of the articles of association of the Company, the registration of the {'transmission' if k.dead else 'transfer'} of {k.what}, from {'the late ' if k.dead else ''}{giver} (Folio {fg}) to {to}, is refused, for this reason: {why}\nRESOLVED FURTHER THAT the notice of refusal with the reason be sent to {to + ' ' if k.dead else 'the transferor and the transferee '}within 30 days of the receipt of the papers, and that any Director is authorised to sign it."}
    if k.dead:
        first = f"RESOLVED THAT under section 56(2) of the Companies Act, 2013 and the articles of association of the Company, the transmission of {k.what}, comprised in {cert}, from the name of the late {giver} (Folio {fg}) to the name of {to} (Folio {ft}), as {AS.get(x.claims_as) or '[nominee, executor or legal heir]'}, on the papers placed before the meeting, is approved and be entered in the register of members."
    else:
        first = f"RESOLVED THAT under section 56 of the Companies Act, 2013 and the articles of association of the Company, the transfer of {k.what}, comprised in {cert}, from {giver} (Folio {fg}) to {to} (Folio {ft}), {'for a consideration of ' + (rs(x.price) if x.price is not None else '[price]') if x.how == 'transfer' else 'as a gift without consideration'}, as per {form}, is approved and be registered."
    if x.endorse:
        second = f"RESOLVED FURTHER THAT {cert} be endorsed in the name of {to}."
    else:
        second = f"RESOLVED FURTHER THAT {cert} {'are' if len(k.old) > 1 else 'is'} cancelled, and that share certificate no. {k.cert or '[new number]'} for {inr(x.shares) if x.shares else '[number]'} {share(x.cls)}, distinctive numbers {k.numbers}, be issued to {to}" + "".join(f", and share certificate no. {n} for the balance of certificate no. {o} be issued to {giver}" for o, n in k.rest.items()) + "."
    signs = [d["who"] for d in f.board(min(m["on"], f.today))][:2]
    sig = joined([f"{f.who(i)} (DIN {f.people[i]['din'] or '[DIN]'})" for i in signs]) or "[two Directors]"
    return {"title": title, "note": note, "minutes": says, "resolution": f"{first}\n{second}\nRESOLVED FURTHER THAT {sig}, Directors, are authorised to sign the share certificate{'s' if k.rest else ''}, to enter the {'transmission' if k.dead else 'transfer'} in the register of members, and to do all that is needed for this."}


# ---- papers ----------------------------------------------------------------------------------------------------------------------------------
def _name(k: Case, side: str) -> str:
    return f"{k.who(side)}\n{k.detail(side, 'address', 'address of ' + k.who(side).strip('[]'))}"


def _company(k: Case) -> str:
    return f"To\nThe Board of Directors\n{k.f.name}\n{k.f.office(k.f.today) or '[registered office]'}"


def _pay(k: Case) -> str:
    x = k.x
    if x.how == "gift":
        return "as a gift, without any consideration"
    return f"for {rs(x.price)}" + (f", which is {rs(round(x.price / x.shares, 2))} a share" if x.shares else "") if x.price is not None else "for [price]"


def offer(k: Case) -> list[E]:
    x, f = k.x, k.f
    when, signer = day(x.offer_on) if x.offer_on else "[date of the offer]", f.signer(x.by, x.offer_on or f.today)
    under, giver, to = x.article or "the articles of association", k.who("giver"), k.who("to")
    part = others(k)
    return [p(when, align="R"), p(f"From\n{_name(k, 'giver')}"), p(_company(k)), p(f"**Subject: Intention to transfer {inr(x.shares) if x.shares else '[number]'} {share(x.cls)}**", align="L"), p("Dear Directors,", align="L"),
            p(f"I hold {inr(k.before.held(x.giver, x.cls)) if x.giver else '[number]'} {share(x.cls)} in {f.name} under Folio {k.detail('giver', 'folio', 'folio')}. I wish to transfer {k.what}, {_pay(k)}."),
            p(f"Under {under}, please offer these shares to the other members. If they do not wish to take them, I propose to transfer them to {to}, {k.detail('to', 'address', 'address of ' + to.strip('[]'))}."), sign([giver, f"Folio {k.detail('giver', 'folio', 'folio')}"]),
            BR, *letterhead(f, x.offer_on or f.today), p(when, align="R"), p("To\n" + ("\n".join(f"{f.who(i)}, Folio {f.people[i]['folio'] or '[folio]'}" for i in part) or "[the other shareholders]")), c("OFFER OF SHARES TO THE MEMBERS"),
            p(f"{giver}, a member of the Company, has written about the wish to transfer the shares below. Under {under} they are first offered to you, in proportion to the shares you hold."),
            t([["Shares offered", k.what], ["Price", _pay(k)[4:] if x.how == "transfer" else "As a gift, to be settled under the articles"], ["Your part", ", ".join(f"{f.who(i)} {inr(n)}" for i, n in part.items()) + (". Shares left over by rounding go as the Board decides" if sum(part.values()) < (x.shares or 0) else "") or "[part of each]"], ["Reply by", day(x.reply_by) if x.reply_by else "[last day under the articles]"]], [4.5, 11.5], head=False),
            p(f"Please sign and return the reply on the next page. If you do not wish to take them, the shares may be transferred to {to} on the same terms."), p(f"By order of the Board\n{_for(f)}", after=0), sign(signer),
            BR, c("REPLY OF THE MEMBER"), p(_company(k)), p(f"With reference to the offer dated {when} for {k.what}, of {giver}:"),
            p(f"[  ]   I do not wish to take the shares offered to me, and I have no objection to their transfer to {to}.", align="L"), p("[  ]   I wish to take ______ shares on the terms offered.", align="L"), sign(["Name:", "Folio:"], ["Date:", "Place:"])]


def number(v) -> str:
    """Eight lakh forty thousand, with paise."""
    v = D(v)
    n, paise = int(v), int((v % 1) * 100)
    return in_words(n).capitalize() + (f" and paise {in_words(paise)}" if paise else "")


def sh4(k: Case) -> list[E]:
    """Form SH-4, in the order and words of the rules (as changed from 4 May 2022)."""
    x, f = k.x, k.f
    body = (f.people.get(x.to) or {}).get("kind") == "body"
    amount = D(0) if x.how == "gift" else x.price
    nos = spans(k.nos) if k.nos else []
    box = lambda on: "[x]" if on else "[  ]"
    d = x.sh4_date
    had = (f.people.get(x.to) or {}).get("folio") if k.decided != "approved" or any(y.who == x.to for y in k.before.lots) else None  # not the folio this transfer opened
    sh4_cert = [next((y.cert or "Demat" for y in k.before.lots if y.who == x.giver and y.cls == x.cls and y.a <= b and a <= y.b), "") for a, b in nos]
    return [
        c("FORM NO. SH-4", 13, after=1), c("SECURITIES TRANSFER FORM", 12, after=1), c("[Pursuant to section 56 of the Companies Act, 2013 and sub-rule (1) of rule 11 of the Companies (Share Capital and Debentures) Rules, 2014]", 9.5, False, 8),
        p(f"Date of execution: **{f'{d:%d / %m / %Y}' if d else '      /      /            '}**", align="R"),
        p("FOR THE CONSIDERATION stated below the “Transferor(s)” named do hereby transfer to the “Transferee(s)” named the securities specified below subject to the conditions on which the said securities are now held by the Transferor(s) and the Transferee(s) do hereby agree to accept and hold the said securities subject to the conditions aforesaid."),
        t([["CIN", f.cin or "[CIN]"], ["Name of the company (in full)", f.name], ["Name of the stock exchange where the company is listed, if any", "Not listed"]], [6, 10], head=False),
        h("Description of securities"), t([["Kind / class of securities (1)", "Nominal value of each unit of security (2)", "Amount called up per unit of security (3)", "Amount paid up per unit of security (4)"], [f"{x.cls} shares" if x.cls else "[class of shares]", rs(k.face) if k.face else "", rs(k.paid) if k.paid is not None else "", rs(k.paid) if k.paid is not None else ""]], [4, 4, 4, 4]),
        t([["No. of securities being transferred", "Consideration received (Rs.)"], [f"In figures: {inr(x.shares) if x.shares else '[number of shares]'}", f"In figures: {'[price]' if amount is None else inr(amount) if amount else 'Nil'}"], [f"In words: {number(x.shares) if x.shares else ''}", f"In words: {'' if amount is None else number(amount) + ' only' if amount else 'Nil, being a gift'}"]], [8, 8]),
        t([["Distinctive number, from", "To", "Corresponding certificate nos."], *([[str(a), str(b), n] for (a, b), n in zip(nos, sh4_cert, strict=True)] or [["[share numbers]", "", ""]])], [5.5, 5, 5.5]),
        h("Transferor’s particulars"), t([["Registered folio number", "Name(s) in full", "Signature(s)"], [k.detail("giver", "folio", "folio"), f"1. {k.who('giver')}", "\n"], *([["", f"2. {joint}", "\n"]] if (joint := (f.people.get(x.giver) or {}).get("joint")) else [])], [4, 6, 6]),
        p("I hereby confirm that the Transferor has signed before me."), t([["Signature of the witness", "\n"], ["Name and address of the witness", x.witness or "\n"]], [6, 10], head=False),
        BR, h("Transferee’s particulars"), t([["Name in full", "Father’s, mother’s or spouse’s name", "Address and email", "Occupation", "Existing folio no., if any", "Signature"], [f"1. {k.who('to')}", "Not applicable" if body else k.detail("to", "father", "name of a parent or the spouse"), ", ".join(y for y in (k.detail("to", "address", "address of the buyer"), (f.people.get(x.to) or {}).get("email")) if y), "Not applicable" if body else k.detail("to", "occupation", "occupation"), had or "None", "\n"]], [2.3, 2.8, 4, 2.6, 2, 2.3]),
        t([["Folio no. of the Transferee", k.folio if k.decided == "approved" else ""], ["Specimen signature of the Transferee", "\n"], ["Value of stamp affixed (Rs.)", inr(x.stamp) if x.stamp is not None else ""]], [6, 10], head=False),
        h("Declaration"), p(f"{box(x.abroad == 'no')}   Transferee is not required to obtain the Government approval under the Foreign Exchange Management (Non-debt Instruments) Rules, 2019 prior to transfer of shares; or"), p("[  ]   Transferee is required to obtain the Government approval under the Foreign Exchange Management (Non-debt Instruments) Rules, 2019 prior to transfer of shares and the same has been obtained and is enclosed herewith."),
        h("Enclosures"), p(f"1. Certificate of shares or debentures or other securities: certificate no. {joined(k.old) or '[certificate no.]'}\n2. If no certificate is issued, letter of allotment: not applicable\n3. Others, specify: copy of the PAN card of the Transferee"),
        t([["Stamps, or e-stamp certificate" + (f" no. {x.stamp_no}" if x.stamp_no else "")], ["\n\n\n"]], [16]),
        h("For office use only"), t([["Checked by", ""], ["Signature tallied by", ""], ["Entered in the register of transfer on", "                         vide transfer no."], ["Approval date", day(k.meeting["on"]) if k.decided == "approved" and k.meeting else ""], ["Power of attorney, probate, death certificate or letter of administration registered on", "                         at no."]], [7.5, 8.5], head=False),
        h("On the reverse page of the certificate"), t([["Name of the Transferor", "Name of the Transferee", "No. of shares", "Date of transfer", "Signature of the authorised signatory"], [k.who("giver"), k.who("to"), inr(x.shares), day(k.meeting["on"]), "\n"] if x.endorse and k.decided == "approved" and k.meeting else ["", "", "", "", "\n"]], [3.8, 3.8, 2.4, 2.6, 3.4])]


def gift(k: Case) -> list[E]:
    return [c("DECLARATION OF GIFT OF SHARES"), p(f"I, {k.who('giver')}, holding Folio {k.detail('giver', 'folio', 'folio')} in {k.f.name}, declare that I give {k.what}, to {k.who('to')}, my {k.x.relation or '[relation]'}, out of natural love and affection, and that I have not received and will not receive any money or other consideration for them."),
            p("I make this gift of my own will. The shares are not pledged or charged."), sign([k.who("giver"), "Donor"], ["Date:", "Place:"]), h("Acceptance"), p("I accept this gift of shares."), sign([k.who("to"), "Donee"], ["Date:", "Place:"]), h("Witnesses"), t([["Name and address", "Signature"], ["1.\n", ""], ["2.\n", ""]], [10, 6])]


def claim(k: Case) -> list[E]:
    x, f = k.x, k.f
    late, to = f"the late {k.who('giver')}, who died on {day(x.died_on) if x.died_on else '[date of death]'}", k.who("to")
    mine = AS.get(x.claims_as) or "[nominee, executor or legal heir]"
    encl = [f"Share certificate no. {joined(k.old) or '[certificate no.]'}", "Copy of the death certificate", x.proof or PROOF.get(x.claims_as) or "[proof of the right]", *(["No objection of the other legal heirs"] if x.claims_as != "nominee" else []), "Indemnity", "Copy of my PAN card"]
    out = [p("Date:", align="R"), p(_company(k)), p("**Subject: Transmission of shares**", align="L"), p(f"{k.what[0].upper() + k.what[1:]}, stand in the name of {late}, under Folio {k.detail('giver', 'folio', 'folio')}. I claim these shares as {mine} of the deceased."),
           p("Please enter my name in the register of members as their holder. I enclose:"), p("\n".join(f"{n}. {y}" for n, y in enumerate(encl, 1))), sign([to, f"Address: {k.detail('to', 'address', 'address of the claimant')}", f"PAN: {k.detail('to', 'pan', 'PAN')}"])]
    if x.claims_as != "nominee":
        out += [BR, c("NO OBJECTION OF THE OTHER LEGAL HEIRS"), p(f"We are the legal heirs of {late}. We have no objection to {k.what}, in {f.name}, being registered in the name of {to}, and we give up our claim on them against the Company."), t([["Name", "Relation with the deceased", "Age", "Signature"], *[["\n", "", "", ""]] * 3], [5, 4.5, 2, 4.5]), p("Date:\nPlace:")]
    return [*out, BR, c("INDEMNITY"), p("To be made on stamp paper of the value that applies in the State."),
            p(f"I, {to}, request {f.name} to register in my name {k.what}, which stand in the name of {late}. In consideration of this, I undertake to make good any loss, cost or claim that the Company or its Directors may suffer because the shares were registered in my name, and to give up the shares if another person proves a better right to them."), sign([to, "Date:", "Place:"], ["Witnesses", "1.", "2."])]


def value(k: Case) -> list[E]:
    v, x = fair(k), k.x.fair
    nil = lambda n: inr(round(n, 2)) if n else "Nil"
    verdict = [["Price of this transfer, a share", "Nil, a gift" if k.x.how == "gift" else rs(round(k.x.price / k.x.shares, 2)) if k.x.price is not None else "[price]"], ["Fair value of all the shares", rs(v["whole"])], ["Price of all the shares", "Nil" if k.x.how == "gift" else rs(k.x.price) if k.x.price is not None else "[price]"], ["Under the fair value by", "[price]" if v["gap"] is None else rs(v["gap"]) if v["gap"] else "Nil"]]
    if k.x.how == "transfer":
        verdict += [["Seller, section 79", "The fair value is taken in place of the price" if v["gap"] else "The price itself is taken"], ["Buyer, section 92", "The difference is income, unless an exception fits" if v["gap"] and v["gap"] > 50000 else "Nothing to add"]]
    else:
        verdict += [["Receiver, section 92", "Income if over Rs. 50,000, unless it is from a relative or another exception fits"]]
    return [*top(c(k.f.name.upper(), 14, after=1)), c("FAIR VALUE OF AN UNQUOTED EQUITY SHARE", after=1), c("Income-tax Rules, 2026, rule 57. For sections 79 and 92 of the Income-tax Act, 2025", 10, False, 10), p(f"Figures of {day(x.on) if x.on else '[date of the figures]'}."),
            t([["", "Particulars", "Rs."], ["A", "Assets in the balance sheet, other than those in B, C and D, less income-tax paid and amounts that are not real assets", nil(x.a)], ["B", "Jewellery and artistic work, at open market price by the report of a registered valuer", nil(x.b)], ["C", "Shares and securities, at their fair value under the rule", nil(x.c)], ["D", "Immovable property, at the value for stamp duty", nil(x.d)], ["L", "Liabilities, other than share capital, reserves, and the items the rule leaves out", nil(x.l)], ["", "A + B + C + D less L", inr(round(v["net"], 2))], ["PE", "Paid-up equity share capital", inr(v["pe"])], ["PV", "Paid-up value of one share", inr(v["pv"])], ["", "Fair value of one share: (A + B + C + D less L) x PV / PE", inr(v["each"])]], [1.2, 11.3, 3.5], right=(2,), strong=(6, 9)),
            t(verdict, [8, 8], head=False), p("This is a working. The rule looks at the day of the transfer, so the person who signs has to check the figures of that day."), sign(["Checked by:", "Date:"])]


def letters(k: Case) -> list[E]:
    """To the one who got the shares, and to the one who has some left."""
    x, f, on = k.x, k.f, k.given or k.f.today
    did, when = "transmission" if k.dead else "transfer", day(k.meeting["on"]) if k.meeting else "[date of the meeting]"

    def one(side: str, folio: str, body: list[str]) -> list[E]:
        return [*letterhead(f, on), p(day(on), align="R"), p(f"To\n{k.who(side)}\nFolio {folio}\n{k.detail(side, 'address', 'address of ' + k.who(side))}"), p(f"**Subject: {did.capitalize()} of shares registered**", align="L"), *[p(y) for y in body], p(_for(f), after=0), sign(f.signer(x.by, on))]

    got = f"Share certificate no. {joined(k.old)}, endorsed in your name, is enclosed." if x.endorse else f"Share certificate no. {k.cert}, for distinctive numbers {k.numbers}, is enclosed."
    take = "Please sign the copy of this letter to say that you have received it."
    out = one("to", k.folio, [f"The Board of Directors approved the {did} of {inr(x.shares)} {share(x.cls)} from {'the late ' if k.dead else ''}{k.who('giver')} to you on {when}. Your name is entered in the register of members under Folio {k.folio}.", f"{got} {take}"])
    if not k.dead:
        out += [BR, *one("giver", k.detail("giver", "folio", "folio"), [f"The Board of Directors approved the transfer of {inr(x.shares)} {share(x.cls)} from you to {k.who('to')} on {when}." + ("" if x.endorse else f" Share certificate no. {joined(k.old)} is cancelled."), *([f"Share certificate no. {joined(list(k.rest.values()))}, for the balance of your shares, is enclosed. {take}"] if k.rest else [])])]
    return out


def refusal(k: Case) -> list[E]:
    x, f, on = k.x, k.f, k.f.today
    to = k.who("to") if k.dead else f"1. {k.who('giver')}, Transferor\n2. {k.who('to')}, Transferee"
    paper = f"Your claim for the transmission of {k.what}, was" if k.dead else f"Form SH-4 dated {day(x.sh4_date) if x.sh4_date else '[date of the form]'}, for the transfer of {k.what}, was"
    return [*letterhead(f, on), p(day(on), align="R"), p(f"To\n{to}"), c(f"NOTICE OF REFUSAL TO REGISTER A {'TRANSMISSION' if k.dead else 'TRANSFER'}"), p(f"{paper} received by the Company on {day(k.came) if k.came else '[date of receipt]'}."),
            p(f"The Board of Directors considered it at its meeting held on {day(k.meeting['on']) if k.meeting else '[date of the meeting]'} and refused to register it under section 58 of the Companies Act, 2013 and {x.refuse_article or '[article number]'} of the articles of association, for this reason:"), p(x.reason.strip() or "[reason of the Board]"),
            p(f"{'The papers' if k.dead else 'Form SH-4 and the share certificate'} are returned with this letter. {'You' if k.dead else 'The Transferee'} may appeal to the National Company Law Tribunal within 30 days of receiving this notice."), p(_for(f), after=0), sign(f.signer(x.by, on))]


def papers(k: Case) -> list[Paper]:
    """The papers of the transfer itself. Those of the Board meeting come with the meeting."""
    x, before, after = k.x, "Before the Board meeting", "After the decision"
    out = []
    if k.dead:
        out.append(Paper("claim", "Claim, " + ("" if x.claims_as == "nominee" else "no objection of the other heirs ") + "and indemnity", before, lambda: claim(k), False))
    else:
        if x.offer == "yes":
            out.append(Paper("offer", "Letter of the shareholder, offer to the others and their reply", before, lambda: offer(k), False))
        out.append(Paper("sh4", "Form SH-4, filled, to sign and stamp", before, lambda: sh4(k), False))
        if x.how == "gift":
            out.append(Paper("gift", "Declaration of gift, with acceptance", before, lambda: gift(k), False))
        if fair(k):
            out.append(Paper("fair", "Fair value working, for income tax", before, lambda: value(k), False))
    if x.board == "refuse":
        out.append(Paper("refusal", "Letter of refusal", after, lambda: refusal(k), later="" if k.decided else "After the Board refuses"))
    else:
        out.append(Paper("letters", "Letters with the certificates", after, lambda: letters(k), later="" if k.decided else "After the Board approves"))
    return out
