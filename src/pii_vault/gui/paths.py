"""Default output paths for the desktop GUI, matching the command line."""

from __future__ import annotations

from pathlib import Path

SUPPORTED_SUFFIXES = {".txt", ".docx", ".pdf"}


def is_supported_document(path: str | Path) -> bool:
    return Path(path).suffix.lower() in SUPPORTED_SUFFIXES


def default_output_path(source: Path, permanent: bool = False) -> Path:
    tag = "masked" if permanent else "pseudonymised"
    return source.with_name(f"{source.stem}.{tag}{source.suffix}")


def default_map_path(source: Path) -> Path:
    return source.with_name(f"{source.stem}.pii-map.json")


def default_restore_path(source: Path) -> Path:
    stem = source.stem.replace(".pseudonymised", "").replace(".masked", "")
    return source.with_name(f"{stem}.restored{source.suffix}")
