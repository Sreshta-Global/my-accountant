"""Turn a bill file into text, on our own server.

  PDF with a text layer   -> its text (pypdf)
  scanned PDF             -> each page rendered (pdfium) and read by Tesseract OCR
  JPG / PNG / TIFF / WEBP -> Tesseract OCR (phone photos are turned upright first)
  XLSX / CSV              -> the cells, row by row
  DOCX (Word)             -> its paragraphs and table rows

Nothing leaves the server. When Tesseract is not installed, scans are marked
unread and the details are typed in beside the preview.
"""

from __future__ import annotations

import io
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

PDF = {".pdf"}
IMAGES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp"}
SHEETS = {".xlsx", ".xlsm", ".csv"}
WORD = {".docx"}
SUPPORTED = PDF | IMAGES | SHEETS
MAX_PAGES = 6
MIN_TEXT = 40  # fewer letters/digits than this on a PDF means it is a scan


@dataclass
class ReadResult:
    text: str
    method: str  # text | ocr | sheet | none
    pages: int = 1
    warnings: list[str] = field(default_factory=list)


def tesseract_cmd() -> str | None:
    from app.core.config import get_settings

    return get_settings().tesseract_cmd or shutil.which("tesseract")


def _meaningful(t: str) -> int:
    return sum(ch.isalnum() for ch in t)


def ocr_image(img) -> str:
    """img: a PIL image. Returns the text Tesseract reads, or raises RuntimeError."""
    cmd = tesseract_cmd()
    if not cmd:
        raise RuntimeError("OCR is not installed on this server")
    from app.core.config import get_settings

    img = img.convert("L")
    if img.width < 1600:  # small photos read better enlarged
        k = 1600 / img.width
        img = img.resize((int(img.width * k), int(img.height * k)))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    p = subprocess.run([cmd, "stdin", "stdout", "-l", get_settings().ocr_lang, "--psm", "6"], input=buf.getvalue(),
                       capture_output=True, timeout=120)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.decode(errors="replace")[-300:])
    return p.stdout.decode("utf-8", errors="replace")


def read_file(path: Path, filename: str | None = None, ocr: bool = False) -> ReadResult:
    """ocr=True reads a PDF's pages with OCR even when it has a text layer (scanner-made text is often poor)."""
    suffix = Path(filename or path.name).suffix.lower()
    if suffix in PDF:
        return _read_pdf(path, ocr)
    if suffix in IMAGES:
        return _read_image(path)
    if suffix in SHEETS:
        from app.ingest.parser import read_table

        rows = read_table(path)
        lines = ["  ".join(str(c).strip() for c in r if c not in (None, "")) for r in rows]
        return ReadResult("\n".join(l for l in lines if l), "sheet")
    if suffix in WORD:
        return _read_docx(path)
    if suffix == ".doc":
        return ReadResult("", "none", warnings=["Old Word (.doc) files can't be read; save it as .docx or PDF, or type the details in"])
    return ReadResult("", "none", warnings=[f"{suffix or 'This'} files can't be read; type the details in"])


def _read_docx(path: Path) -> ReadResult:
    """Paragraphs in order, and each table row as its cells side by side (two spaces apart, like a printed bill)."""
    import zipfile
    from xml.etree import ElementTree as ET

    w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

    def text_of(el) -> str:
        return "".join(t.text or "" if t.tag == w + "t" else "\t" if t.tag == w + "tab" else "" for t in el.iter() if t.tag in (w + "t", w + "tab"))

    try:
        with zipfile.ZipFile(path) as z:
            parts = ["word/document.xml"] + sorted(n for n in z.namelist() if n.startswith("word/header") and n.endswith(".xml"))
            out: list[str] = []
            for part in parts:
                if part not in z.namelist():
                    continue
                body = ET.fromstring(z.read(part))
                root = body.find(w + "body") if body.find(w + "body") is not None else body
                for el in root:
                    if el.tag == w + "p":
                        out.append(text_of(el))
                    elif el.tag == w + "tbl":
                        for tr in el.iter(w + "tr"):
                            cells = [" ".join(text_of(p) for p in tc.iter(w + "p")).strip() for tc in tr.findall(w + "tc")]
                            out.append("  ".join(c for c in cells if c))
    except (zipfile.BadZipFile, ET.ParseError, KeyError) as e:
        return ReadResult("", "none", warnings=[f"The Word file could not be opened ({type(e).__name__})"])
    return ReadResult("\n".join(l for l in out if l.strip()), "text")


def _read_pdf(path: Path, force_ocr: bool = False) -> ReadResult:
    from pypdf import PdfReader

    warnings: list[str] = []
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted:
            reader.decrypt("")
        pages = len(reader.pages)
        text = "\n".join((p.extract_text(extraction_mode="layout") or "") for p in reader.pages[:MAX_PAGES])
    except Exception as e:  # noqa: BLE001 - a broken PDF should not stop the batch
        return ReadResult("", "none", warnings=[f"The PDF could not be opened ({type(e).__name__})"])
    if pages > MAX_PAGES:
        warnings.append(f"Only the first {MAX_PAGES} of {pages} pages were read")
    if _meaningful(text) >= MIN_TEXT and not force_ocr:
        return ReadResult(text, "text", pages, warnings)
    # scanned PDF: render the pages and OCR them
    if not tesseract_cmd():
        return ReadResult(text, "none", pages, warnings + ["Scanned PDF, and OCR is not installed; type the details in"])
    try:
        import pypdfium2 as pdfium

        doc = pdfium.PdfDocument(str(path))
        out = [ocr_image(doc[i].render(scale=250 / 72).to_pil()) for i in range(min(len(doc), MAX_PAGES))]
        doc.close()
        return ReadResult("\n".join(out), "ocr", pages, warnings)
    except Exception as e:  # noqa: BLE001
        return ReadResult(text, "none", pages, warnings + [f"OCR failed: {e}"[:200]])


def _read_image(path: Path) -> ReadResult:
    from PIL import Image, ImageOps

    if not tesseract_cmd():
        return ReadResult("", "none", warnings=["Photo or scan, and OCR is not installed; type the details in"])
    try:
        with Image.open(path) as im:
            im = ImageOps.exif_transpose(im)
            return ReadResult(ocr_image(im), "ocr")
    except Exception as e:  # noqa: BLE001
        return ReadResult("", "none", warnings=[f"The image could not be read: {e}"[:200]])
