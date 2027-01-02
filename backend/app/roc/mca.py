"""What MCA has of a company, by its CIN or LLPIN: from Verizol (a paid data company, with the directors), from the open data of the
Government (data.gov.in), or from MCA's own master data page that a person opened and copied. The app never signs in to MCA. Nothing here changes a record: it only reads, and app.api.roc_mca puts it beside the record."""

from __future__ import annotations

import io
import logging
import re
import zipfile
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import httpx
from openpyxl import load_workbook

URL = "https://api.data.gov.in/resource/4dbe5667-7b6b-41d7-82af-211562424d9a"  # Registrars of Companies (RoC)-wise Company Master Data
WAIT = httpx.Timeout(30, connect=10)
ASK = {"User-Agent": "MyAccountant/1.0", "Accept": "application/json"}  # left to itself, httpx gets no answer from the site
CIN = re.compile(r"[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}")
LLPIN = re.compile(r"[A-Z]{3}-\d{4}")
TEST = "L85110KA1981PLC013115"  # a large listed company, asked for only to try a new key


class Bad(ValueError):
    """Why nothing could be fetched or read, in words for staff."""


class _NoKey(logging.Filter):
    """httpx writes each address it asks to the log, and this address carries the firm's key."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "api-key=" not in record.getMessage()


logging.getLogger("httpx").addFilter(_NoKey())


def number(text: str) -> str:
    """A CIN or LLPIN as MCA writes it."""
    t = re.sub(r"[\s‐-―]", lambda m: "" if m[0].isspace() else "-", text or "").upper()
    if re.fullmatch(r"[A-Z]{3}\d{4}", t):
        t = f"{t[:3]}-{t[3:]}"
    if CIN.fullmatch(t) or LLPIN.fullmatch(t):
        return t
    raise Bad("This is not a CIN or LLPIN. A CIN has 21 letters and digits, such as U12345KA2020PTC123456. An LLPIN looks like AAA-1234.")


def kind(no: str, cls: str = "") -> str:
    """private_company | opc | llp | public | '' when it can't be told."""
    c = cls.lower()
    if LLPIN.fullmatch(no):
        return "llp"
    if "one person" in c or no[12:15] == "OPC":
        return "opc"
    if c.startswith("private") or no[12:15] in ("PTC", "FTC"):
        return "private_company"
    return "public" if c.startswith("public") or no[12:15] in ("PLC", "FLC") else ""


# ---- words and numbers as they come --------------------------------------------------------------------------------------------
EMPTY = {"", "-", "--", "na", "n/a", "nil", "null", "none", "not available", "not applicable"}


def text(v) -> str:
    t = " ".join(str(v if v is not None else "").split())
    return "" if t.lower() in EMPTY else t


def amount(v) -> str:
    try:
        return str(Decimal(re.sub(r"[,\s₹]|rs\.?", "", text(v), flags=re.I)).quantize(Decimal("0.01")))
    except InvalidOperation:
        return ""


DMY = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})")
MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}


def day(v, american: bool = False) -> str:
    if isinstance(v, datetime | date):
        return v.isoformat()[:10]
    t, p = text(v), None
    if m := re.match(r"(\d{4})-(\d\d)-(\d\d)", t):
        p = (int(m[1]), int(m[2]), int(m[3]))
    elif m := DMY.match(t):
        p = (int(m[3]), int(m[1]), int(m[2])) if american else (int(m[3]), int(m[2]), int(m[1]))
    elif (m := re.match(r"(\d{1,2})[ -]([A-Za-z]{3})[a-z]*[ -,]+(\d{4})", t)) and m[2].lower() in MONTHS:
        p = (int(m[3]), MONTHS[m[2].lower()], int(m[1]))
    try:
        return date(*p).isoformat() if p else ""
    except ValueError:
        return ""


def address(v) -> str:
    """One line, without the parts that the open data gives twice."""
    out: list[str] = []
    for part in re.sub(r"(?:(\d{6})\s*-\s*India|India\s*-\s*(\d{6}))\s*$", lambda m: m[1] or m[2], text(v), flags=re.I).split(","):
        part = " ".join(part.split())
        if part and (not out or out[-1].lower() != part.lower()):
            out.append(part)
    return ", ".join(out)


def roc(v) -> str:
    return re.sub(r"^(roc|registrar of companies)[\s,-]+", "", text(v), flags=re.I)


