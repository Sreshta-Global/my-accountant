"""What a reply relies on: sections, rules, notifications, circulars and judgments. An AI can invent these, so a person
opens each one and ticks it before the reply is approved."""

from __future__ import annotations

import re

_ACT = r"(?:[ \t]*,?[ \t]*(?:of|under)?[ \t]*(?:the[ \t]+)?((?:(?:CGST|SGST|KGST|IGST|UTGST|GST|Income[- ][Tt]ax|IT|I\.T\.|Companies|LLP|Limited Liability Partnership|Customs|Finance|Central Goods and Services Tax|Integrated Goods and Services Tax|Karnataka Goods and Services Tax)\b(?:[ \t]*\([^)]{2,30}\))?)[ \t]*(?:Act|Rules)(?:,?[ \t]*\d{4})?))?"
_NO = r"\d{1,3}[A-Z]{0,3}(?:[ \t]?\([0-9A-Za-z]{1,5}\))*"
SECTION = re.compile(r"\b(section|sections|sec\.|u/s\.?|rule|rules)[ \t]*(" + _NO + r")((?:[ \t]*(?:,|and|&|or|/|read with(?: section| rule)?|r/w(?: section| rule)?)[ \t]*" + _NO + r"(?![\d/,-]|\.\d))*)" + _ACT, re.I)
NOTE = re.compile(r"\b(Notification|Circular|Instruction)[ \t]*(?:No\.?|number)?[ \t]*:?[ \t]*(\d[\w/().\-]*(?:[ \t]*[-–][ \t]*(?:Central Tax|Integrated Tax|Union Territory Tax|CT|IT)\b(?:[ \t]*\(Rate\))?)?)", re.I)
_PARTY = r"[A-Z][\w.&'’()/-]*(?:(?<!\)\.)(?<![a-z]{4}\.)(?:(?<=PVT\.)|(?<![A-Z]{3}\.))[ \t]+(?:of|and|&|the|for|[A-Z(][\w.&'’()/-]*)){0,9}"
CASE = re.compile(r"(" + _PARTY + r")[ \t]+(?:vs\.?|v\.|versus|v/s\.?|Vs\.?|V\.)[ \t]+(" + _PARTY + r")")
_LEAD = re.compile(r"^(?:(?:In|The|Also|See|As|We|Further|Reliance|Case|Judgment|Decision|Hon'ble|High|Supreme|Court|of|the|in|matter|on|case|rely|M/s\.?)[ \t]+)+")


def _short(act: str) -> str:
    """The Act without its year, so that "CGST Act, 2017" and "CGST Act" are one."""
    return re.sub(r"\W+", " ", re.sub(r",?\s*\d{4}$", "", act)).strip().lower()


def find(text: str) -> list[dict]:
    """[{key, kind, label, texts}] in the order they come. texts: as written, to be marked on the page."""
    got: dict[str, dict] = {}

    def add(key: str, kind: str, label: str, shown: str) -> None:
        e = got.setdefault(key, {"key": key, "kind": kind, "label": label, "texts": []})
        if len(label) > len(e["label"]):
            e["label"] = label
        if shown not in e["texts"]:
            e["texts"].append(shown)

    found = []
    for m in SECTION.finditer(text):
        kind = "rule" if m.group(1).lower().startswith("rule") else "section"
        nos = [re.sub(r"\s", "", x) for x in [m.group(2), *re.findall(_NO, m.group(3) or "")]]
        found += [(kind, no, (m.group(4) or "").strip(), m.group().strip()) for no in nos]
    acts: dict[tuple, set] = {}
    for kind, no, act, _ in found:
        if act:
            acts.setdefault((kind, no.lower()), set()).add(_short(act))
    for kind, no, act, shown in found:
        known = acts.get((kind, no.lower()), set())
        a = _short(act) if act else next(iter(known)) if len(known) == 1 else ""
        add(f"{kind}:{no.lower()}:{a}", kind, f"{kind.capitalize()} {no}" + (f", {act}" if act else ""), shown)
    for m in NOTE.finditer(text):
        no = m.group(2).rstrip(".,;)-") if m.group(2).count("(") < m.group(2).count(")") else m.group(2).rstrip(".,;-")
        kind = m.group(1).capitalize()
        add(f"{kind.lower()}:{re.sub(r'[^0-9a-z]', '', no.lower())}", "notification", f"{kind} {no}", m.group().rstrip(".,;"))
    for m in CASE.finditer(text):
        a, b = _LEAD.sub("", m.group(1)).strip(" .,"), re.sub(r"\s*\($", "", m.group(2)).strip(" .,")
        if a and b:
            add("case:" + re.sub(r"[^a-z0-9]", "", (a + b).lower()), "judgment", f"{a} vs {b}", text[m.start() + m.group().find(a):m.end()].rstrip(" .,("))
    return list(got.values())


def named(text: str, cited: list[str]) -> list[dict]:
    """The reply's citations, with judgments the AI listed and the patterns above missed."""
    out = find(text)
    low = " ".join(text.split()).lower()
    have = " ".join(t.lower() for c in out for t in c["texts"])
    for line in cited:
        name = re.split(r"[(\[,;:]|\s[-–]\s", line)[0].strip()
        if len(name) > 12 and re.search(r"\b(?:in re|vs?\.?|versus)\b", name, re.I) and name.lower() in low and name.lower() not in have:
            out.append({"key": "case:" + re.sub(r"[^a-z0-9]", "", name.lower()), "kind": "judgment", "label": name, "texts": [name]})
    return out
