"""Rescan an exported document for accepted original values."""

from __future__ import annotations

import zipfile
from pathlib import Path

from pii_vault.documents import load_document

RESIDUAL_WARNING = (
    "After export, {count} accepted value(s) are still present in the exported document. "
    "Check the file before sharing."
)


def _haystacks(path: Path) -> list[str]:
    texts: list[str] = []
    try:
        texts.append(load_document(path).combined_text())
    except Exception:
        pass
    raw = path.read_bytes()
    texts.append(raw.decode("utf-8", errors="ignore"))
    texts.append(raw.decode("latin-1", errors="ignore"))
    if path.suffix.lower() == ".docx":
        try:
            with zipfile.ZipFile(path) as archive:
                for name in archive.namelist():
                    payload = archive.read(name)
                    texts.append(payload.decode("utf-8", errors="ignore"))
                    texts.append(payload.decode("latin-1", errors="ignore"))
        except zipfile.BadZipFile:
            pass
    if path.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(str(path))
            if reader.attachments:
                for name in reader.attachments:
                    payload = reader.attachments[name]
                    if isinstance(payload, list):
                        payload = payload[0] if payload else b""
                    if isinstance(payload, str):
                        payload = payload.encode("utf-8", errors="ignore")
                    texts.append(bytes(payload).decode("utf-8", errors="ignore"))
                    texts.append(name)
        except Exception:
            pass
    return texts


def residual_accepted_count(path: str | Path, accepted_values: list[str]) -> int:
    target = Path(path)
    haystacks = _haystacks(target)
    count = 0
    seen: set[str] = set()
    for value in accepted_values:
        if not value or value in seen:
            continue
        seen.add(value)
        if any(value in hay for hay in haystacks):
            count += 1
    return count


def residual_warning(path: str | Path, accepted_values: list[str]) -> str:
    count = residual_accepted_count(path, accepted_values)
    if count:
        return RESIDUAL_WARNING.format(count=count)
    return ""
