"""Resolve a passphrase without writing it to disk or logs."""

from __future__ import annotations

import getpass
import os
import sys

from pii_vault.crypto import PassphraseError, require_passphrase

ENV_NAME = "PII_VAULT_PASSPHRASE"


def resolve_passphrase(
    *,
    required: bool,
    prompt: str = "Passphrase: ",
    confirm: bool = False,
) -> str | None:
    env_value = os.environ.get(ENV_NAME)
    if env_value:
        return require_passphrase(env_value) if required else env_value
    if sys.stdin.isatty():
        first = getpass.getpass(prompt)
        if confirm:
            second = getpass.getpass("Confirm passphrase: ")
            if first != second:
                raise PassphraseError("Passphrases do not match.")
        if required:
            return require_passphrase(first)
        return first or None
    if required:
        raise PassphraseError(
            "A passphrase is required. Enter it when prompted, or set PII_VAULT_PASSPHRASE for non-interactive use."
        )
    return None
