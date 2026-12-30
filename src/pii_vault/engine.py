"""Scan, review, export, and restore documents entirely on this machine."""

from __future__ import annotations

import hashlib
import shutil
import tempfile
from pathlib import Path
from typing import Iterable

from pii_vault.crypto import require_passphrase
from pii_vault.detect import detect, find_value, surnames
from pii_vault.documents import load_document, restore_document, write_document
from pii_vault.documents.base import DocumentBundle
from pii_vault.leakcheck import check_export
from pii_vault.mapping import (
    INITIALS_TYPE,
    MappingEntry,
    MappingFile,
    build_mapping,
    load_mapping,
    save_mapping,
)
from pii_vault.maskmode import (
    MASK_MESSAGE,
    is_permanently_masked,
    marker_path_for,
    write_mask_marker,
)
from pii_vault.matching import apply_pairs, canonical, find_tokens
from pii_vault.names import short_forms
from pii_vault.review import Detection, ReviewSession, add_manual_detection

MODE_PSEUDONYMISE = "pseudonymise"
MODE_PERMANENT = "permanent-mask"


class ExportBlocked(ValueError):
    """Raised when a person must check the document before it is written."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__(
            "Export stopped. No file was written, because personal data may remain: "
            + " ".join(reasons)
        )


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
    return scan_bundle(load_document(path))


def scan_bundle(bundle: DocumentBundle) -> ReviewSession:
    grouped: dict[tuple[str, str], Detection] = {}
    order: list[tuple[str, str]] = []

    def add(pii_type: str, value: str, location: str, context: str) -> None:
        _add_detection(
            grouped, order, pii_type=pii_type, value=value, location=location, context=context
        )

    for chunk in bundle.chunks:
        if chunk.location == "initials":
            add(INITIALS_TYPE, chunk.text, "identity", chunk.text)
            continue
        for span in detect(chunk.text):
            add(span.type, span.value, chunk.location, span.context)
        if chunk.location == "identity" and chunk.text.strip():
            # Author attributes are identities even when the name detector misses them.
            add("PERSON", chunk.text.strip(), chunk.location, chunk.text.strip())
    _add_short_names(bundle, grouped, add)
    _add_other_forms(bundle, grouped, add)
    return ReviewSession(
        source_name=bundle.path.name,
        source_path=str(bundle.path.resolve()),
        format=bundle.format,
        warnings=bundle.warnings + bundle.unverified,
        detections=[grouped[key] for key in order],
    )


def _add_short_names(bundle: DocumentBundle, grouped: dict, add) -> None:
    """Find "Vikram" elsewhere once "Vikram Desai" is known."""
    values = [value for kind, value in grouped if kind != INITIALS_TYPE]
    names = [value for kind, value in grouped if kind == "PERSON"]
    forms = {form for name in names for form in short_forms(name, surnames())} - set(values)
    if not forms:
        return
    cover = [(value, "\n") for value in values]
    for chunk in bundle.chunks:
        if chunk.location == "initials":
            continue
        # Look only where no full name was found already.
        rest = apply_pairs(chunk.text, cover)
        for form in sorted(forms, key=len, reverse=True):
            spans = find_value(rest, form, "PERSON")
            for span in spans:
                add("PERSON", span.value, chunk.location, span.context)
            if spans:
                rest = apply_pairs(rest, [(span.value, "\n") for span in spans])


def link_names(values: list[tuple[str, str]]) -> dict[str, str]:
    """Say which full name each short one stands for.

    A short name that fits two people is left alone, because guessing would
    mix them up.
    """
    names = [value for kind, value in values if kind == "PERSON"]
    shorts = {name: {canonical(form) for form in short_forms(name, surnames())} for name in names}
    links: dict[str, str] = {}
    for name in names:
        key = canonical(name)
        full = {canonical(other): other for other in names if key in shorts[other]}
        longest = [
            other
            for other in full.values()
            if not any(canonical(other) in shorts[bigger] for bigger in full.values())
        ]
        if len(longest) == 1:
            links[name] = longest[0]
    return links


def preview_placeholders(
    session: ReviewSession,
    permanent: bool = False,
    known: Iterable[MappingEntry] = (),
    reserved: Iterable[str] = (),
) -> dict[tuple[str, str], str]:
    """The placeholder each accepted item will get, as far as the list shows."""
    accepted = [(item.type, item.value) for item in session.accepted_items()]
    known = list(known)
    links = link_names([(entry.type, entry.original) for entry in known] + accepted)
    mapping = build_mapping(
        accepted, permanent=permanent, same_as=links, known=known, reserved=reserved
    )
    return {(entry.type, entry.original): entry.placeholder for entry in mapping.entries}


def _add_other_forms(bundle: DocumentBundle, grouped: dict, add) -> None:
    """List every written form of each value, such as "TAN WEI MING"."""
    values = {value for _, value in grouped}
    for item in list(grouped.values()):
        if item.type == INITIALS_TYPE:
            continue
        for chunk in bundle.chunks:
            if chunk.location == "initials":
                continue
            for span in find_value(chunk.text, item.value, item.type):
                if span.value not in values:
                    add(span.type, span.value, chunk.location, span.context)


def refresh_manual_counts(session: ReviewSession, path: str | Path) -> None:
    count_manual_items(session, load_document(path))


def count_manual_items(session: ReviewSession, bundle: DocumentBundle) -> None:
    for item in session.detections:
        if item.source != "manual":
            continue
        item.count = 0
        found_in: list[str] = []
        for chunk in bundle.chunks:
            matches = find_value(chunk.text, item.value, item.type)
            item.count += len(matches)
            if matches and chunk.location not in found_in:
                found_in.append(chunk.location)
        item.locations = ["manual", *found_in]


def accepted_forms(session: ReviewSession, bundle: DocumentBundle) -> list[tuple[str, str]]:
    """Accepted values plus their other written forms, except rejected ones."""
    accepted = [(item.type, item.value) for item in session.accepted_items()]
    known = {value for _, value in accepted}
    rejected = {item.value for item in session.detections if not item.accepted} - known
    forms: list[tuple[str, str]] = []
    for pii_type, value in accepted:
        forms.append((pii_type, value))
        if pii_type == INITIALS_TYPE:
            continue
        for chunk in bundle.chunks:
            for span in find_value(chunk.text, value, pii_type):
                if span.value not in known and span.value not in rejected:
                    known.add(span.value)
                    forms.append((pii_type, span.value))
    return forms


def export_file(
    source: str | Path,
    destination: str | Path,
    mapping_path: str | Path | None,
    session: ReviewSession,
    passphrase: str | None = None,
    mode: str = MODE_PSEUDONYMISE,
    confirmed: bool = False,
) -> MappingFile | None:
    """Write the exported document, its mapping file, or its mask marker.

    Raises ExportBlocked, and writes nothing, when personal data may remain.
    Pass ``confirmed=True`` only after a person has read the reasons.
    """
    permanent = mode == MODE_PERMANENT
    secret = None if permanent else require_passphrase(passphrase)
    if not permanent and mapping_path is None:
        raise ValueError("A mapping file path is required for reversible pseudonymisation.")
    refresh_manual_counts(session, source)
    bundle = load_document(source)
    forms = accepted_forms(session, bundle)
    mapping = build_mapping(
        forms,
        source_name=Path(source).name,
        source_sha256=sha256_file(source),
        permanent=permanent,
        same_as=link_names(forms),
        reserved=[token.placeholder for token in find_tokens(bundle.combined_text())],
    )
    removed_parts = [] if permanent else mapping.removed_parts
    target = Path(destination)
    with tempfile.TemporaryDirectory(prefix="pii-vault-export-") as folder:
        # Checked in a private folder first, so a leaky file never reaches the
        # place where someone might pick it up and share it.
        draft = Path(folder) / target.name
        write_warnings = write_document(
            source,
            draft,
            mapping.forward_pairs(),
            removed_parts=removed_parts,
            initials_pairs=mapping.initials_pairs(),
        )
        if permanent:
            if removed_parts:
                write_warnings.append(
                    "Permanent-mask mode removed embedded files that could not be processed. "
                    "Those files cannot be restored."
                )
            write_mask_marker(draft)
            write_warnings.append(MASK_MESSAGE)
        to_check = [value for pii_type, value in forms if pii_type != INITIALS_TYPE]
        kept = [item.value for item in session.detections if not item.accepted]
        reasons = check_export(draft, to_check, kept).reasons()
        session.warnings = [item for item in session.warnings if item not in session.export_reasons]
        session.export_reasons = reasons
        if reasons and not confirmed:
            raise ExportBlocked(reasons)
        target.parent.mkdir(parents=True, exist_ok=True)
        if secret is not None:
            save_mapping(mapping, mapping_path, secret)
        shutil.copyfile(draft, target)
        if permanent:
            shutil.copyfile(marker_path_for(draft), marker_path_for(target))
    for warning in write_warnings + reasons:
        if warning not in session.warnings:
            session.warnings.append(warning)
    return None if permanent else mapping


def restore_file(
    source: str | Path,
    destination: str | Path,
    mapping_path: str | Path | None,
    passphrase: str | None = None,
) -> MappingFile:
    if is_permanently_masked(source, mapping_path):
        raise ValueError(MASK_MESSAGE)
    if not mapping_path:
        raise ValueError("A mapping file is required to restore a pseudonymised document.")
    mapping = load_mapping(mapping_path, passphrase)
    notes = mapping.placeholder_notes(load_document(source).combined_text())
    mapping.restore_warnings = notes + restore_document(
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
