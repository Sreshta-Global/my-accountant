"""What a firm starts with, once. All of it is the firm's to change afterwards."""

import re

INCORPORATION = {
    "name": "Private Limited Company Incorporation",
    "options": [
        {"key": "basic", "name": "Basic", "about": "The company is formed."},
        {"key": "standard", "name": "Standard", "about": "Formed, and its first legal steps done.", "best": True},
        {"key": "premium", "name": "Premium", "about": "Formed, and looked after until its first annual filing."},
    ],
    "groups": [],
    "extras": [{"key": "director", "name": "Additional director", "help": "DIN and DSC coordination, for each", "many": True}],
    "note": "If you choose Basic, the law still asks your company for a first board meeting and auditor within 30 days, share certificates within 2 months, and INC-20A within 180 days.",
    "excludes": "Government fees, stamp duty, DSC token cost, statutory audit and income tax return.",
    "docs": [
        {"name": "PAN card of each director", "groups": ["a"]},
        {"name": "Aadhaar of each director", "groups": ["a"]},
        {"name": "Photo of each director", "help": "Recent colour photo, full face", "groups": ["a"]},
        {"name": "Bank statement of each director", "help": "Not older than two months", "groups": ["a"]},
        {"name": "Two names for the company, in order of choice", "groups": ["a"]},
        {"name": "Proof of the registered office address", "help": "Latest electricity bill, with the rent agreement or the owner's consent", "groups": ["a"]},
    ],
    "gives": ["Certificate of incorporation", "PAN card of the company", "PAN of the business / proprietor", "PAN of the entity", "PAN of the establishment",
              "Constitution document (partnership deed / COI / LLP agreement)", "Certificate of incorporation / partnership deed", "Constitution document"],
}
_ALL, _FROM_STANDARD, _PREMIUM = ["basic", "standard", "premium"], ["standard", "premium"], ["premium"]
_GROUPS = [
    ("a", "Company Incorporation", _ALL, [{"key": "main", "title": "Company Incorporation", "days": 15, "company": True}],
     ["Preliminary consultation", "Company name availability check", "Name reservation", "DIN for two directors, where required", "DSC coordination for two directors", "Drafting of MOA",
      "Drafting of AOA", "Incorporation documentation", "SPICe+ Part A and Part B", "AGILE-PRO-S filing", "Certificate of Incorporation", "Company PAN and TAN"]),
    ("b", "Bank Account Opening", _FROM_STANDARD, [{"key": "main", "title": "Bank account opening", "days": 15, "waits": "a.main"}],
     ["Bank account opening assistance", "Preparation of bank KYC documents", "Board resolution for bank account"]),
    ("c", "Initial Post-Incorporation Compliance", _FROM_STANDARD,
     [{"key": "board", "title": "First board meeting and first auditor", "days": 30, "waits": "a.main"},
      {"key": "shares", "title": "Share allotment, share certificates and registers", "days": 60, "waits": "a.main"},
      {"key": "inc20a", "title": "INC-20A, commencement of business", "days": 180, "waits": "a.main"}],
     ["First Board Meeting", "First auditor appointment documentation", "Share certificate preparation|shares", "Share allotment documentation|shares", "Maintenance of statutory registers|shares",
      "INC-20A – Commencement of Business|inc20a", "Initial MCA compliance calendar"]),
    ("d", "First-Year Annual MCA Compliance", _PREMIUM,
     [{"key": "annual", "title": "First annual MCA filing", "waits": "a.main", "due": "agm", "days": 365}, {"key": "dpt3", "title": "DPT-3, if applicable", "waits": "a.main", "due": "june30", "days": 365}],
     ["Board meeting compliance documentation", "AGM documentation", "Directors’ Report", "AOC-4 filing", "MGT-7 / MGT-7A filing, as applicable", "DIR-3 KYC for two directors",
      "DPT-3 filing, if applicable|dpt3", "Annual MCA compliance monitoring"]),
]
for _k, _name, _on, _tasks, _lines in _GROUPS:
    INCORPORATION["groups"].append({"key": _k, "name": _name, "tasks": _tasks, "lines": [
        {"key": f"{_k}{_i}", "name": _x.partition("|")[0], "on": _on, "task": _x.partition("|")[2] or _tasks[0]["key"]} for _i, _x in enumerate(_lines, 1)]})

PACKAGES = [INCORPORATION]

