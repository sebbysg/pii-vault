"""Review records the user can accept, reject, or extend before export."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

from pii_vault.crypto import (
    decrypt_payload,
    encrypt_payload,
    is_encrypted_payload,
    require_passphrase,
)


@dataclass
class Detection:
    id: str
    type: str
    value: str
    count: int
    locations: list[str] = field(default_factory=list)
    contexts: list[str] = field(default_factory=list)
    accepted: bool = True
    source: str = "auto"

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ReviewSession:
    source_name: str
    source_path: str
    format: str
    warnings: list[str] = field(default_factory=list)
    detections: list[Detection] = field(default_factory=list)
    plaintext_warning: str = ""
    # Reasons the last export had to be confirmed by a person.
    export_reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_name": self.source_name,
            "source_path": self.source_path,
            "format": self.format,
            "warnings": self.warnings,
            "detections": [item.to_dict() for item in self.detections],
        }

    def accepted_items(self) -> list[Detection]:
        return [item for item in self.detections if item.accepted and item.value]


def save_review(session: ReviewSession, path: str | Path, passphrase: str) -> Path:
    target = Path(path)
    envelope = encrypt_payload(session.to_dict(), require_passphrase(passphrase))
    target.write_text(json.dumps(envelope, indent=2) + "\n", encoding="utf-8")
    return target


def _session_from_dict(data: dict) -> ReviewSession:
    detections = [
        Detection(
            id=item["id"],
            type=item.get("type", "CUSTOM"),
            value=item["value"],
            count=int(item.get("count", 1)),
            locations=list(item.get("locations", [])),
            contexts=list(item.get("contexts", [])),
            accepted=bool(item.get("accepted", True)),
            source=item.get("source", "auto"),
        )
        for item in data.get("detections", [])
    ]
    return ReviewSession(
        source_name=data.get("source_name", ""),
        source_path=data.get("source_path", ""),
        format=data.get("format", ""),
        warnings=list(data.get("warnings", [])),
        detections=detections,
    )


def load_review(path: str | Path, passphrase: str | None = None) -> ReviewSession:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if is_encrypted_payload(raw):
        return _session_from_dict(decrypt_payload(raw, passphrase))
    session = _session_from_dict(raw)
    session.plaintext_warning = (
        "This review file is older plaintext JSON and is not passphrase-protected. "
        "It contains original personal data."
    )
    return session


def add_manual_detection(session: ReviewSession, value: str, pii_type: str = "CUSTOM") -> Detection:
    value = value.strip()
    if not value:
        raise ValueError("Missed item cannot be empty.")
    for existing in session.detections:
        if existing.value == value:
            existing.accepted = True
            existing.source = "manual"
            return existing
    detection = Detection(
        id=f"m{len(session.detections) + 1}",
        type=pii_type or "CUSTOM",
        value=value,
        count=0,
        locations=["manual"],
        contexts=["Added during review"],
        accepted=True,
        source="manual",
    )
    session.detections.append(detection)
    return detection
