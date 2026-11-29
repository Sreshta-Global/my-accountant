"""Blocked and restricted input tax credit: built-in rules by HSN/SAC and by expense account name, plus the firm's own changes.

Blocked: Section 17(5) credit that is not available for most businesses.
Restricted: credit that depends on facts the books don't show (who the business is, what the spend was for), to be looked at.
A rule matches an HSN/SAC by prefix, or an account by any of its words (all words of one alternative must appear).
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ItcRule


@dataclass
class Rule:
    code: str
    match: str  # hsn | account
    pattern: str  # hsn: "8703" or "8703,8711"; account: "staff welfare|refreshment|canteen"
    category: str
    level: str  # blocked | restricted
    section: str
    note: str = ""
    builtin: bool = True
    is_active: bool = True
    id: int | None = None


BUILTIN: list[Rule] = [
    # ---- by HSN / SAC
    Rule("hsn-motor-car", "hsn", "8703,8711", "Motor vehicles for people (13 seats or fewer)", "blocked", "17(5)(a)",
         "Allowed only when the vehicle is sold on, used to carry passengers for hire, or for driving lessons."),
    Rule("hsn-food-service", "hsn", "99633", "Food and beverage services", "blocked", "17(5)(b)(i)",
         "Allowed only when used to make the same kind of supply, or provided because the law requires it."),
    Rule("hsn-outdoor-catering", "hsn", "996334,996335", "Outdoor catering", "blocked", "17(5)(b)(i)"),
    Rule("hsn-beauty", "hsn", "999721,999722", "Beauty treatment and cosmetic surgery", "blocked", "17(5)(b)(i)"),
    Rule("hsn-health", "hsn", "99931", "Health services", "blocked", "17(5)(b)(i)",
         "Allowed only where the law makes the employer provide it."),
    Rule("hsn-fitness", "hsn", "999723", "Health and fitness centre", "blocked", "17(5)(b)(ii)"),
    Rule("hsn-life-health-insurance", "hsn", "997131,997132", "Life and health insurance", "blocked", "17(5)(b)(i)",
         "Allowed only where the law makes the employer provide it."),
    Rule("hsn-rent-a-cab", "hsn", "996601", "Rent-a-cab and passenger transport", "blocked", "17(5)(b)(i)",
         "Allowed only where the law makes the employer provide it, or for the same kind of supply."),
    Rule("hsn-motor-insurance", "hsn", "997133", "Motor vehicle insurance", "restricted", "17(5)(ab)",
         "Blocked when the vehicle's own credit is blocked."),
    Rule("hsn-vehicle-repairs", "hsn", "998714", "Repair and maintenance of motor vehicles", "restricted", "17(5)(ab)",
         "Blocked when the vehicle's own credit is blocked."),
    Rule("hsn-construction", "hsn", "9954", "Construction and works contract", "restricted", "17(5)(c),(d)",
         "Blocked when it builds immovable property (other than plant and machinery) and is capitalised."),
    Rule("hsn-club", "hsn", "99959", "Club and membership services", "restricted", "17(5)(b)(ii)",
         "Club membership is blocked; professional body memberships are allowed."),
    Rule("hsn-food-goods", "hsn", "16,17,18,19,20,21,22", "Food and drinks (goods)", "restricted", "17(5)(b)(i)",
         "Blocked when bought for staff or guests; allowed when resold or used to make food for sale."),
    # ---- by expense account name
    Rule("acc-food", "account", "staff welfare|refreshment|canteen|meals|food|catering|pantry|tea and coffee|beverages",
         "Food, beverages and staff welfare", "blocked", "17(5)(b)(i)"),
    Rule("acc-gifts", "account", "gift|free sample|samples|diwali", "Gifts and free samples", "blocked", "17(5)(h)"),
    Rule("acc-fitness", "account", "gym|fitness", "Health and fitness centre", "blocked", "17(5)(b)(ii)"),
    Rule("acc-club", "account", "club|membership", "Club and membership fees", "restricted", "17(5)(b)(ii)",
         "Club membership is blocked; professional body memberships are allowed."),
    Rule("acc-cab", "account", "rent a cab|cab hire|taxi|cab charges", "Rent-a-cab", "blocked", "17(5)(b)(i)"),
    Rule("acc-insurance", "account", "life insurance|health insurance|medical insurance|mediclaim|group insurance|keyman",
         "Life and health insurance", "blocked", "17(5)(b)(i)"),
    Rule("acc-medical", "account", "medical|hospital", "Medical expenses", "restricted", "17(5)(b)(i)"),
    Rule("acc-beauty", "account", "beauty|cosmetic|salon|grooming", "Beauty treatment", "blocked", "17(5)(b)(i)"),
    Rule("acc-leave-travel", "account", "leave travel|ltc|vacation|holiday|tour package", "Travel benefits to employees on leave",
         "blocked", "17(5)(b)(iii)"),
    Rule("acc-vehicle", "account", "motor car|vehicle|car hire|car expenses|car running|fuel", "Motor vehicles and their running",
         "restricted", "17(5)(a),(ab)", "Blocked for cars and two-wheelers unless used for hire, resale or driving lessons."),
    Rule("acc-building", "account", "building|construction|civil work|capital work|cwip|interior|renovation|furniture and fixtures",
         "Construction of immovable property", "restricted", "17(5)(c),(d)", "Blocked when capitalised as immovable property."),
    Rule("acc-personal", "account", "personal|drawings", "Personal use", "blocked", "17(5)(g)"),
    Rule("acc-lost", "account", "lost|stolen|destroyed|written off|write off|shortage", "Goods lost, stolen, destroyed or written off",
         "blocked", "17(5)(h)"),
    Rule("acc-csr", "account", "csr|donation", "CSR spend and donations", "restricted", "17(5)(fa)",
         "CSR spend under section 135 of the Companies Act is blocked."),
]


def rules_for(db: Session, firm_id: int) -> list[Rule]:
    """The built-in rules with the firm's switches applied, then the firm's own rules."""
    rows = list(db.scalars(select(ItcRule).where(ItcRule.firm_id == firm_id).order_by(ItcRule.id)))
    off = {r.builtin: r.is_active for r in rows if r.builtin}
    out = [Rule(**{**asdict(r), "is_active": off.get(r.code, True)}) for r in BUILTIN]
    for r in rows:
        if not r.builtin:
            out.append(Rule(f"own-{r.id}", r.match, r.pattern, r.category, r.level, r.section, r.note or "", builtin=False,
                            is_active=r.is_active, id=r.id))
    return out


def _words(s: str) -> str:
    return " " + re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip() + " "


def match_hsn(rules: list[Rule], hsn: str) -> Rule | None:
    """The rule with the longest matching HSN/SAC prefix."""
    h = re.sub(r"\D", "", hsn or "")
    if not h:
        return None
    best, size = None, 0
    for r in rules:
        if r.is_active and r.match == "hsn":
            for p in r.pattern.replace(" ", "").split(","):
                if p and h.startswith(p) and len(p) > size:
                    best, size = r, len(p)
    return best


def match_account(rules: list[Rule], name: str) -> Rule | None:
    """The first account rule one of whose alternatives appears in the account name, each word starting a word there."""
    w = _words(name)
    if not w.strip():
        return None
    for r in rules:
        if r.is_active and r.match == "account":
            for alt in r.pattern.split("|"):
                a = _words(alt).rstrip()  # words may run on: "gift" finds "Gifts to customers"
                if a.strip() and a in w:
                    return r
    return None
