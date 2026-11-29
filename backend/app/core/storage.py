"""File storage. Local disk for development; swap for S3 (ap-south-1) in the cloud."""

import hashlib
import uuid
from pathlib import Path

from app.core.config import get_settings


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root

    def save(self, firm_id: int, filename: str, data: bytes) -> tuple[str, str]:
        suffix = Path(filename).suffix.lower()[:10]
        key = f"firm-{firm_id}/{uuid.uuid4().hex}{suffix}"
        p = self.root / key
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
        return key, hashlib.sha256(data).hexdigest()

    def path(self, key: str) -> Path:
        p = (self.root / key).resolve()
        if not str(p).startswith(str(self.root.resolve())):
            raise ValueError("bad storage key")
        return p


storage = LocalStorage(get_settings().storage_dir)


def scan_for_viruses(data: bytes) -> str:
    """Hook for ClamAV (clamd) in staging/production. Locally files are marked not_scanned."""
    return "not_scanned"