def same_name(a: str, b: str) -> bool:
    def plain(t: str) -> str:
        t = re.sub(r"\(?\bopc\b\)?|\bone person company\b", " ", t.lower().replace("&", " and "))
        for long, short in (("private", "pvt"), ("limited liability partnership", "llp"), ("limited", "ltd")):
            t = re.sub(rf"\b{long}\b", short, t)
        return re.sub(r"[\W_]|^the\b", "", t)
    return plain(a) == plain(b)


BLANK = {k: "" for k in ("cin", "name", "type", "incorporated", "roc", "office", "email", "status", "class", "category", "authorised", "paid_up", "listed", "industry", "agm_on", "balance_on", "source", "as_on")}


def _done(f: dict) -> dict:
    f["type"] = kind(f["cin"], f["class"])
    return f


# ---- data.gov.in ------------------------------------------------------------------------------------------------------------------
def fetch(key: str, no: str) -> dict:
    """What the open data has of this number. It is a copy that MCA gives from time to time: no directors, charges or filings."""
    try:
        r = httpx.get(URL, params={"api-key": key, "format": "json", "limit": 1, "filters[CIN]": no}, headers=ASK, timeout=WAIT)
        j = r.json()
    except (httpx.HTTPError, ValueError):  # the error names the address, and the key with it: not passed on
        raise Bad("data.gov.in did not answer. Try again after some time.") from None
    if not isinstance(j, dict):
        raise Bad("data.gov.in gave an answer that can't be read. Try again after some time.")
    said = str(j.get("error") or "")
    if r.status_code == 429 or "limit" in said.lower():
        raise Bad("data.gov.in says that too many were asked with this key. Try again after some minutes.")
    if r.status_code in (401, 403) or "key" in said.lower():
        raise Bad("data.gov.in does not accept the firm's key. A Super Admin can type a new one.")
    if r.status_code != 200 or not isinstance(j.get("records"), list):
        raise Bad("data.gov.in could not give the details now. Try again after some time.")
    d = next((x for x in j["records"] if isinstance(x, dict) and text(x.get("CIN")).upper() == no), None)
    if d is None:
        raise Bad(f"{no} is not in the open data of MCA. Check the number. A new company comes there only some time after it is formed, so copy MCA's own page in place of it.")
    return _done({**BLANK, "cin": no, "name": text(d.get("CompanyName")), "incorporated": day(d.get("CompanyRegistrationdate_date")), "roc": roc(d.get("CompanyROCcode")), "office": address(d.get("Registered_Office_Address")), "status": text(d.get("CompanyStatus")),
                  "class": text(d.get("CompanyClass")), "category": ", ".join(x for x in (text(d.get("CompanyCategory")), text(d.get("CompanySubCategory"))) if x), "authorised": amount(d.get("AuthorizedCapital")), "paid_up": amount(d.get("PaidupCapital")),
                  "listed": text(d.get("Listingstatus")), "industry": text(d.get("CompanyIndustrialClassification")), "source": "data.gov.in", "as_on": day(j.get("updated_date"))}) | {"directors": None, "charges": None}


# ---- Verizol ------------------------------------------------------------------------------------------------------------------------
VERIZOL = "https://api.verizol.ai/v1"
SAID = {401: "Verizol does not accept the firm's key. A Super Admin can type a new one.", 402: "The lookups of Verizol are used up. Buy more on verizol.ai, or wait for the free ones of the next month.",
        403: "Verizol has paused the firm's key or account. See it on verizol.ai.", 429: "Verizol says that too many were asked with this key. Try again after a minute."}


def _verizol(key: str, path: str) -> httpx.Response:
    try:
        r = httpx.get(f"{VERIZOL}/{path}", params=None, headers={**ASK, "Authorization": f"Bearer {key}"}, timeout=WAIT)
    except httpx.HTTPError:
        raise Bad("Verizol did not answer. Try again after some time.") from None
    if r.status_code in SAID:
        raise Bad(SAID[r.status_code])
    return r


def try_verizol(key: str) -> None:
    """Verizol looks at the key before it looks at the number, and an error costs nothing: so a key is tried with a number that is none."""
    if _verizol(key, "companies/X").status_code != 400:
        raise Bad("Verizol could not be reached properly. Try again after some time.")


