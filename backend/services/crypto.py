"""Fernet-based at-rest encryption for sensitive fields (access_token, PIN).

Encryption key is derived from APP_SECRET env var; if absent, generated and
written to /app/backend/.fernet (gitignored).
"""
from __future__ import annotations
import os
import base64
from pathlib import Path
from cryptography.fernet import Fernet, InvalidToken
import hashlib

KEY_FILE = Path(__file__).parent.parent / ".fernet"


def _derive_key() -> bytes:
    secret = os.environ.get("APP_SECRET")
    if secret:
        digest = hashlib.sha256(secret.encode()).digest()
        return base64.urlsafe_b64encode(digest)
    # use file-based persistent key
    if KEY_FILE.exists():
        return KEY_FILE.read_bytes().strip()
    new_key = Fernet.generate_key()
    KEY_FILE.write_bytes(new_key)
    try:
        os.chmod(KEY_FILE, 0o600)
    except Exception:
        pass
    return new_key


_FERNET = Fernet(_derive_key())
_PREFIX = "fer:v1:"


def encrypt(plaintext: str) -> str:
    if not plaintext:
        return ""
    if plaintext.startswith(_PREFIX):
        return plaintext  # already encrypted
    token = _FERNET.encrypt(plaintext.encode())
    return _PREFIX + token.decode()


def decrypt(value: str) -> str:
    if not value:
        return ""
    if not value.startswith(_PREFIX):
        return value  # legacy plaintext
    raw = value[len(_PREFIX):].encode()
    try:
        return _FERNET.decrypt(raw).decode()
    except InvalidToken:
        return ""
