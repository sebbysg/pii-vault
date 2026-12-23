"""Passphrase protection for local mapping and review files.

Uses AES-256-GCM and scrypt from the cryptography package.
The passphrase is never written to disk.
"""

from __future__ import annotations

import base64
import json
import os
from typing import Any

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

ENVELOPE_TYPE = "pii-vault-encrypted"
SCRYPT_N = 2**14
SCRYPT_R = 8
SCRYPT_P = 1
KEY_LEN = 32
SALT_LEN = 16
NONCE_LEN = 12


class PassphraseError(ValueError):
    """Raised when a passphrase is missing, empty, or wrong."""


def require_passphrase(passphrase: str | None) -> str:
    if passphrase is None or not str(passphrase).strip():
        raise PassphraseError("A passphrase is required.")
    return str(passphrase)


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _unb64(value: str) -> bytes:
    return base64.b64decode(value.encode("ascii"))


def _derive_key(passphrase: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    kdf = Scrypt(salt=salt, length=KEY_LEN, n=n, r=r, p=p)
    return kdf.derive(passphrase.encode("utf-8"))


def encrypt_payload(payload: dict[str, Any], passphrase: str) -> dict[str, Any]:
    secret = require_passphrase(passphrase)
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(secret, salt, SCRYPT_N, SCRYPT_R, SCRYPT_P)
    plaintext = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, ENVELOPE_TYPE.encode("ascii"))
    return {
        "type": ENVELOPE_TYPE,
        "version": 2,
        "kdf": "scrypt",
        "n": SCRYPT_N,
        "r": SCRYPT_R,
        "p": SCRYPT_P,
        "cipher": "AES-256-GCM",
        "salt": _b64(salt),
        "nonce": _b64(nonce),
        "ciphertext": _b64(ciphertext),
        "warning": (
            "This file is encrypted. It still belongs on this machine only. "
            "The passphrase is not stored here."
        ),
    }


def is_encrypted_payload(data: dict[str, Any]) -> bool:
    return data.get("type") == ENVELOPE_TYPE and "ciphertext" in data


def decrypt_payload(data: dict[str, Any], passphrase: str | None) -> dict[str, Any]:
    secret = require_passphrase(passphrase)
    try:
        salt = _unb64(data["salt"])
        nonce = _unb64(data["nonce"])
        ciphertext = _unb64(data["ciphertext"])
        n = int(data.get("n", SCRYPT_N))
        r = int(data.get("r", SCRYPT_R))
        p = int(data.get("p", SCRYPT_P))
        key = _derive_key(secret, salt, n, r, p)
        plaintext = AESGCM(key).decrypt(nonce, ciphertext, ENVELOPE_TYPE.encode("ascii"))
    except (InvalidTag, KeyError, ValueError, TypeError) as exc:
        raise PassphraseError("Wrong passphrase or damaged encrypted file.") from exc
    loaded = json.loads(plaintext.decode("utf-8"))
    if not isinstance(loaded, dict):
        raise PassphraseError("Wrong passphrase or damaged encrypted file.")
    return loaded
