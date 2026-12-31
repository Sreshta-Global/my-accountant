"""Files clients send and receive: which kinds are taken, and keeping them encrypted on disk."""

import hashlib
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import HTTPException, UploadFile
from fastapi.responses import Response

from app.core.config import get_settings
from app.core.crypto import decrypt_bytes, encrypt_bytes
from app.core.storage import storage

_ZIP, _OLE = b"PK\x03\x04", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
# No macro-enabled Office files, archives, scripts, web pages or programs.
KINDS = {
    ".pdf": lambda d: b"%PDF-" in d[:1024],
    ".png": lambda d: d.startswith(b"\x89PNG\r\n\x1a\n"),
    ".jpg": lambda d: d.startswith(b"\xff\xd8\xff"),
    ".jpeg": lambda d: d.startswith(b"\xff\xd8\xff"),
    ".heic": lambda d: d[4:8] == b"ftyp",
    ".xlsx": lambda d: d.startswith(_ZIP),
    ".docx": lambda d: d.startswith(_ZIP),
    ".xls": lambda d: d.startswith(_OLE),
    ".doc": lambda d: d.startswith(_OLE),
    ".csv": lambda d: b"\x00" not in d[:4096],
    ".txt": lambda d: b"\x00" not in d[:4096],
}


async def read(f: UploadFile) -> tuple[str, bytes]:
    return check(f.filename, await f.read(get_settings().max_upload_mb * 1024 * 1024 + 1))


def read_now(f: UploadFile) -> tuple[str, bytes]:
    """The same, for a route that isn't async."""
    return check(f.filename, f.file.read(get_settings().max_upload_mb * 1024 * 1024 + 1))


def check(filename: str | None, data: bytes) -> tuple[str, bytes]:
    """The file with a safe name, or why it can't be taken."""
    limit = get_settings().max_upload_mb
    name = re.sub(r"[\x00-\x1f\x7f]", "", Path((filename or "file").replace("\\", "/")).name)[-200:] or "file"
    if len(data) > limit * 1024 * 1024:
        raise HTTPException(413, f"{name} is larger than {limit} MB")
    kind = KINDS.get(Path(name).suffix.lower())
    if kind is None:
        raise HTTPException(400, f"{name}: send a PDF, photo (JPG, PNG, HEIC), Excel, Word, CSV or text file")
    if not data:
        raise HTTPException(400, f"{name} is empty")
    if not kind(data):
        raise HTTPException(400, f"{name} doesn't look like a {Path(name).suffix[1:].upper()} file. Open it, save it again and retry.")
    return name, data


def save(firm_id: int, name: str, data: bytes) -> dict:
    key, _ = storage.save(firm_id, name + ".enc", encrypt_bytes(data))
    return {"filename": name, "storage_key": key, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}


def load(storage_key: str) -> bytes:
    try:
        return decrypt_bytes(storage.path(storage_key).read_bytes())
    except FileNotFoundError as e:
        raise HTTPException(404, "This file is not on the server any more") from e
    except ValueError as e:
        raise HTTPException(500, str(e)) from e


def send(filename: str, storage_key: str) -> Response:
    """Always as a download, never opened inside the app's own address."""
    return give(filename, load(storage_key))


def give(filename: str, data: bytes) -> Response:
    return Response(data, media_type="application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}", "Cache-Control": "no-store"})


def remove(keys: list[str | None]) -> None:
    for k in filter(None, keys):
        try:
            storage.path(k).unlink(missing_ok=True)
        except (OSError, ValueError):
            pass
