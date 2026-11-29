"""Read the payment channel, the other party and the reference out of an Indian bank narration.

Banks write narrations differently, but they are built from the same parts:
channel (UPI / NEFT / RTGS / IMPS / ...), a name, a UPI ID or account, an IFSC,
and a reference number (UPI RRN, UTR). We split on the usual separators and
classify each part, so no bank-specific code is needed.

    UPI-RAMESH KUMAR-ramesh@okicici-ICIC0001234-412345678901-PAYMENT    (HDFC)
    UPI/412345678901/Payment/ramesh@okaxis/AXIS BANK                     (ICICI)
    TO TRANSFER-UPI/DR/412345678901/RAMESH K/HDFC/ramesh@ok/Pay--        (SBI)
    NEFT CR-HDFC0000123-ACME TRADING PVT LTD-HORIZON TECH-N123232323232
    BY TRANSFER-NEFT*HDFC0000001*N123456789*ACME PVT LTD*-
    IMPS-412345678901-RAMESH KUMAR-HDFC-xxxxx1234-PAYMENT
"""

from __future__ import annotations

import re
from dataclasses import dataclass

CHANNELS = [
    ("UPI", r"\bUPI\b"),
    ("NEFT", r"\bNEFT\b"),
    ("RTGS", r"\bRTGS\b"),
    ("IMPS", r"\bIMPS\b|\bMMT\b"),
    ("NACH", r"\bN?ACH\b|\bNACH\b|\bECS\b"),
    ("CARD", r"\bPOS\b|\bPCD\b|DEBIT CARD|\bVPS\b|\bECOM\b"),
    ("ATM", r"\bATW\b|\bATM\b|\bNWD\b|CASH WDL|CASH WITHDRAWAL"),
    ("CASH", r"CASH DEP|BY CASH|CASH DEPOSIT|\bCDM\b"),
    ("CHEQUE", r"\bCHQ\b|\bCHEQUE\b|\bCLG\b|\bCLEARING\b|\bINWARD\b|\bOUTWARD\b"),
    ("TAX", r"\bITNS\b|\bCBDT\b|\bGSTN\b|\bCPIN\b|\bTIN\s*NSDL\b|\bOLTAS\b|^GST/|\bCIN NO\b"),
    ("INTEREST", r"\bINT\.?\s*(PD|CR|CREDIT|PAID)\b|CREDIT INTEREST|\bSB INT|INTEREST (PAID|CREDIT)"),
    ("CHARGES", r"\bCHGS?\b|\bCHRGS?\b|\bCHARGES?\b|\bCOMMISSION\b|\bFEE\b|SMS ALERT"),
    ("TRANSFER", r"\bTRANSFER\b|\bTRF\b|\bFT\b|\bIFT\b|\bINB\b|\bNETBANKING\b|\bMOB\b"),
]
IFSC = re.compile(r"^[A-Z]{4}0[A-Z0-9]{6}$")
VPA = re.compile(r"^[\w.\-]{2,}@[A-Za-z]{2,}$")
UTR = re.compile(r"^([A-Z]{4}[RHN]\d{6,}|N\d{8,}|[A-Z]{4}\d{10,}|\d{9,}|[A-Z0-9]{16,22})$")
MASKED = re.compile(r"X{3,}|\*{3,}", re.I)  # masked account / IFSC / reference: HDFCHXXXXXXXX841, xxxx3692
NOISE = {
    "UPI", "NEFT", "RTGS", "IMPS", "MMT", "CR", "DR", "TO", "BY", "TRANSFER", "TRF", "PAYMENT", "PAY", "PAID", "SENT",
    "RECEIVED", "COLLECT", "P2A", "P2M", "P2P", "INB", "MOB", "NETBANKING", "IFT", "FT", "REF", "REFNO", "UTR", "RRN",
    "TXN", "NA", "NO", "INR", "TOWARDS", "FOR", "OTHERS", "OTHER", "TPT", "ACH", "NACH", "ECS", "TP", "CHQ", "DEP", "CLG",
    "DEPOSIT", "CHEQUE", "FROM", "PHONE", "MOBILE", "INWARD", "OUTWARD", "CLEARING", "NETBANK", "MUM", "BLR", "DEL",
    "BIL", "BILLPAY", "ONL", "UPIINTENT", "UPIOUT", "UPIIN", "YESB", "OK",
}
BANKS = re.compile(
    r"^(HDFC|ICICI|SBI|SBIN|AXIS|UTIB|KOTAK|KKBK|YES|YESB|PNB|PUNB|BOB|BARB|CANARA|CNRB|UNION|UBIN|IDFC|IDFB|INDUSIND|INDB|"
    r"FEDERAL|FDRL|PAYTM|PYTM|AIRTEL|AIRP|FINO|JIO|IDBI|IBKL|RBL|RATN|AU|AUBL|BANDHAN|BDBL|DBS|DBSS|CITI|CITIBANK|SCB|SCBL|HSBC|"
    r"HDFC BANK|ICICI BANK|AXIS BANK|KOTAK MAHINDRA BANK|STATE BANK OF INDIA|YES BANK|PAYTM PAYMENTS BANK|PUNJAB NATIONAL BANK)"
    r"( BANK| LTD| LIMITED)?$",
    re.I,
)


