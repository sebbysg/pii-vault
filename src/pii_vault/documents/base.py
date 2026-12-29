from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


SUPPORTED_SUFFIXES = {".txt", ".docx", ".pdf"}


@dataclass
class TextChunk:
    location: str
    text: str


@dataclass
class DocumentBundle:
    path: Path
    format: str
    chunks: list[TextChunk] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Content that cannot be read, so nobody can rule out personal data in it.
    unverified: list[str] = field(default_factory=list)

    def combined_text(self) -> str:
        return "\n".join(chunk.text for chunk in self.chunks if chunk.text)


def suffix_of(path: str | Path) -> str:
    return Path(path).suffix.lower()


def load_document(path: str | Path) -> DocumentBundle:
    target = Path(path)
    suffix = suffix_of(target)
    if suffix == ".txt":
        from pii_vault.documents.txt import load_txt

        return load_txt(target)
    if suffix == ".docx":
        from pii_vault.documents.docx_io import load_docx

        return load_docx(target)
    if suffix == ".pdf":
        from pii_vault.documents.pdf_io import load_pdf

        return load_pdf(target)
    raise ValueError(f"Unsupported file type: {suffix or '(none)'}. Use .txt, .docx, or .pdf.")


def write_document(
    source: str | Path,
    destination: str | Path,
    pairs: list[tuple[str, str]],
    removed_parts=None,
    restoring: bool = False,
    initials_pairs: list[tuple[str, str]] | None = None,
) -> list[str]:
    target = Path(source)
    suffix = suffix_of(target)
    if suffix == ".txt":
        from pii_vault.documents.txt import write_txt

        return write_txt(target, Path(destination), pairs)
    if suffix == ".docx":
        from pii_vault.documents.docx_io import write_docx

        return write_docx(
            target,
            Path(destination),
            pairs,
            removed_parts=removed_parts,
            restoring=restoring,
            initials_pairs=initials_pairs,
        )
    if suffix == ".pdf":
        from pii_vault.documents.pdf_io import write_pdf

        return write_pdf(
            target,
            Path(destination),
            pairs,
            removed_parts=removed_parts,
            restoring=restoring,
            initials_pairs=initials_pairs,
        )
    raise ValueError(f"Unsupported file type: {suffix or '(none)'}.")


def restore_document(
    source: str | Path,
    destination: str | Path,
    pairs: list[tuple[str, str]],
    removed_parts=None,
) -> list[str]:
    return write_document(source, destination, pairs, removed_parts=removed_parts, restoring=True)
