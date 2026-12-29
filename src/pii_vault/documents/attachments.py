"""Handle embedded files that can leak original personal data."""

from __future__ import annotations

import tempfile
from pathlib import Path

from pii_vault.documents.base import DocumentBundle, TextChunk

PROCESSABLE_SUFFIXES = {".txt", ".docx", ".pdf"}


def suffix_of_name(name: str) -> str:
    return Path(name).suffix.lower()


def can_process_attachment(name: str) -> bool:
    return suffix_of_name(name) in PROCESSABLE_SUFFIXES


def transform_attachment_bytes(
    name: str,
    data: bytes,
    pairs: list[tuple[str, str]],
    *,
    initials_pairs: list[tuple[str, str]] | None = None,
    restoring: bool = False,
) -> bytes:
    suffix = suffix_of_name(name)
    if suffix not in PROCESSABLE_SUFFIXES:
        raise ValueError(f"Attachment {name} cannot be processed safely.")
    with tempfile.TemporaryDirectory(prefix="pii-vault-attach-") as folder:
        source = Path(folder) / f"in{suffix}"
        destination = Path(folder) / f"out{suffix}"
        source.write_bytes(data)
        from pii_vault.documents.base import write_document

        write_document(source, destination, pairs, restoring=restoring, initials_pairs=initials_pairs)
        return destination.read_bytes()


def scan_attachment_bytes(name: str, data: bytes, label: str) -> DocumentBundle:
    """Scan a processable attachment. Identities keep their own location."""
    suffix = suffix_of_name(name)
    with tempfile.TemporaryDirectory(prefix="pii-vault-attach-") as folder:
        source = Path(folder) / f"in{suffix}"
        source.write_bytes(data)
        from pii_vault.documents.base import load_document

        bundle = load_document(source)
    bundle.chunks = [
        TextChunk(
            chunk.location if chunk.location in {"identity", "initials"} else f"{label}:{name}",
            chunk.text,
        )
        for chunk in bundle.chunks
        if chunk.text
    ]
    bundle.unverified = [f"{name}: {reason}" for reason in bundle.unverified]
    return bundle
