"""Private details become codes before a text goes to an AI, and the codes become the details again in its answer.

What the app knows of the client is looked for first, however it is spaced or abbreviated; then everything that has the
shape of a GSTIN, PAN, phone number and so on; then names after words such as "Shri" or "Supplier:". Nothing finds every
name in every scan, so a person reads the clean copy before it is used and can hide any other word."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# code -> what staff read
KINDS = {
    "CLIENT": "Client name", "GSTIN": "GSTIN", "PAN": "PAN", "TAN": "TAN", "CIN": "CIN or LLPIN", "AADHAAR": "Aadhaar", "NOTICE-NO": "Notice number",
    "BANK": "Bank account", "ADDRESS": "Address", "PHONE": "Phone", "EMAIL": "Email", "PERSON": "Person", "PARTY": "Other party", "REF": "Reference number",
    "PRIVATE": "Hidden by you",
}
SUFFIX = {"private", "pvt", "p", "limited", "ltd", "llp", "company", "co", "inc", "opc", "corporation", "corp"}
_SUFFIX_RX = r"(?:[\s.,()&]{0,3}(?:private|pvt|p|limited|ltd|l\.?l\.?p|company|co|inc|opc|corporation|corp)\b\.?\)?)"
_SUFFIXES = re.compile(_SUFFIX_RX + "*", re.I)
_W = r"(?<![A-Za-z0-9])"
_E = r"(?![A-Za-z0-9])"
_NEXT = r"(?<![a-z]{3}\.)[ \t]+"  # not over the end of a sentence
_NAME = r"[A-Z][A-Za-z.'’]*(?:" + _NEXT + r"(?!(?:and|AND|of|OF|The|THE)\b)[A-Z][A-Za-z.'’]*){0,4}"
_POST = (r"(?:Joint |Deputy |Assistant |Additional |Principal |Chief )*(?:Superintendent|Commissioner|Income[- ]Tax Officer|Assessing Officer|State Tax Officer"
         r"|Commercial Tax Officer|Registrar of Companies|Inspector|Proper Officer|Director)")
_STATES = (r"(?:Karnataka|Kerala|Tamil Nadu|Telangana|Andhra Pradesh|Maharashtra|Goa|Gujarat|Rajasthan|Delhi|Haryana|Punjab|Uttar Pradesh|Uttarakhand|Bihar"
           r"|Jharkhand|West Bengal|Odisha|Assam|Madhya Pradesh|Chhattisgarh|Himachal Pradesh|Bengaluru|Bangalore|Mysuru|Mysore|Mangaluru|Hubballi|Chennai"
           r"|Coimbatore|Hyderabad|Secunderabad|Mumbai|Pune|Thane|Nagpur|Kochi|Cochin|Kolkata|Ahmedabad|Surat|Jaipur|Lucknow|Noida|Gurugram|Gurgaon|Chandigarh|Indore|Bhopal)")

# (kind, pattern). Where the pattern has a group, only that group is hidden.
SHAPES: list[tuple[str, re.Pattern]] = [(k, re.compile(p, f)) for k, p, f in (
    ("EMAIL", r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", 0),
    ("GSTIN", _W + r"\d{2}[A-Z]{5}\d{4}[A-Z][0-9A-Z]{3}" + _E, re.I),
    ("CIN", _W + r"[LU]\d{5}[A-Z]{2}\d{4}[A-Z]{3}\d{6}" + _E, re.I),
    ("CIN", r"\bLLP(?:IN| Identification (?:No|Number))\b\.?[\s:.-]*([A-Z]{3}-?\d{4})" + _E, re.I),
    ("PAN", _W + r"[A-Z]{5}\d{4}[A-Z]" + _E, re.I),
    ("TAN", _W + r"[A-Z]{4}\d{5}[A-Z]" + _E, re.I),
    ("NOTICE-NO", _W + r"(?:ITBA|CPC)/[A-Za-z0-9/()\-]{6,}", 0),
    ("NOTICE-NO", _W + r"(?:ZD|ZA)\d{12,13}[0-9A-Z]?" + _E, 0),
    ("NOTICE-NO", _W + r"20\d{6}[0-9A-Z]{4,8}[0-9A-Z]{6,10}" + _E, 0),
    ("BANK", r"\b(?:a/c|account|acct)\b\.?[ \t]*(?:no|number|num)?\b\.?[ \t]*[:\-–.]*[ \t]*([\dXx*]{6,20})" + _E, re.I),
    ("NOTICE-NO", r"\b(?:DIN|Document Identification Number|(?<!/)(?:Notice|Letter|Order|Reference|Ref|File|F|C|SCN|Case|Document)\.?[ \t]*(?:No|Number|ID)\b)[ \t./]*[:\-–.]*[ \t]*((?=[^\s,;]*\d)[A-Za-z0-9][^\s,;]{4,})", re.I),
    ("BANK", _W + r"[A-Z]{4}0[A-Z0-9]{6}" + _E, 0),
    ("AADHAAR", r"(?<![\d.,-])[2-9]\d{3}[ -]\d{4}[ -]\d{4}(?![\d,.-]\d)", 0),
    ("AADHAAR", r"\bAadhaa?r\b[^\d\n]{0,20}([\dXx*]{4}[ -]?[\dXx*]{4}[ -]?\d{4})", re.I),
    ("PHONE", r"(?<![\w.,/-])(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?![\w,/-]|\.\d)", 0),
    ("PHONE", r"\b(?:phone|tel|telephone|mobile|mob|fax|contact)\b\.?[ \t]*(?:no|number)?\b\.?[ \t]*[:\-–.]*[ \t]*(\+?\d[\d \-/()]{6,16}\d)", re.I),
    ("ADDRESS", r"\b(?:Registered Office|Principal Place of Business|Address)\b[ \t]*[:\-–][ \t]*([^\n|]{6,200}?)(?=\s{3,}|\n|\||$)", re.I),
    ("ADDRESS", _STATES + r"[ \t]*[-–,]?[ \t]*([1-9]\d{2}[ ]?\d{3})(?![\d,.])", re.I),
    ("ADDRESS", r"\bPIN(?:[ -]?code)?\b[ \t]*[:\-–.]*[ \t]*([1-9]\d{2} ?\d{3})(?!\d)", re.I),
    ("PARTY", r"\bM/s\.?[ \t]*([A-Z0-9][A-Za-z0-9&.'’-]*(?:" + _NEXT + r"(?:&|and|of|[A-Z0-9(][A-Za-z0-9&.'’()-]*)){0,6})", 0),
    ("PARTY", r"\b(?:Legal Name|Trade Name|Name of (?:the )?(?:assessee|taxpayer|tax payer|supplier|vendor|company|dealer|firm|noticee|business|entity|deductee|party)|Supplier|Vendor|Customer)\b[ \t]*(?:\([^)\n]*\))?[ \t]*[:\-–][ \t]*([^\n|]{3,120}?)(?=\s{3,}|\n|\||$)", re.I),
    ("PARTY", _W + r"((?:[A-Z][A-Za-z0-9&.'’-]*[ \t]+){1,5}(?:(?:Private|Pvt\.?|PRIVATE|PVT\.?|\(P\))[ \t]+)?(?:Limited|Ltd|LIMITED|LTD|LLP))" + _E, 0),
    ("PERSON", r"\b(?:Shri|Smt|Sri|Mr|Mrs|Ms|Dr|Kum|Thiru|SHRI|SMT|SRI|MR|MRS|MS)\b\.?[ \t]*(" + _NAME + ")", 0),
    ("PERSON", r"\b(?:[SDW]/[oO]|C/[oO]|Son of|Daughter of|Wife of)\b\.?[ \t:]*(" + _NAME + ")", 0),
    ("PERSON", r"\b(?:(?i:digitally signed by|signed by|name of (?:the )?(?:officer|director|partner|proprietor|authori[sz]ed signatory|signatory|person)|director name|officer name|contact person))[ \t]*[:\-–]?[ \t]*(" + _NAME + ")", 0),
    ("PERSON", r"(?m)^[ \t]*\(?(" + _NAME + r")\)?[ \t]*,?\s*\n[ \t]*\(?" + _POST, 0),
    ("REF", r"(?<![\w.,-])AA\d{12,13}[A-Z0-9]?(?!\w)", 0),
    ("REF", r"(?<![\w.,-])\d{11,20}(?![\w,-]|\.\d)", 0),
)]
# Words the name patterns would take although they name nobody.
NOBODY = {"the", "sir", "madam", "sirs", "limited", "private limited", "company", "companies", "supplier", "nil", "na", "not applicable", "assessee", "taxpayer", "the company",
          "director", "partner", "proprietor", "above", "yourself", "yes", "no", "as above", "to", "from", "date", "place", "signature", "yours faithfully", "superintendent"}


@dataclass
class Known:
    """What the app has on record. Each entry is hidden wherever it is found."""

    client: list[str] = field(default_factory=list)  # the names the client goes by; the first is put back
    people: list[str] = field(default_factory=list)
    parties: list[str] = field(default_factory=list)
    addresses: list[str] = field(default_factory=list)
    ids: list[tuple[str, str]] = field(default_factory=list)  # (kind, value)


def norm(v: str) -> str:
    return re.sub(r"[^a-z0-9]", "", v.casefold())


def key_of(kind: str, v: str) -> str:
    """Two spellings of one detail have one key."""
    if kind in ("CLIENT", "PARTY"):
        words = re.findall(r"[a-z0-9]+", v.casefold())
        while len(words) > 1 and words[-1] in SUFFIX:
            words.pop()
        return "".join(words)
    if kind == "PHONE":
        return re.sub(r"\D", "", v)[-10:]
    return norm(v)


def _name_rx(name: str, company: bool) -> re.Pattern | None:
    """The name with any spacing and punctuation, and for a company with or without "Private Limited"."""
    words = re.findall(r"[A-Za-z0-9]+", name)
    core = list(words)
    while company and len(core) > 1 and core[-1].lower() in SUFFIX:
        core.pop()
    if len("".join(core)) < 4:
        core, company = words, False
    if len("".join(core)) < 3:
        return None
    return re.compile(_W + r"[\W_]{0,3}".join(map(re.escape, core)) + (_SUFFIX_RX + "*" if company else "") + _E, re.I)


_ALIKE = {c: f"[{g}]" for g in ("O0Q", "I1L", "S5", "B8", "Z2", "G6") for c in g}


def _id_rx(v: str) -> re.Pattern | None:
    """A number we know, also where a scan has mixed up look-alikes such as O and 0 or put in a space."""
    chars = re.sub(r"[^A-Za-z0-9]", "", v).upper()
    if len(chars) < 5:
        return None
    if chars.isdigit():
        return re.compile(r"(?<!\d)" + r"[ \-/]?".join(chars) + r"(?!\d)")
    return re.compile(_W + r"[ \-/().]{0,2}".join(_ALIKE.get(c, re.escape(c)) for c in chars) + _E, re.I)


def _plain_rx(v: str) -> re.Pattern:
    words = v.split()
    return re.compile((_W if v[:1].isalnum() else "") + r"\s+".join(map(re.escape, words)) + (_E if v[-1:].isalnum() else ""), re.I)


def _address_rxs(v: str) -> list[re.Pattern]:
    """The whole address, and each part of it that is telling on its own."""
    parts = [p.strip() for p in re.split(r"[,\n;]+", v) if p.strip()]
    out = []
    words = re.findall(r"[A-Za-z0-9]+", v)
    if len(words) > 2:
        out.append(re.compile(_W + r"[\W_]{0,4}".join(map(re.escape, words)) + _E, re.I))
    for p in parts:
        ws = re.findall(r"[A-Za-z0-9]+", p)
        if len("".join(ws)) >= 6 and not re.fullmatch(_STATES + r"(?:[\s-]+\d{3} ?\d{3})?|India", p, re.I):
            out.append(re.compile(_W + r"[\W_]{0,3}".join(map(re.escape, ws)) + _E, re.I))
    return out


class Names:
    """Names and numbers already met, looked up word by word, since a sheet can name thousands."""

    def __init__(self):
        self._by: dict[str, list[tuple[tuple[str, ...], str, str | None]]] = {}
        self._sorted = True

    def add(self, kind: str, name: str, value: str | None) -> None:
        words = [w.lower() for w in re.findall(r"[A-Za-z0-9]+", name)]
        while kind == "PARTY" and len(words) > 1 and words[-1] in SUFFIX:
            words.pop()
        if len("".join(words)) > 3:
            self._by.setdefault(words[0], []).append((tuple(words), kind, value))
            self._sorted = False

    def find(self, t: str):
        if not self._sorted:
            for v in self._by.values():
                v.sort(key=lambda x: -len(x[0]))
            self._sorted = True
        words = [(m.start(), m.end(), m.group().lower()) for m in re.finditer(r"[A-Za-z0-9]+", t)] if self._by else []
        i = 0
        while i < len(words):
            for want, kind, value in self._by.get(words[i][2], ()):
                n = len(want)
                if i + n <= len(words) and all(words[i + j][2] == want[j] and words[i + j][0] - words[i + j - 1][1] <= 3 for j in range(1, n)):
                    b = words[i + n - 1][1]
                    if kind == "PARTY":
                        b = _SUFFIXES.match(t, b).end()
                    yield words[i][0], b, kind, value
                    i += n - 1
                    break
            i += 1


class Masker:
    def __init__(self, known: Known, codes: dict | None = None, hide: list[str] = (), show: list[str] = ()):
        self.codes: dict[str, dict] = {k: dict(v) for k, v in (codes or {}).items()}
        self.used: dict[str, int] = {}
        self._by_key = {(c["kind"], key_of(c["kind"], c["value"])): code for code, c in self.codes.items()}
        self._show = {norm(x) for x in show}
        self._client = [n for n in known.client if n.strip()]
        self._client_keys = {key_of("CLIENT", n) for n in self._client}
        self._address = {}
        rules: list[tuple[str, re.Pattern | None, str | None]] = [("PRIVATE", _plain_rx(h.strip()), h.strip()) for h in sorted(hide, key=len, reverse=True) if h.strip()]
        rules += [("CLIENT", _name_rx(n, True), self._client[0]) for n in sorted(self._client, key=len, reverse=True)]
        rules += [(k, _id_rx(v), v) for k, v in known.ids if v]
        for a in known.addresses:
            rules += [("ADDRESS", rx, " ".join(a.split())) for rx in _address_rxs(a)]
        rules += [("PERSON", _name_rx(n, False), n) for n in sorted(known.people, key=len, reverse=True)]
        self._names = Names()
        for p in known.parties:
            self._names.add("PARTY", p, None)
        # What was found once, such as a name after "Shri", is hidden everywhere from then on.
        for c in self.codes.values():
            k, v = c["kind"], c["value"]
            if k == "ADDRESS":
                rules += [(k, rx, v) for rx in _address_rxs(v)]
            elif k not in ("PRIVATE", "CLIENT"):
                self._names.add(k, v, v)
        self._rules = [(k, rx, v) for k, rx, v in rules if rx]
    def _code(self, kind: str, value: str) -> str:
        if kind == "PARTY" and key_of("PARTY", value) in self._client_keys:
            kind, value = "CLIENT", self._client[0]
        k = (kind, key_of(kind, value))
        if k not in self._by_key:
            n = sum(c["kind"] == kind for c in self.codes.values()) + 1
            code = "[CLIENT]" if kind == "CLIENT" and "[CLIENT]" not in self.codes else f"[{kind}-{n}]"
            self.codes[code] = {"kind": kind, "value": " ".join(value.split())}
            self._by_key[k] = code
        return self._by_key[k]

    def text(self, t: str) -> str:
        """The text with codes in place of private details. Earlier rules win where two overlap."""
        spans: list[tuple[int, int, str, str]] = []
        taken = bytearray(len(t))

        def take(a: int, b: int, kind: str, value: str) -> None:
            if b > a and not any(taken[a:b]) and norm(t[a:b]) not in self._show and norm(value) not in self._show:
                spans.append((a, b, kind, value))
                taken[a:b] = b"\x01" * (b - a)

        for kind, rx, value in self._rules:
            for m in rx.finditer(t):
                take(m.start(), m.end(), kind, value or m.group())
        for a, b, kind, value in self._names.find(t):
            take(a, b, kind, value or t[a:b])
        for kind, rx in SHAPES:
            for m in rx.finditer(t):
                g = 1 if rx.groups else 0
                a, b = m.span(g)
                raw = t[a:b]
                v = raw.strip(" \t.,;:-–'\"")
                a += raw.find(v) if v else 0
                if not v or v.casefold().strip(". ") in NOBODY or (kind in ("PERSON", "PARTY") and len(norm(v)) < 3):
                    continue
                if kind == "ADDRESS" and any(taken[a:a + len(v)]):  # part of it is known and hidden already: the rest goes with that
                    whole = next((x[3] for x in spans if x[2] == "ADDRESS" and x[0] < a + len(v) and x[1] > a), v)
                    for x in re.finditer(r"\x00+", "".join("\x01" if taken[i] or t[i] in " ,.-\t" else "\x00" for i in range(a, a + len(v)))):
                        take(a + x.start(), a + x.end(), "ADDRESS", whole)
                    continue
                cut = next((i for i in range(a, a + len(v)) if taken[i]), None)
                if cut is not None and kind in ("PERSON", "PARTY"):  # it ran on into something hidden already
                    v = t[a:cut].rstrip(" \t.,;:-–(")
                    if len(norm(v)) < 3 or v.casefold() in NOBODY:
                        continue
                take(a, a + len(v), kind, v)
        out, at = [], 0
        for a, b, kind, value in sorted(spans):
            code = self._code(kind, value)
            self.used[code] = self.used.get(code, 0) + 1
            out += [t[at:a], code]
            at = b
        out.append(t[at:])
        # the parts of one address, one after the other, are one code
        return re.sub(r"(\[ADDRESS-\d+\])(?:[\s,.;-]{1,4}\1)+", r"\1", "".join(out))


# ---- the way back ---------------------------------------------------------------------------------------------------
_CODE = re.compile(r"\\?\[\s*([A-Za-z]+(?:[\s_\-–‑]*[A-Za-z]+)*(?:[\s_\-–‑]*\d+)?)\s*\\?\]")
_OURS = {re.sub(r"\W", "", k) for k in KINDS}


def restore(text: str, codes: dict) -> tuple[str, set[str], list[str]]:
    """The text with the details back, the codes it had, and those it had that were never given."""
    by = {norm(c): c for c in codes}
    seen: set[str] = set()
    strange: list[str] = []

    def back(m: re.Match) -> str:
        k = norm(m.group(1))
        code = by.get(k)
        if code is None and k + "1" in by and k + "2" not in by:  # [GSTIN] where there is only one
            code = by[k + "1"]
        if code:
            seen.add(code)
            return codes[code]["value"]
        if re.sub(r"\d+$", "", k).upper() in _OURS:
            strange.append(m.group().replace("\\", ""))
        return m.group()

    return _CODE.sub(back, text), seen, list(dict.fromkeys(strange))
