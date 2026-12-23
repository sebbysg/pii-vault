"""Handle embedded files that can leak original personal data."""

from __future__ import annotations

import tempfile
from pathlib import Path

PROCESSABLE_SUFFIXES = {".txt", ".docx", ".pdf"}


def suffix_of_name(name: str) -> str:
    return Path(name).suffix.lower()


def can_process_attachment(name: str) -> bool:
    return suffix_of_name(name) in PROCESSABLE_SUFFIXES


def transform_attachment_bytes(name: str, data: bytes, pairs: list[tuple[str, str]]) -> bytes:
    suffix = suffix_of_name(name)
    if suffix not in PROCESSABLE_SUFFIXES:
        raise ValueError(f"Attachment {name} cannot be processed safely.")
    with tempfile.TemporaryDirectory(prefix="pii-vault-attach-") as folder:
        source = Path(folder) / Path(name).name
        destination = Path(folder) / f"out{suffix}"
        source.write_bytes(data)
        from pii_vault.documents.base import write_document

        write_document(source, destination, pairs)
        return destination.read_bytes()


def scan_attachment_bytes(name: str, data: bytes) -> tuple[list[str], list[str]]:
    """Return (text chunks, warnings) for a processable attachment."""
    suffix = suffix_of_name(name)
    if suffix not in PROCESSABLE_SUFFIXES:
        return [], [f"Embedded file {name} cannot be scanned safely."]
    with tempfile.TemporaryDirectory(prefix="pii-vault-attach-") as folder:
        source = Path(folder) / Path(name).name
        source.write_bytes(data)
        from pii_vault.documents.base import load_document

        bundle = load_document(source)
        texts = [chunk.text for chunk in bundle.chunks if chunk.text]
        return texts, list(bundle.warnings)
