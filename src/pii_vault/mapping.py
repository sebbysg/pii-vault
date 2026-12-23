"""Local mapping files that reverse pseudonymisation.

The mapping file contains original personal data. Keep it on this machine
and do not share it with the pseudonymised document.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


PLACEHOLDER_PREFIX = "[["
PLACEHOLDER_SUFFIX = "]]"


@dataclass
class MappingEntry:
    placeholder: str
    original: str
    type: str


@dataclass
class MappingFile:
    version: int = 1
    created: str = ""
    source_name: str = ""
    source_sha256: str = ""
    entries: list[MappingEntry] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "created": self.created,
            "source_name": self.source_name,
            "source_sha256": self.source_sha256,
            "warning": (
                "This file contains original personal data. "
                "Keep it local and do not share it with the pseudonymised document."
            ),
            "entries": [asdict(entry) for entry in self.entries],
        }

    def reverse_pairs(self) -> list[tuple[str, str]]:
        pairs = [(entry.placeholder, entry.original) for entry in self.entries]
        pairs.sort(key=lambda item: len(item[0]), reverse=True)
        return pairs

    def forward_pairs(self) -> list[tuple[str, str]]:
        pairs = [(entry.original, entry.placeholder) for entry in self.entries]
        pairs.sort(key=lambda item: len(item[0]), reverse=True)
        return pairs


def placeholder_for(pii_type: str, index: int) -> str:
    return f"{PLACEHOLDER_PREFIX}{pii_type}_{index}{PLACEHOLDER_SUFFIX}"


def build_mapping(
    accepted: Iterable[tuple[str, str]],
    *,
    source_name: str = "",
    source_sha256: str = "",
) -> MappingFile:
    """Build a consistent mapping from (type, original value) pairs."""
    mapping = MappingFile(
        created=datetime.now(timezone.utc).isoformat(),
        source_name=source_name,
        source_sha256=source_sha256,
    )
    seen: dict[tuple[str, str], str] = {}
    counters: dict[str, int] = {}
    for pii_type, original in accepted:
        key = (pii_type, original)
        if key in seen or not original:
            continue
        counters[pii_type] = counters.get(pii_type, 0) + 1
        placeholder = placeholder_for(pii_type, counters[pii_type])
        seen[key] = placeholder
        mapping.entries.append(
            MappingEntry(placeholder=placeholder, original=original, type=pii_type)
        )
    return mapping


def save_mapping(mapping: MappingFile, path: str | Path) -> Path:
    target = Path(path)
    target.write_text(json.dumps(mapping.to_dict(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return target


def load_mapping(path: str | Path) -> MappingFile:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    entries = [
        MappingEntry(
            placeholder=item["placeholder"],
            original=item["original"],
            type=item.get("type", "CUSTOM"),
        )
        for item in data.get("entries", [])
    ]
    return MappingFile(
        version=int(data.get("version", 1)),
        created=data.get("created", ""),
        source_name=data.get("source_name", ""),
        source_sha256=data.get("source_sha256", ""),
        entries=entries,
    )


def apply_pairs(text: str, pairs: Iterable[tuple[str, str]]) -> str:
    if not text:
        return text
    result = text
    for original, replacement in pairs:
        if original:
            result = result.replace(original, replacement)
    return result