def verizol(key: str, no: str) -> dict:
    """The details of this number with the directors or partners of now. One lookup of the firm's account; an error costs none."""
    llp = bool(LLPIN.fullmatch(no))
    r = _verizol(key, f"{'llps' if llp else 'companies'}/{no}")
    if r.status_code == 404:
        raise Bad(f"Verizol does not have {no}. Check the number. A new company comes there only some time after it is formed.")
    try:
        j = r.json()
        d, meta = j["data"], j.get("meta") or {}
        if r.status_code != 200 or text(d["llpin" if llp else "cin"]).upper() != no:
            raise ValueError
        at = d if llp else d.get("contact") or {}
        people = [_sits(x, llp) for x in d["partners" if llp else "directors"] if text(x.get("name")) and (not llp or x.get("left_on") or x.get("status") == "ACTIVE")]
    except (ValueError, KeyError, TypeError, AttributeError):
        raise Bad("Verizol could not give the details now. Try again after some time.") from None
    office = address(at.get("address"))
    for more in (d.get("state"), d.get("pincode")):  # its address is the line and the town only
        office += f", {text(more)}" if office and text(more) and text(more).lower() not in office.lower() else ""
    mail, left = text(at.get("email")).lower(), meta.get("credits_remaining")
    return _done({**BLANK, "cin": no, "name": text(d.get("llp_name" if llp else "company_name")), "incorporated": day(d.get("incorporation_date")), "roc": roc(d.get("roc")), "office": office, "email": "" if "*" in mail else mail, "status": text(d.get("status")).replace("_", " ").capitalize(),
                  "class": text(d.get("class")), "category": ", ".join(x for x in (text(d.get("category")), text(d.get("sub_category"))) if x), "authorised": amount(d.get("authorized_capital")), "paid_up": amount(d.get("paid_up_capital")),
                  "listed": {True: "Listed", False: "Unlisted"}.get(d.get("listed"), ""), "industry": text(d.get("activity")), "source": "Verizol", "as_on": day(d.get("last_updated"))}) | {"directors": people, "people_on": day(d.get("last_updated")), "charges": None, "left": left if isinstance(left, int) else None, "more": max(0, (d.get("partners_total") or 0) - len(d["partners"])) if llp else 0}


def _sits(x: dict, llp: bool) -> dict:
    who = _who(text(x.get("din")).upper()) or {"din": "", "pan": ""}
    return {**who, "name": text(x["name"])[:200], "post": "Partner" if llp else text(x.get("designation"))[:80], "from": day(x.get("joined_on" if llp else "appointment_date")), "to": day(x.get("left_on"))}


# ---- MCA's master data page, copied by a person ----------------------------------------------------------------------------------------
LABELS = {
    "cin": ("cin", "llpin", "cin/llpin", "corporate identification number", "corporate identity number"), "name": ("company name", "llp name", "company/llp name", "name of the company"), "roc": ("roc name", "roc code", "roc", "roc (name and office)", "roc name and office"),
    "category": ("company category", "category of company"), "sub": ("company subcategory", "company sub category", "subcategory of the company", "subcategory of company"), "class": ("class of company", "company class"),
    "authorised": ("authorised capital", "authorized capital"), "paid_up": ("paid up capital", "paidup capital"), "incorporated": ("date of incorporation",), "office": ("registered address", "registered office address", "address of registered office"),
    "email": ("email id", "email", "email address"), "listed": ("whether listed or not", "listed in stock exchange(s) (y/n)", "listed in stock exchange"), "agm_on": ("date of last agm",), "balance_on": ("date of balance sheet", "date of latest balance sheet"),
    "status": ("company status", "llp status", "company status (for efiling)"), "authorised_llp": ("total obligation of contribution",), "industry": ("main division of business activity to be carried out in india", "description of main division"),
    "": ("registration number", "number of members", "address other than r/o where all or any books of account and papers are maintained", "address at which the books of account are maintained", "active compliance", "suspended at stock exchange", "suspended at stock exchange(s)",
         "rd", "rd name", "rd (name and region)", "number of partners", "number of designated partners", "previous firm/company details, if applicable", "strike off/amalgamated/transferred date", "status under cirp", "jurisdiction", "company information", "company master data", "llp master data",
         "master data", "index of charges", "charges", "director details", "director/signatory details", "directors/signatory details", "export to excel", "back", "print"),
}


