"""Encryption for secrets kept in the database (Zoho client secret and tokens)."""

import base64
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings


def _key(raw: str | None = None) -> bytes:
    """`raw` is another key than this server's: scripts/rekey_secrets.py reads with the old one."""
    s = get_settings()
    raw = raw or s.encryption_key or ("derived:" + s.jwt_secret)
    return hashlib.sha256(raw.encode()).digest()


def _fernet(raw: str | None = None) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(_key(raw)))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise ValueError("Stored secret can't be read: the encryption key changed. Connect again.") from e


_GCM = b"MAG1"  # files: AES-256-GCM, a third smaller than Fernet. Older files are Fernet and still read.


def encrypt_bytes(data: bytes) -> bytes:
    nonce = os.urandom(12)
    return _GCM + nonce + AESGCM(_key()).encrypt(nonce, data, None)


def decrypt_bytes(data: bytes, raw: str | None = None) -> bytes:
    try:
        if data.startswith(_GCM):
            return AESGCM(_key(raw)).decrypt(data[4:16], data[16:], None)
        return _fernet(raw).decrypt(data)
    except (InvalidToken, InvalidTag) as e:
        raise ValueError("This file can't be read: the server's encryption key changed.") from e
