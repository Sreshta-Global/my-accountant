"""Re-encrypt stored secrets (Zoho client secret and tokens) under this environment's key.

Use after restoring a database made on another machine, so its Zoho connections keep working:

    OLD_KEY='derived:<the old machine's MA_JWT_SECRET>' python scripts/rekey_secrets.py
    # or OLD_KEY='<the old machine's MA_ENCRYPTION_KEY>' if it had one set

The new key is this environment's MA_ENCRYPTION_KEY (or derived from MA_JWT_SECRET, as the app does).
Values that already open with the new key are left alone, so running it twice is harmless.
It also points a Zoho client's saved redirect address at this server when it still names localhost
(add the same address in the Zoho API console: <PUBLIC_URL>/api/zoho/callback).
"""

import base64
import hashlib
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.crypto import decrypt_bytes, encrypt_bytes

COLUMNS = {
    "zoho_apps": ["client_secret_enc"],
    "zoho_logins": ["refresh_token_enc", "access_token_enc"],
    "portal_users": ["totp_secret_enc", "totp_pending_enc"],
    "mailboxes": ["password_enc"],
    "wa_accounts": ["authkey_enc"],
}


def fernet(raw: str) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(raw.encode()).digest()))


def main() -> int:
    old_raw = os.environ.get("OLD_KEY")
    if not old_raw:
        print("Set OLD_KEY (see the top of this file).")
        return 2
    s = get_settings()
    old, new = fernet(old_raw), fernet(s.encryption_key or ("derived:" + s.jwt_secret))
    changed = kept = unreadable = 0
    engine = create_engine(s.database_admin_url)
    with engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.platform_admin', 'on', true)"))
        for table, cols in COLUMNS.items():
            for col in cols:
                rows = conn.execute(text(f"SELECT id, {col} FROM {table} WHERE {col} IS NOT NULL")).all()
                for rid, val in rows:
                    try:
                        new.decrypt(val.encode())
                        kept += 1
                        continue
                    except InvalidToken:
                        pass
                    try:
                        plain = old.decrypt(val.encode())
                    except InvalidToken:
                        unreadable += 1
                        print(f"{table}.{col} id {rid}: opens with neither key, left as is (connect again in the app)")
                        continue
                    conn.execute(text(f"UPDATE {table} SET {col} = :v WHERE id = :id"),
                                 {"v": new.encrypt(plain).decode(), "id": rid})
                    changed += 1
        # The firm's keys for data.gov.in and Verizol are inside the rules of the ROC module.
        for rid, data in conn.execute(text("SELECT id, data FROM roc_rules WHERE key IN ('data_gov', 'verizol')")).all():
            try:
                new.decrypt(data["key"].encode())
                kept += 1
            except InvalidToken:
                try:
                    plain = old.decrypt(data["key"].encode())
                except InvalidToken:
                    unreadable += 1
                    print(f"key for MCA data, id {rid}: opens with neither key, left as is (type it again in the app)")
                    continue
                conn.execute(text("UPDATE roc_rules SET data = CAST(:d AS json) WHERE id = :id"), {"d": json.dumps({**data, "key": new.encrypt(plain).decode()}), "id": rid})
                changed += 1
        # Client documents are kept encrypted on disk with the same key.
        for did, key in conn.execute(text("SELECT id, storage_key FROM portal_docs WHERE cleared_at IS NULL "
                                          "UNION ALL SELECT id, storage_key FROM inbound_files "
                                          "UNION ALL SELECT id, storage_key FROM client_task_files")).all():
            p = s.storage_dir / key
            try:
                blob = p.read_bytes()
            except FileNotFoundError:
                unreadable += 1
                print(f"client file id {did}: its file is missing")
                continue
            try:
                decrypt_bytes(blob)
                kept += 1
                continue
            except ValueError:
                pass
            try:
                plain = decrypt_bytes(blob, old_raw)
            except ValueError:
                unreadable += 1
                print(f"client file id {did}: opens with neither key, left as is")
                continue
            tmp = p.with_suffix(".rekey")
            tmp.write_bytes(encrypt_bytes(plain))
            tmp.replace(p)
            changed += 1
        redirect = s.public_api_url.rstrip("/") + "/api/zoho/callback"
        moved = conn.execute(text("UPDATE zoho_apps SET redirect_uri = :r WHERE redirect_uri LIKE '%localhost%' "
                                  "OR redirect_uri LIKE '%127.0.0.1%'"), {"r": redirect}).rowcount
        if moved:
            print(f"Zoho redirect address set to {redirect} ({moved}); add it in the Zoho API console too")
    print(f"re-encrypted {changed}, already on the new key {kept}, unreadable {unreadable}")
    return 1 if unreadable else 0


if __name__ == "__main__":
    sys.exit(main())
