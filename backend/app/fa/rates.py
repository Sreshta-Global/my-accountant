"""Depreciation rates and useful lives, each with the date from which it applies.

Book (Companies Act, Schedule II Part C): useful life in years and residual value per asset class; a firm may instead give
a rate. Income Tax (Appendix I of the Rules): a rate per block. Every row carries "from" (the first day of the year it
applies from), so a change in law or in estimate applies from that year only; the company's own rows are added to (and
win over) these defaults."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

D = Decimal
OLD = "1900-04-01"

# asset class (the fixed asset sub-schedules of app.fs.catalog) -> Schedule II useful life (years), residual value %
BOOK_DEFAULTS: list[dict] = [
    {"cls": "ppe_land", "from": OLD, "life": None, "residual": "0"},  # land is not depreciated
    {"cls": "ppe_building", "from": OLD, "life": "30", "residual": "5"},  # factory buildings; other RCC buildings are 60
    {"cls": "ppe_plant", "from": OLD, "life": "15", "residual": "5"},
    {"cls": "ppe_office", "from": OLD, "life": "5", "residual": "5"},
    {"cls": "ppe_computers", "from": OLD, "life": "3", "residual": "5"},  # end-user devices; servers and networks are 6
    {"cls": "ppe_furniture", "from": OLD, "life": "10", "residual": "5"},
    {"cls": "ppe_vehicles", "from": OLD, "life": "8", "residual": "5"},  # motor cars; motor cycles are 10
    {"cls": "ppe_gross", "from": OLD, "life": "15", "residual": "5"},
    {"cls": "int_software", "from": OLD, "life": "5", "residual": "0"},
    {"cls": "int_goodwill", "from": OLD, "life": "10", "residual": "0"},
    {"cls": "int_brands", "from": OLD, "life": "10", "residual": "0"},
    {"cls": "int_gross", "from": OLD, "life": "10", "residual": "0"},
]

IT_BLOCKS = {
    "building": "Buildings (non-residential)",
    "building_res": "Buildings (residential)",
    "furniture": "Furniture and fittings",
    "plant": "Plant and machinery (general)",
    "vehicles": "Motor cars and vehicles",
    "computers": "Computers including computer software",
    "intangibles": "Intangible assets (know-how, patents, copyrights, trademarks, licences)",
    "goodwill": "Goodwill",
    "none": "Not depreciable (land)",
}

# block -> rate %, from the year it applies. Computers were 60% up to FY 2016-17 and 40% from FY 2017-18 (AY 2018-19,
# when the highest rate was capped at 40%); goodwill is not depreciable from FY 2020-21 (AY 2021-22).
IT_DEFAULTS: list[dict] = [
    {"block": "building", "from": OLD, "rate": "10"},
    {"block": "building_res", "from": OLD, "rate": "5"},
    {"block": "furniture", "from": OLD, "rate": "10"},
    {"block": "plant", "from": OLD, "rate": "15"},
    {"block": "vehicles", "from": OLD, "rate": "15"},
    {"block": "computers", "from": OLD, "rate": "60"},
    {"block": "computers", "from": "2017-04-01", "rate": "40"},
    {"block": "intangibles", "from": OLD, "rate": "25"},
    {"block": "goodwill", "from": OLD, "rate": "25"},
    {"block": "goodwill", "from": "2020-04-01", "rate": "0"},
    {"block": "none", "from": OLD, "rate": "0"},
]

CLASS_BLOCK = {"ppe_land": "none", "ppe_building": "building", "ppe_plant": "plant", "ppe_office": "plant",
               "ppe_computers": "computers", "ppe_furniture": "furniture", "ppe_vehicles": "vehicles", "ppe_gross": "plant",
               "int_software": "computers", "int_goodwill": "goodwill", "int_brands": "intangibles", "int_gross": "intangibles"}

CLASS_LABELS = {"ppe_land": "Freehold land", "ppe_building": "Buildings", "ppe_plant": "Plant and equipment",
                "ppe_office": "Office equipment", "ppe_computers": "Computers", "ppe_furniture": "Furniture & fixtures",
                "ppe_vehicles": "Vehicles", "ppe_gross": "Other assets", "int_software": "Computer software",
                "int_goodwill": "Goodwill", "int_brands": "Brands / trademarks", "int_gross": "Other intangible assets"}
CLASSES = list(CLASS_LABELS)


def _dt(v) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


class Rates:
    """The defaults with the company's own rows on top; .book(cls, year_start) and .it(block, year_start) pick the row in
    force for a year (the latest "from" on or before it)."""

    def __init__(self, settings: dict | None = None):
        s = settings or {}
        self.book_rows = [dict(r, own=False) for r in BOOK_DEFAULTS] + [dict(r, own=True) for r in s.get("book_rates") or []]
        self.it_rows = [dict(r, own=False) for r in IT_DEFAULTS] + [dict(r, own=True) for r in s.get("it_rates") or []]

    @staticmethod
    def _pick(rows, key, value, on: date):
        best = None
        for r in rows:
            if r[key] != value or _dt(r["from"]) > on:
                continue
            # the latest date wins; on the same date the company's own row wins over the default
            if best is None or (_dt(r["from"]), r["own"]) > (_dt(best["from"]), best["own"]):
                best = r
        return best

    def book(self, cls: str, on: date) -> dict:
        r = self._pick(self.book_rows, "cls", cls, on) or self._pick(self.book_rows, "cls", "ppe_gross", on)
        return {"life": D(str(r["life"])) if r.get("life") not in (None, "") else None,
                "residual": D(str(r.get("residual") or 0)),
                "rate": D(str(r["rate"])) if r.get("rate") not in (None, "") else None, "from": r["from"]}

    def it(self, block: str, on: date) -> Decimal:
        r = self._pick(self.it_rows, "block", block, on)
        return D(str(r["rate"])) if r else D(0)

    def table(self) -> dict:
        return {"book": sorted(self.book_rows, key=lambda r: (CLASSES.index(r["cls"]) if r["cls"] in CLASSES else 99, r["from"])),
                "it": sorted(self.it_rows, key=lambda r: (list(IT_BLOCKS).index(r["block"]) if r["block"] in IT_BLOCKS else 99, r["from"]))}