_BOOKS = [
    {"name": "Accounts payable", "often": "Daily", "lines": ["Accounting of bills from vendors", "Accounting of other expenses", "Petty cash expenses", "Preparing and uploading payment sheets to the bank",
                                                             "Accounting of payment entries", "Reconciliation of vendor accounts", "Form 16A to vendors"]},
    {"name": "Accounts receivable", "often": "Daily", "lines": ["Raising invoices to customers", "Recording receipts", "Outstanding summary", "TDS deducted by customers matched with 26AS", "Reconciliation of customer ledgers"]},
    {"name": "General ledger", "often": "Periodical", "lines": ["Fixed asset register", "Accounting of non-cash transactions", "Prescribed reports"]},
]
# The first text for one of the tracker's services, by its name. The documents come from the tracker's own checklist where it has one.
_SERVICES = [
    (r"gst.*registration", {"scope": [{"name": "Registration", "often": "Once", "lines": ["Checking the documents and preparing the letters", "Filing the application and replying to the officer", "GST certificate"]}],
                            "gives": ["GST certificate", "GSTIN (if applicable)"]}),
    (r"incorporation", {"scope": [{"name": "Incorporation", "often": "Once", "lines": ["Name approval", "Preparing and filing the incorporation forms", "Certificate of incorporation, PAN and TAN of the company"]}],
                        "docs": INCORPORATION["docs"], "gives": INCORPORATION["gives"]}),
    (r"book.?keeping|accounting", {"scope": _BOOKS, "fee": {"kind": "turnover"}, "docs": [{"name": "Bank statements and purchase bills", "help": "Every month", "when": "start"}]}),
    (r"payroll", {"scope": [{"name": "Payroll", "often": "Monthly", "lines": ["Salary structure and offer letters", "Monthly payroll and payslips", "Payroll entries in the books", "TDS, PF, ESI and PT: calculation and returns",
                                                                              "Form 16 to employees"]}],
                  "fee": {"kind": "employees", "slabs": [{"to": 10}, {"to": 50}, {"to": 100}, {"to": 500}, {}]}, "docs": [{"name": "Employee details and salary structure", "when": "start"}]}),
    (r"mca|aoc-?4|mgt-?7|roc", {"scope": [{"name": "MCA compliances", "often": "Yearly", "lines": ["Filing of AOC-4 and MGT-7", "Four board resolutions", "Directors’ report and AGM resolutions"]}], "fee": {"kind": "year"}}),
]
_FEE = {"monthly": "month", "quarterly": "quarter", "half_yearly": "year", "annual": "year"}


def service(name: str, kind: str, frequency: str | None, docs: list[str]) -> dict:
    out = next((dict(x) for p, x in _SERVICES if re.search(p, name, re.I)), {})
    if docs:
        out["docs"] = [{"name": x} for x in docs]
    if kind == "recurring" and "fee" not in out:
        out["fee"] = {"kind": _FEE.get(frequency or "", "month")}
    if kind == "registration":
        out.setdefault("scope", [{"name": "Registration", "often": "Once", "lines": ["Checking the documents", "Filing the application and replying to the officer", "Registration certificate"]}])
    out.setdefault("scope", [{"name": name[:200], "often": "Once" if kind != "recurring" else {"monthly": "Monthly", "quarterly": "Quarterly", "half_yearly": "Half-yearly", "annual": "Yearly"}.get(frequency or "", ""), "lines": []}])
    return out


TERMS = ["GST is extra on the above fees.", "Any service outside the scope is charged separately.", "Government fees are paid by the client, at actuals."]

SRESHTA = {
    "intro": "Running through our organization is a strong sense of obligation to serve the diverse stakeholders who count on us to deliver quality, integrity, and excellence in everything we do. "
             "At Sreshta Global, we believe professional services are not just about compliance, but about creating value, trust, and sustainable growth for our clients.\n\n"
             "We work on the philosophy of “Partner in Growth.” We don’t just provide services: we believe our active involvement is essential for a company’s growth and long-term success. "
             "By combining technical expertise with a client-focused approach, we ensure that every engagement goes beyond meeting regulatory requirements to truly supporting business transformation.",
    "about": "At Sreshta Global, we provide a comprehensive range of financial, tax, and business advisory services designed to help organizations stay compliant, reduce risks, and focus on growth. "
             "We act as a one-stop solution for businesses, combining compliance excellence, litigation strength, and strategic advisory to deliver value-driven results.",
    "offers": ["Book-keeping and Payroll", "CFO Services and FP&A", "Direct and Indirect Tax", "Business Set-up"],
    "website": "www.sreshtaglobal.com",
}


def entities(slug: str, name: str, sister: str | None) -> list[dict]:
    """The firm, and its sister firm where it has one."""
    if slug == "sreshta":
        return [{"name": "Sreshta Business Finance Advisory LLP", "prefix": "SBFA", "details": {**SRESHTA, "terms": TERMS, "logo": "sreshta"}},
                {"name": "M S H & Associates", "prefix": "MSH", "details": {"terms": TERMS, "logo": "msh"}}]
    return [{"name": n, "prefix": re.sub(r"[^A-Z]", "", "".join(w[0] for w in n.upper().split() if w[0].isalpha()))[:6] or "P", "details": {"terms": TERMS}} for n in (name, sister) if n]
