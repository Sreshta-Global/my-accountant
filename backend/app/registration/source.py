"""Where a file of a registration is: kept here, or in the work tracker, which has the only copy of what was attached there.
Such a file is fetched each time it is opened or read, with the key the tracker gave for just that file, and never stored."""

from __future__ import annotations

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import decrypt
from app.models import Firm, RegFile, RegTrackerFile
from app.portal import files

WAIT = 20  # seconds


def data(db: Session, f: RegFile | RegTrackerFile) -> bytes:
    if isinstance(f, RegFile):
        if f.tracker_file_id is None:
            return files.load(f.storage_key)
        f = db.get(RegTrackerFile, f.tracker_file_id)
    return files.check(f.filename, _fetch((db.get(Firm, f.firm_id).tracker_url or "").rstrip("/"), f.tracker_id, decrypt(f.key)))[1]


def _fetch(base: str, tracker_id: int, key: str) -> bytes:
    if not base:
        raise HTTPException(409, "This file is in Work Tracker. A firm admin has to enter Work Tracker's address in Admin, Firm branding.")
    limit, got = get_settings().max_upload_mb * 1024 * 1024, bytearray()
    try:
        with httpx.stream("GET", f"{base}/my-accountant/files/{tracker_id}", headers={"X-File-Key": key}, timeout=WAIT, follow_redirects=False) as r:
            if r.status_code == 404:
                raise HTTPException(404, "This file is not in Work Tracker any more")
            if r.status_code != 200:
                raise HTTPException(502, "Work Tracker did not give this file. Please try again in a few minutes.")
            for part in r.iter_bytes():
                got += part
                if len(got) > limit:
                    raise HTTPException(413, "This file is too large")
    except httpx.HTTPError as e:
        raise HTTPException(502, "This file is in Work Tracker, which can't be reached just now. Please try again in a few minutes.") from e
    return bytes(got)
