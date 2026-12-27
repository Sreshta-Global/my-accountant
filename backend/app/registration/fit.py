"""The files as the portal takes them: photos as JPG up to 100 KB, papers as one PDF up to 1 MB."""

from __future__ import annotations

import io
import re
from pathlib import Path

from fastapi import HTTPException

PHOTO_KB, PAPER_KB = 100, 1000  # a little under the portal's 1 MB


def picture(data: bytes, kb: int, longest: int = 1600) -> bytes:
    """A JPG no larger than kb, as sharp as that allows."""
    from PIL import Image, ImageOps

    with Image.open(io.BytesIO(data)) as im:
        im = ImageOps.exif_transpose(im)
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            page = Image.new("RGB", im.size, "white")
            page.paste(im, mask=im.getchannel("A"))
            im = page
        im = im.convert("RGB")
    im.thumbnail((longest, longest))
    while True:
        for q in (88, 78, 68, 58, 48):
            out = io.BytesIO()
            im.save(out, "JPEG", quality=q, optimize=True)
            if out.tell() <= kb * 1024:
                return out.getvalue()
        if max(im.size) < 250:
            return out.getvalue()
        im.thumbnail((int(im.width * 0.8), int(im.height * 0.8)))


def _as_pdf(name: str, data: bytes) -> bytes:
    if name.lower().endswith(".pdf"):
        return data
    from PIL import Image

    jpg = picture(data, 2000, 2400)
    out = io.BytesIO()
    with Image.open(io.BytesIO(jpg)) as im:
        im.save(out, "PDF", resolution=max(im.size) / 11.7)  # about A4
    return out.getvalue()


def paper(files: list[tuple[str, bytes]], kb: int = PAPER_KB) -> tuple[bytes, bool]:
    """All the files of one paper as one PDF, and whether it is within the limit. Pages become pictures only when it is too large."""
    from pypdf import PdfReader, PdfWriter

    w = PdfWriter()
    for name, data in files:
        try:
            r = PdfReader(io.BytesIO(_as_pdf(name, data)))
            if r.is_encrypted:
                r.decrypt("")
            for p in r.pages:
                w.add_page(p)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"{name} could not be opened. Save it again without a password and upload it once more.") from e
    out = io.BytesIO()
    w.write(out)
    whole = out.getvalue()
    if len(whole) <= kb * 1024:
        return whole, True
    small = _pictures(whole, kb)
    return (small, True) if len(small) <= kb * 1024 else (min(small, whole, key=len), False)


def _pictures(data: bytes, kb: int) -> bytes:
    import pypdfium2 as pdfium
    from PIL import Image

    doc = pdfium.PdfDocument(data)
    n = len(doc)
    room = max(18, (kb - 20) // n)
    pages = []
    for i in range(n):
        shot = io.BytesIO()
        doc[i].render(scale=150 / 72).to_pil().convert("RGB").save(shot, "JPEG", quality=90)
        pages.append(Image.open(io.BytesIO(picture(shot.getvalue(), room, 1754))))
    out = io.BytesIO()
    # already JPG inside; saved again at the same quality so that the size holds
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=max(pages[0].size) / 11.7, quality=60)
    return out.getvalue()


def safe(name: str) -> str:
    """The portal takes letters, numbers and a few signs in a file's name."""
    return re.sub(r"\s+", " ", re.sub(r"[^A-Za-z0-9 _-]+", " ", re.sub(r"['’]", "", name))).strip()[:80] or "File"


def ready(name: str, photo: bool, files: list[tuple[str, bytes]]) -> tuple[str, bytes, bool]:
    pictures = [(n, d) for n, d in files if Path(n).suffix.lower() in (".jpg", ".jpeg", ".png")]
    if photo and pictures:
        data = picture(pictures[-1][1], PHOTO_KB)
        return f"{safe(name)}.jpg", data, len(data) <= PHOTO_KB * 1024
    odd = [n for n, _ in files if Path(n).suffix.lower() not in (".pdf", ".jpg", ".jpeg", ".png")]
    if odd:
        raise HTTPException(400, f"{odd[0]}: the portal takes only PDF and JPG. Save it as PDF and upload it again.")
    data, fits = paper(files)
    return f"{safe(name)}.pdf", data, fits
