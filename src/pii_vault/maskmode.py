"""Permanent-mask markers that contain no original personal data."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

MASK_MODE = "permanent-mask"
TXT_MARKER = "[[PIIVAULT_PERMANENT_MASK]]"
MASK_MESSAGE = (
    "This document was permanently masked. The replacements cannot be undone, "
    "and PII Vault did not keep a mapping file that could restore the originals."
)


def marker_path_for(document: str | Path) -> Path:
    target = Path(document)
    return target.with_name(f"{target.stem}.masked.json")


def write_mask_marker(document: str | Path) -> Path:
    path = marker_path_for(document)
    payload = {
        "mode": MASK_MODE,
        "reversible": False,
        "warning": MASK_MESSAGE,
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    _embed_marker(Path(document))
    return path


def is_mask_marker_payload(data: object) -> bool:
    return isinstance(data, dict) and data.get("mode") == MASK_MODE and data.get("reversible") is False


def is_permanently_masked(document: str | Path, mapping_path: str | Path | None = None) -> bool:
    target = Path(document)
    marker = marker_path_for(target)
    if marker.is_file():
        try:
            if is_mask_marker_payload(json.loads(marker.read_text(encoding="utf-8"))):
                return True
        except json.JSONDecodeError:
            pass
    if mapping_path:
        mapping = Path(mapping_path)
        if mapping.is_file():
            try:
                if is_mask_marker_payload(json.loads(mapping.read_text(encoding="utf-8"))):
                    return True
            except (json.JSONDecodeError, UnicodeDecodeError):
                pass
    suffix = target.suffix.lower()
    if suffix == ".txt" and target.is_file():
        try:
            if TXT_MARKER in target.read_text(encoding="utf-8"):
                return True
        except UnicodeDecodeError:
            pass
    if suffix == ".pdf":
        try:
            from pypdf import PdfReader

            metadata = PdfReader(str(target)).metadata or {}
            if str(metadata.get("/PIIVaultMode") or "") == MASK_MODE:
                return True
        except Exception:
            return False
    if suffix == ".docx":
        try:
            with zipfile.ZipFile(target) as archive:
                if "pii-vault-mode.json" in archive.namelist():
                    payload = json.loads(archive.read("pii-vault-mode.json").decode("utf-8"))
                    return is_mask_marker_payload(payload)
        except Exception:
            return False
    return False


def _embed_marker(document: Path) -> None:
    suffix = document.suffix.lower()
    payload = json.dumps({"mode": MASK_MODE, "reversible": False}).encode("utf-8")
    if suffix == ".txt" and document.is_file():
        text = document.read_text(encoding="utf-8")
        if TXT_MARKER not in text:
            if text and not text.endswith("\n"):
                text += "\n"
            document.write_text(text + TXT_MARKER + "\n", encoding="utf-8")
    elif suffix == ".docx" and document.is_file():
        tmp = document.with_suffix(".masktmp.docx")
        with zipfile.ZipFile(document, "r") as reader, zipfile.ZipFile(tmp, "w") as writer:
            for info in reader.infolist():
                if info.filename == "pii-vault-mode.json":
                    continue
                writer.writestr(info, reader.read(info.filename))
            writer.writestr("pii-vault-mode.json", payload)
        tmp.replace(document)
    elif suffix == ".pdf" and document.is_file():
        try:
            from pypdf import PdfReader, PdfWriter

            reader = PdfReader(str(document))
            writer = PdfWriter()
            writer.append(reader)
            metadata = {key: value for key, value in (reader.metadata or {}).items()}
            metadata["/PIIVaultMode"] = MASK_MODE
            writer.add_metadata(metadata)
            if reader.attachments:
                for name in reader.attachments:
                    data = reader.attachments[name]
                    if isinstance(data, list):
                        data = data[0] if data else b""
                    writer.add_attachment(name, data)
            with document.open("wb") as handle:
                writer.write(handle)
        except Exception:
            pass
