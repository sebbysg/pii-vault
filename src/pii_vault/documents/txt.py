from __future__ import annotations

from pathlib import Path

from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.matching import apply_pairs


def read_text_file(path: Path) -> str:
    raw = path.read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def load_txt(path: Path) -> DocumentBundle:
    text = read_text_file(path)
    return DocumentBundle(
        path=path,
        format="txt",
        chunks=[TextChunk(location="body", text=text)],
    )


def write_txt(source: Path, destination: Path, pairs: list[tuple[str, str]]) -> list[str]:
    text = apply_pairs(read_text_file(source), pairs)
    destination.write_text(text, encoding="utf-8")
    return []
