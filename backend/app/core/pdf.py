"""Pages of a PDF as pictures. pdfium may only be used by one thread at a time; two at once end the whole process."""

from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator
from pathlib import Path

_one = threading.Lock()


def count(data: bytes | Path) -> int:
    import pypdfium2 as pdfium

    with _one:
        doc = pdfium.PdfDocument(data)
        try:
            return len(doc)
        finally:
            doc.close()


def pictures(data: bytes | Path, dpi: int, pages: Iterable[int]) -> Iterator:
    """A picture of each page asked for, or None for one that can't be drawn. The lock is held only while drawing."""
    import pypdfium2 as pdfium

    for i in pages:
        with _one:
            doc = pdfium.PdfDocument(data)
            try:
                page = doc[i]
                shot = page.render(scale=dpi / 72)
                im = shot.to_pil().copy()
                shot.close()
                page.close()
            except Exception:  # noqa: BLE001
                im = None
            finally:
                doc.close()
        yield im