def _plain(t: str) -> str:
    t = re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()
    return re.sub(r" (in )?(rs|inr|applicable in case of company without share capital)$", "", t)


KNOWN = {_plain(n): k for k, names in LABELS.items() for n in names}
D_HEADS = {"din pan": "no", "din": "no", "din dpin pan": "no", "din dpin": "no", "name": "name", "designation": "post", "date of appointment": "from", "begin date": "from", "cessation date": "to", "date of cessation": "to", "end date": "to"}
C_HEADS = {"charge id": "id", "srn": "srn", "charge holder name": "holder", "name of charge holder": "holder", "date of creation": "on", "date of modification": "changed", "date of satisfaction": "paid", "amount": "amount", "charge amount": "amount", "address": "address"}
DIN, PAN, MASKED, CHARGE = re.compile(r"\d{6,8}"), re.compile(r"[A-Z]{5}\d{4}[A-Z]"), re.compile(r"[A-Z*X]{5,9}\d{0,4}[A-Z*]?", re.I), re.compile(r"\d{8,9}")


def rows_of(data: bytes) -> list[list]:
    """Every sheet of an Excel file, one after the other."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
        out = [list(r) for ws in wb for r in ws.iter_rows(values_only=True, max_row=3000, max_col=40)]
    except (zipfile.BadZipFile, KeyError, ValueError, OSError) as x:
        raise Bad("This file can't be read. Save it from Excel as .xlsx, or copy the page and paste it.") from x
    return out


def read(what: str | list[list]) -> dict:
    """The page as it was pasted, or the rows of an Excel file."""
    rows = [ln.split("\t") if "\t" in ln else re.split(r" {3,}|\|", ln) for ln in what.splitlines()] if isinstance(what, str) else what
    rows = [[" ".join(x.split()) if isinstance(x, str) else x for x in r] for r in rows if any(text(x) for x in r)]
    seen = [m for r in rows for x in r if (m := DMY.match(text(x)))]
    us = any(int(m[2]) > 12 for m in seen) and not any(int(m[1]) > 12 for m in seen)  # month first
    marks = []  # where the two tables start
    for i, r in enumerate(rows):
        heads = [_plain(text(x)) for x in r]
        if any(D_HEADS.get(h) == "no" for h in heads):
            marks.append((i, "directors"))
        elif any(h in ("charge id", "charge holder name") for h in heads) and (not marks or marks[-1][1] != "charges"):
            marks.append((i, "charges"))
    first = marks[0][0] if marks else len(rows)
    f = _labels(rows[:first] + [r for i, r in enumerate(rows[first:], first) if any(_plain(text(x)) in KNOWN for x in r)], us)
    tables: dict[str, list | None] = {"directors": None, "charges": None}
    for n, (i, name) in enumerate(marks):
        part = rows[i:marks[n + 1][0] if n + 1 < len(marks) else len(rows)]
        got = (_directors if name == "directors" else _charges)(part, us)
        tables[name] = [*(tables[name] or []), *(x for x in got if x not in (tables[name] or []))]
    if not f["cin"] and not any(tables.values()):
        raise Bad("No company details were found in this. Open View Company/LLP Master Data on the MCA site, and copy the whole page.")
    return f | tables


def _labels(rows: list[list], us: bool) -> dict:
    cells = []
    for r in rows:
        for x in r:
            t = text(x) if not isinstance(x, datetime | date) else x.isoformat()[:10]
            m = re.match(r"([^:]{2,90}):\s*(.*)$", t)
            cells += [m[1].strip(), m[2].strip()] if m and _plain(m[1]) in KNOWN else [t]
    got: dict[str, str] = {}
    at = [(i, KNOWN[_plain(t)]) for i, t in enumerate(cells) if _plain(t) in KNOWN]
    for n, (i, k) in enumerate(at):
        end = at[n + 1][0] if n + 1 < len(at) else len(cells)
        v = [x for x in cells[i + 1:min(end, i + 5)] if x]
        if k and v and k not in got:
            got[k] = ", ".join(x.strip(" ,") for x in v) if k == "office" else v[0]
    no = got.get("cin", "").upper()
    f = {**BLANK, "cin": no if CIN.fullmatch(no) or LLPIN.fullmatch(no) else "", "source": "MCA"}
    f |= {k: text(got.get(k)) for k in ("name", "status", "class", "listed", "industry")} | {k: day(got.get(k), us) for k in ("incorporated", "agm_on", "balance_on")}
    f |= {"roc": roc(got.get("roc")), "office": address(got.get("office")), "category": ", ".join(x for x in (text(got.get("category")), text(got.get("sub"))) if x), "authorised": amount(got.get("authorised")), "paid_up": amount(got.get("paid_up"))}
    f["email"] = m[0].lower() if (m := re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", re.sub(r"\[at\]", "@", re.sub(r"\[dot\]", ".", got.get("email", ""))))) else ""
    return _done(f) if f["cin"] else f


def _by_heads(part: list[list], heads: dict[str, str]) -> list[dict] | None:
    """Rows under their headings, when each row came as one line."""
    at = {heads[h]: i for i, x in enumerate(part[0]) if (h := _plain(text(x))) in heads}
    return [{k: r[i] if i < len(r) else "" for k, i in at.items()} for r in part[1:] if len(r) > max(at.values()) - 2 and len(r) > 2] if len(at) > 2 else None


def _groups(part: list[list], heads: dict[str, str], start) -> list[list]:
    """The cells of each row, when every cell came on a line of its own."""
    out: list[list] = []
    for x in (x for r in part for x in r):
        if _plain(text(x)) in heads or _plain(text(x)) in ("sno", "s no", "sr no", "signatory", "surrendered din"):
            continue
        if start(text(x)):
            out.append([x])
        elif out:
            out[-1].append(x)
    return out


def _slots(cells: list, us: bool) -> tuple[list[str], int]:
    """The dates that follow each other, '' for a dash, and where they end."""
    out, i = [], 0
    while i < len(cells) and (day(cells[i], us) or str(cells[i] if cells[i] is not None else "").strip().lower() in EMPTY):
        out.append(day(cells[i], us))
        i += 1
    return out, i


def _who(no: str) -> dict | None:
    if DIN.fullmatch(no):
        return {"din": no.zfill(8), "pan": ""}
    return {"din": "", "pan": no if PAN.fullmatch(no) else ""} if PAN.fullmatch(no) or ("*" in no and MASKED.fullmatch(no)) else None


def _directors(part: list[list], us: bool) -> list[dict]:
    rows = _by_heads(part, D_HEADS)
    if rows is None:
        rows = []
        for g in _groups(part, D_HEADS, lambda t: _who(t) is not None):
            k = next((i for i, x in enumerate(g[1:], 1) if day(x, us)), len(g))
            words, (dates, _) = [text(x) for x in g[1:k] if text(x)], _slots(g[k:], us)
            rows.append({"no": g[0], "name": words[0] if words else "", "post": words[1] if len(words) > 1 else "", "from": dates[0] if dates else "", "to": dates[1] if len(dates) > 1 else ""})
    out = []
    for r in rows:
        who = _who(text(r["no"]).upper())
        if who and text(r.get("name")):
            out.append({**who, "name": text(r["name"])[:200], "post": text(r.get("post"))[:80], "from": day(r.get("from"), us), "to": day(r.get("to"), us)})
    return out


def _charges(part: list[list], us: bool) -> list[dict]:
    rows = _by_heads(part, C_HEADS)
    if rows is None:
        rows = []
        for g in _groups(part, C_HEADS, lambda t: bool(CHARGE.fullmatch(t))):
            k = next((i for i, x in enumerate(g[1:], 1) if day(x, us)), len(g))
            dates, n = _slots(g[k:], us)
            rest = g[k + n:]
            sure = len(dates) > 2
            rows.append({"id": g[0], "holder": " ".join(text(x) for x in g[1:k]).strip(), "on": dates[0] if dates else "", "changed": dates[1] if sure else "", "paid": dates[2] if sure else "", "amount": rest[0] if rest else "", "address": rest[1] if len(rest) > 1 else "", "other": next((d for d in dates[1:] if d), "") if not sure else ""})
    out = []
    for r in rows:
        if text(r.get("holder")) and (day(r.get("on"), us) or amount(r.get("amount"))):
            out.append({"charge_id": text(r.get("id"))[:30], "holder": text(r["holder"])[:600], "on": day(r.get("on"), us), "changed": day(r.get("changed"), us), "paid": day(r.get("paid"), us), "other": r.get("other", ""), "amount": amount(r.get("amount")), "address": address(r.get("address"))[:600]})
    return out
