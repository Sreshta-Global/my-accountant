"""The text of a notice or a working file, page by page: the PDF's own text where it has any, OCR where it is a scan."""

from __future__ import annotations

import csv
import io
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.bills import reader

MAX_PAGES = 60
MAX_ROWS = 3000  # of a sheet
MAX_TEXT = 400_000
# Columns of a working paper that hold somebody's name.
NAME_HEAD = re.compile(r"\b(name|supplier|vendor|customer|party|parties|deductee|payee|buyer|seller|director|partner|proprietor)\b", re.I)
NOT_NAME = re.compile(r"\b(gstin|pan|no|number|code|date|id|type|count|place|file|item|ledger|account|amount|value|tax|state)\b", re.I)


@dataclass
class Read:
    text: str = ""
    names: list[str] = field(default_factory=list)
    scanned: bool = False
    warning: str | None = None


def read(filename: str, data: bytes) -> Read:
    suffix = Path(filename).suffix.lower()
    if suffix == ".pdf":
        out = _pdf(data)
    elif suffix in (".xlsx", ".csv"):
        out = _sheet(data, suffix)
    elif suffix == ".txt":
        out = Read(data.decode("utf-8", errors="replace"))
    elif suffix in (".jpg", ".jpeg", ".png", ".docx"):
        with tempfile.NamedTemporaryFile(suffix=suffix) as f:
            f.write(data)
            f.flush()
            r = reader.read_file(Path(f.name))
        out = Read(r.text, scanned=r.method == "ocr", warning="; ".join(r.warnings) or None)
    else:
        return Read(warning=f"{suffix[1:].upper()} files can't be read here. Save it as PDF, Word (.docx) or Excel (.xlsx) and add it again.")
    out.text = out.text.replace("\x00", "").strip()
    if not out.text and not out.warning:
        out.warning = "No text was found in this file"
    if len(out.text) > MAX_TEXT:
        out.text = out.text[:MAX_TEXT]
        out.warning = "The file is very long. Only its first part was read."
    return out


def _pdf(data: bytes) -> Read:
    from pypdf import PdfReader

    try:
        pdf = PdfReader(io.BytesIO(data))
        if pdf.is_encrypted and not pdf.decrypt(""):
            return Read(warning="The PDF has a password. Save it without the password and add it again.")
        n = len(pdf.pages)
        pages = [_page_text(p) for p in pdf.pages[:MAX_PAGES]]
    except Exception as e:  # noqa: BLE001 - whatever is wrong with the file, the person is told
        return Read(warning=f"The PDF could not be opened ({type(e).__name__})")
    warnings = [f"Only the first {MAX_PAGES} of {n} pages were read"] if n > MAX_PAGES else []
    scans = [i for i, t in enumerate(pages) if sum(ch.isalnum() for ch in t) < reader.MIN_TEXT]
    done = False
    if scans and reader.tesseract_cmd():
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(data)
        for i in scans:
            try:
                got = reader.ocr_image(doc[i].render(scale=250 / 72).to_pil())
            except Exception:  # noqa: BLE001
                warnings.append(f"Page {i + 1} could not be read")
                continue
            if sum(ch.isalnum() for ch in got) > sum(ch.isalnum() for ch in pages[i]):
                pages[i], done = got, True
        doc.close()
    elif scans and len(scans) == len(pages):
        warnings.append("This is a scan, and reading scans is not set up on this server")
    text = "\n\n".join(t.strip() for t in pages if t.strip())
    return Read(text, scanned=done, warning="; ".join(warnings)[:300] or None)


def _page_text(page) -> str:
    try:
        t = page.extract_text(extraction_mode="layout") or ""
    except Exception:  # noqa: BLE001 - layout mode fails on some fonts
        t = page.extract_text() or ""
    return "\n".join(re.sub(r" {3,}", "   ", line).rstrip() for line in t.splitlines())


def _sheet(data: bytes, suffix: str) -> Read:
    try:
        if suffix == ".csv":
            sheets = [("", list(csv.reader(io.StringIO(data.decode("utf-8-sig", errors="replace")))))]
        else:
            from openpyxl import load_workbook

            wb = load_workbook(io.BytesIO(data), data_only=True)
            sheets = [(ws.title, [list(r) for r in ws.iter_rows(max_row=MAX_ROWS + 1, values_only=True)]) for ws in wb.worksheets if ws.sheet_state == "visible"]
    except Exception as e:  # noqa: BLE001
        return Read(warning=f"The sheet could not be opened ({type(e).__name__})")
    out, names, cut = [], {}, False
    for title, rows in sheets:
        cut = cut or len(rows) > MAX_ROWS
        cols: set[int] = set()
        lines = []
        for r in rows[:MAX_ROWS]:
            cells = [_cell(v) for v in r]
            filled = [c for c in cells if c]
            if not filled:
                continue
            heads = {i for i, c in enumerate(cells) if 0 < len(c) <= 40 and NAME_HEAD.search(c) and not NOT_NAME.search(c)}
            if heads and len(filled) > 1 and not any(re.search(r"\d", c) for c in (cells[i] for i in heads)):
                cols = heads
            else:
                for i in cols:
                    if i < len(cells) and len(re.sub(r"[^A-Za-z]", "", cells[i])) >= 3:
                        names[cells[i]] = None
            lines.append(" | ".join(cells).rstrip(" |"))
        if lines:
            out.append((f"Sheet: {title}\n" if title else "") + "\n".join(lines))
    return Read("\n\n".join(out), list(names)[:2000], warning=f"Only the first {MAX_ROWS} rows of a sheet were read" if cut else None)


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, float):
        return f"{v:.2f}".rstrip("0").rstrip(".")
    if hasattr(v, "strftime"):
        return v.strftime("%d-%m-%Y")
    return " ".join(str(v).split())