@dataclass
class Narration:
    channel: str | None
    party: str | None
    party_ref: str | None  # UPI ID, or the UTR / RRN
    utr: str | None = None


def read_narration(text: str | None) -> Narration:
    raw = (text or "").strip()
    up = raw.upper()
    channel = next((name for name, rx in CHANNELS if re.search(rx, up)), None)
    parts = [p.strip() for p in re.split(r"[-/*:|\\]+|\s{2,}", raw) if p and p.strip()]
    vpa = next((p for p in parts if VPA.match(p)), None)
    utr = None
    names: list[str] = []
    for p in parts:
        pu = p.upper().strip(" .,")
        if not pu or VPA.match(p) or IFSC.match(pu) or MASKED.search(pu) or BANKS.match(pu):
            continue
        if " " not in pu and (UTR.match(pu) or (len(pu) >= 10 and re.search(r"\d", pu) and re.search(r"[A-Z]", pu))) and any(ch.isdigit() for ch in pu):
            utr = utr or pu
            continue
        if re.fullmatch(r"[\d\s.,]+", pu):
            continue
        words = [w for w in re.split(r"\s+", pu) if w and w not in NOISE and not re.fullmatch(r"[\d.,]+", w)]
        if not words or not re.search(r"[A-Z]{3,}", " ".join(words)):
            continue
        if len(words) == 1 and re.fullmatch(r"[A-Z]{1,4}\d+[A-Z\d]*", words[0]):  # codes like N123ABC
            continue
        names.append(" ".join(words))
    party = None
    if channel in ("UPI", "NEFT", "RTGS", "IMPS", "NACH", "CARD", "CHEQUE", "TRANSFER", None):
        party = names[0] if names else None
        if party is None and vpa:
            party = vpa.split("@")[0]
    return Narration(channel=channel, party=_title(party), party_ref=vpa or utr, utr=utr)


def _title(s: str | None) -> str | None:
    if not s:
        return None
    s = re.sub(r"\s+", " ", s).strip(" .,")
    return s[:200] or None


def party_key(s: str | None) -> str:
    """Normalised party name for learning ("M/S ACME TRADING PVT LTD" -> "ACME TRADING")."""
    s = (s or "").upper()
    s = re.sub(r"\b(M/S|MS|MR|MRS|SHRI|SMT|SRI|DR)\b\.?", " ", s)
    s = re.sub(r"\b(PVT|PRIVATE|LTD|LIMITED|LLP|INDIA|CO|COMPANY|AND|THE|ENTERPRISES?|TRADERS?)\b\.?", " ", s)
    s = re.sub(r"[^A-Z0-9 ]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()
