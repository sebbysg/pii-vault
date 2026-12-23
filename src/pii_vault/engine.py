"""Scan, review, export, and restore documents entirely on this machine."""

from __future__ import annotations

import hashlib
from pathlib import Path

from pii_vault.crypto import require_passphrase
from pii_vault.detect import detect, find_literal
from pii_vault.documents import load_document, restore_document, write_document
from pii_vault.mapping import MappingFile, apply_pairs, build_mapping, load_mapping, save_mapping
from pii_vault.review import Detection, ReviewSession, add_manual_detection


def sha256_file(path: str | Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


def _add_detection(
    grouped: dict[tuple[str, str], Detection],
    order: list[tuple[str, str]],
    *,
    pii_type: str,
    value: str,
    location: str,
    context: str,
) -> None:
    key = (pii_type, value)
    if key not in grouped:
        grouped[key] = Detection(
            id=f"d{len(order) + 1}",
            type=pii_type,
            value=value,
            count=0,
            locations=[],
            contexts=[],
            accepted=True,
            source="auto",
        )
        order.append(key)
    item = grouped[key]
    item.count += 1
    if location not in item.locations:
        item.locations.append(location)
    if context and context not in item.contexts and len(item.contexts) < 3:
        item.contexts.append(context)


def scan_file(path: str | Path) -> ReviewSession:
    bundle = load_document(path)
    grouped: dict[tuple[str, str], Detection] = {}
    order: list[tuple[str, str]] = []
    for chunk in bundle.chunks:
        spans = detect(chunk.text)
        for span in spans:
            _add_detection(
                grouped,
                order,
                pii_type=span.type,
                value=span.value,
                location=chunk.location,
                context=span.context,
            )
        if chunk.location == "identity" and chunk.text.strip():
            identity = chunk.text.strip()
            # Author attributes are identities even when the name detector misses them.
            _add_detection(
                grouped,
                order,
                pii_type="PERSON",
                value=identity,
                location=chunk.location,
                context=identity,
            )
    session = ReviewSession(
        source_name=Path(path).name,
        source_path=str(Path(path).resolve()),
        format=bundle.format,
        warnings=list(bundle.warnings),
        detections=[grouped[key] for key in order],
    )
    return session


def refresh_manual_counts(session: ReviewSession, path: str | Path) -> None:
    bundle = load_document(path)
    combined = bundle.combined_text()
    for item in session.detections:
        if item.source != "manual":
            continue
        matches = find_literal(combined, item.value, item.type)
        item.count = len(matches)
        if matches and "manual" in item.locations:
            item.locations = ["manual"]
        for chunk in bundle.chunks:
            if item.value in chunk.text and chunk.location not in item.locations:
                item.locations.append(chunk.location)


def export_file(
    source: str | Path,
    destination: str | Path,
    mapping_path: str | Path,
    session: ReviewSession,
    passphrase: str,
) -> MappingFile:
    secret = require_passphrase(passphrase)
    refresh_manual_counts(session, source)
    accepted = [(item.type, item.value) for item in session.accepted_items()]
    mapping = build_mapping(
        accepted,
        source_name=Path(source).name,
        source_sha256=sha256_file(source),
    )
    write_warnings = write_document(
        source,
        destination,
        mapping.forward_pairs(),
        removed_parts=mapping.removed_parts,
    )
    session.warnings.extend(warning for warning in write_warnings if warning not in session.warnings)
    save_mapping(mapping, mapping_path, secret)
    return mapping


def restore_file(
    source: str | Path,
    destination: str | Path,
    mapping_path: str | Path,
    passphrase: str | None = None,
) -> MappingFile:
    mapping = load_mapping(mapping_path, passphrase)
    restore_document(
        source,
        destination,
        mapping.reverse_pairs(),
        removed_parts=mapping.removed_parts,
    )
    return mapping


def preview_text(path: str | Path, pairs: list[tuple[str, str]] | None = None) -> str:
    bundle = load_document(path)
    text = bundle.combined_text()
    if pairs:
        return apply_pairs(text, pairs)
    return text


def add_missed_item(session: ReviewSession, value: str, pii_type: str = "CUSTOM") -> Detection:
    return add_manual_detection(session, value, pii_type)
