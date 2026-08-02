"""Per-group BYOK Gemini key storage (encrypted via core.crypto)."""
import logging
from datetime import datetime

from . import crypto


def set_key(group_id: int, plaintext: str, set_by: int) -> bool:
    enc = crypto.encrypt(plaintext)
    if enc is None:
        return False  # no KEY_ENCRYPTION_SECRET configured
    from ..db.session import SessionLocal
    from ..db.models import GroupConfig
    with SessionLocal() as db:
        row = db.get(GroupConfig, group_id)
        if row:
            row.gemini_key_encrypted = enc
            row.key_set_by = set_by
            row.key_set_at = datetime.utcnow()
        else:
            db.add(GroupConfig(chat_id=group_id, gemini_key_encrypted=enc,
                               key_set_by=set_by, key_set_at=datetime.utcnow()))
        db.commit()
    return True


def get_key(group_id):
    if group_id is None:
        return None
    from ..db.session import SessionLocal
    from ..db.models import GroupConfig
    try:
        with SessionLocal() as db:
            row = db.get(GroupConfig, group_id)
        return crypto.decrypt(row.gemini_key_encrypted) if row and row.gemini_key_encrypted else None
    except Exception as e:
        logging.error(f"get_key failed: {e}")
        return None


def has_key(group_id) -> bool:
    return get_key(group_id) is not None


def delete_key(group_id) -> bool:
    """Remove a group's stored key (admin panel). Returns True if a key was cleared,
    False if the group had none. The GroupConfig row is kept (cheap, preserves
    key_set_by/at history); only the ciphertext is nulled."""
    if group_id is None:
        return False
    from ..db.session import SessionLocal
    from ..db.models import GroupConfig
    with SessionLocal() as db:
        row = db.get(GroupConfig, group_id)
        if not row or not row.gemini_key_encrypted:
            return False
        row.gemini_key_encrypted = None
        row.key_set_by = None
        row.key_set_at = None
        db.commit()
    return True


def masked(group_id) -> str | None:
    """A safe-to-display fingerprint of the stored key (last 4 chars), or None when
    there is no key. Never returns the full secret."""
    plain = get_key(group_id)
    if not plain:
        return None
    tail = plain[-4:] if len(plain) >= 4 else plain
    return "••••" + tail


def list_configs() -> list[dict]:
    """Every group that has (or ever had) a key row, newest key first, for the admin
    panel. Each entry: chat_id, has_key, key_set_by, key_set_at."""
    from ..db.session import SessionLocal
    from ..db.models import GroupConfig
    with SessionLocal() as db:
        rows = db.query(GroupConfig).all()
        return [
            {"chat_id": r.chat_id, "has_key": bool(r.gemini_key_encrypted),
             "key_set_by": r.key_set_by, "key_set_at": r.key_set_at}
            for r in rows
        ]
