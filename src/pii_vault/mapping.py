"""Local mapping files that reverse pseudonymisation.

The mapping file contains original personal data. New files are encrypted
with a passphrase. Keep them on this machine and do not share them with
the pseudonymised document.
"""

from __future__ import annotations

import base64
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from pii_vault.crypto import (
    PassphraseError,
    decrypt_payload,
    encrypt_payload,
    is_encrypted_payload,
    require_passphrase,
)
from pii_vault.matching import canonical

PLACEHOLDER_PREFIX = "[["
PLACEHOLDER_SUFFIX = "]]"

# Reviewer initials are replaced only where Word stores them, never in the body,
# because initials such as "IT" or "SO" are also ordinary words.
INITIALS_TYPE = "INITIALS"


@dataclass
class MappingEntry:
    placeholder: str
    original: str
    type: str


@dataclass
class RemovedPart:
    kind: str
    name: str
    data_b64: str

    @classmethod
    def from_bytes(cls, kind: str, name: str, data: bytes) -> "RemovedPart":
        return cls(kind=kind, name=name, data_b64=base64.b64encode(data).decode("ascii"))

    def data(self) -> bytes:
        return base64.b64decode(self.data_b64.encode("ascii"))


@dataclass
class MappingFile:
    version: int = 2
    created: str = ""
    source_name: str = ""
    source_sha256: str = ""
    entries: list[MappingEntry] = field(default_factory=list)
    removed_parts: list[RemovedPart] = field(default_factory=list)
    plaintext_warning: str = ""
    restore_warnings: list[str] = field(default_factory=list)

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
            "removed_parts": [asdict(part) for part in self.removed_parts],
        }

    def reverse_pairs(self) -> list[tuple[str, str]]:
        pairs = [(entry.placeholder, entry.original) for entry in self.entries]
        pairs.sort(key=lambda item: len(item[0]), reverse=True)
        return pairs

    def forward_pairs(self) -> list[tuple[str, str]]:
        """Pairs for document text. Reviewer initials are kept separate."""
        pairs = [
            (entry.original, entry.placeholder)
            for entry in self.entries
            if entry.type != INITIALS_TYPE
        ]
        pairs.sort(key=lambda item: len(item[0]), reverse=True)
        return pairs

    def initials_pairs(self) -> list[tuple[str, str]]:
        return [
            (entry.original, entry.placeholder)
            for entry in self.entries
            if entry.type == INITIALS_TYPE
        ]


def placeholder_for(
    pii_type: str, index: int, *, form: int = 1, permanent: bool = False
) -> str:
    """Build a placeholder such as ``[[PERSON_1]]``.

    A second written form of the same value, such as capitals, becomes
    ``[[PERSON_1_2]]``: visibly the same person, and still exactly restorable.
    """
    if pii_type == INITIALS_TYPE:
        # Word keeps reviewer initials in a short field, so the marker is short too.
        return f"{PLACEHOLDER_PREFIX}{'MI' if permanent else 'I'}{index}{PLACEHOLDER_SUFFIX}"
    kind = f"MASK_{pii_type}" if permanent else pii_type
    suffix = f"_{form}" if form > 1 else ""
    return f"{PLACEHOLDER_PREFIX}{kind}_{index}{suffix}{PLACEHOLDER_SUFFIX}"


def build_mapping(
    accepted: Iterable[tuple[str, str]],
    *,
    source_name: str = "",
    source_sha256: str = "",
    permanent: bool = False,
) -> MappingFile:
    """Build a consistent mapping from (type, original value) pairs."""
    mapping = MappingFile(
        created=datetime.now(timezone.utc).isoformat(),
        source_name=source_name,
        source_sha256=source_sha256,
    )
    seen: set[tuple[bool, str]] = set()
    counters: dict[str, int] = {}
    forms: dict[tuple[str, str], tuple[int, int]] = {}
    for pii_type, original in accepted:
        seen_key = (pii_type == INITIALS_TYPE, original)
        if seen_key in seen or not original:
            continue
        seen.add(seen_key)
        key = (pii_type, original if pii_type == INITIALS_TYPE else canonical(original))
        if key in forms:
            index, form = forms[key][0], forms[key][1] + 1
        else:
            counters[pii_type] = counters.get(pii_type, 0) + 1
            index, form = counters[pii_type], 1
        forms[key] = (index, form)
        placeholder = placeholder_for(pii_type, index, form=form, permanent=permanent)
        mapping.entries.append(
            MappingEntry(placeholder=placeholder, original=original, type=pii_type)
        )
    return mapping


def save_mapping(mapping: MappingFile, path: str | Path, passphrase: str) -> Path:
    target = Path(path)
    envelope = encrypt_payload(mapping.to_dict(), require_passphrase(passphrase))
    target.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    return target


def _mapping_from_dict(data: dict) -> MappingFile:
    entries = [
        MappingEntry(
            placeholder=item["placeholder"],
            original=item["original"],
            type=item.get("type", "CUSTOM"),
        )
        for item in data.get("entries", [])
    ]
    removed = [
        RemovedPart(kind=item["kind"], name=item["name"], data_b64=item["data_b64"])
        for item in data.get("removed_parts", [])
    ]
    return MappingFile(
        version=int(data.get("version", 1)),
        created=data.get("created", ""),
        source_name=data.get("source_name", ""),
        source_sha256=data.get("source_sha256", ""),
        entries=entries,
        removed_parts=removed,
    )


def load_mapping(path: str | Path, passphrase: str | None = None) -> MappingFile:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if is_encrypted_payload(raw):
        mapping = _mapping_from_dict(decrypt_payload(raw, passphrase))
        return mapping
    mapping = _mapping_from_dict(raw)
    mapping.plaintext_warning = (
        "This mapping file is older plaintext JSON and is not passphrase-protected. "
        "Anyone who can read the file can recover the original values."
    )
    return mapping


def mapping_is_encrypted(path: str | Path) -> bool:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    return is_encrypted_payload(raw)
