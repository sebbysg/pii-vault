"""Read and rewrite PDF text, metadata, annotations, and form fields."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, TextStringObject

from pii_vault.documents.attachments import (
    can_process_attachment,
    scan_attachment_bytes,
    transform_attachment_bytes,
)
from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.mapping import RemovedPart, apply_pairs


def _escape_pdf_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _metadata_chunks(reader: PdfReader) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    metadata = reader.metadata
    if not metadata:
        return chunks
    for key, value in metadata.items():
        if value:
            chunks.append(TextChunk(location=f"metadata:{key}", text=str(value)))
    return chunks


def _annotation_text(annot) -> str:
    obj = annot.get_object() if hasattr(annot, "get_object") else annot
    parts = []
    for key in ("/Contents", "/T", "/TU", "/V"):
        value = obj.get(key) if hasattr(obj, "get") else None
        if value:
            parts.append(str(value))
    return "\n".join(parts)


def _attachment_bytes(reader: PdfReader) -> list[tuple[str, bytes]]:
    items: list[tuple[str, bytes]] = []
    attachments = reader.attachments or {}
    for name in attachments:
        payload = attachments[name]
        if isinstance(payload, list):
            payload = payload[0] if payload else b""
        if isinstance(payload, str):
            payload = payload.encode("utf-8")
        items.append((name, bytes(payload)))
    return items


def load_pdf(path: Path) -> DocumentBundle:
    reader = PdfReader(str(path))
    warnings: list[str] = []
    chunks: list[TextChunk] = []
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported. Remove the password and try again.")
    chunks.extend(_metadata_chunks(reader))
    extracted_any = False
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            extracted_any = True
            chunks.append(TextChunk(location=f"page:{index}", text=text))
        annots = page.annotations or []
        for annot_index, annot in enumerate(annots, start=1):
            annot_text = _annotation_text(annot)
            if annot_text.strip():
                chunks.append(TextChunk(location=f"annotation:{index}:{annot_index}", text=annot_text))
            obj = annot.get_object() if hasattr(annot, "get_object") else annot
            subtype = str(obj.get("/Subtype") or "") if hasattr(obj, "get") else ""
            author = obj.get("/T") if hasattr(obj, "get") else None
            if author and subtype != "/Widget":
                chunks.append(TextChunk(location="identity", text=str(author)))
    fields = reader.get_fields() or {}
    for name, field in fields.items():
        value = ""
        if isinstance(field, dict):
            value = str(field.get("/V") or field.get("value") or "")
        else:
            value = str(getattr(field, "value", "") or "")
        label = f"{name} {value}".strip()
        if label:
            chunks.append(TextChunk(location=f"form:{name}", text=label))
    for name, data in _attachment_bytes(reader):
        chunks.append(TextChunk(location=f"attachment-name:{name}", text=name))
        if can_process_attachment(name):
            texts, nested_warnings = scan_attachment_bytes(name, data)
            for text in texts:
                chunks.append(TextChunk(location=f"attachment:{name}", text=text))
            warnings.extend(nested_warnings)
        else:
            warnings.append(
                f"Embedded PDF attachment {name} cannot be scanned safely. "
                "It will be removed from the exported document."
            )
    if not extracted_any:
        warnings.append(
            "No extractable text was found. Scanned PDFs and image-only pages are not processed."
        )
    return DocumentBundle(path=path, format="pdf", chunks=chunks, warnings=warnings)


def _replace_page_content(page, pairs: list[tuple[str, str]]) -> bool:
    contents = page.get_contents()
    if contents is None:
        return False
    try:
        data = contents.get_data()
    except Exception:
        return False
    try:
        text = data.decode("latin-1")
    except Exception:
        return False
    updated = text
    for original, replacement in pairs:
        if not original:
            continue
        updated = updated.replace(original, replacement)
        updated = updated.replace(_escape_pdf_literal(original), _escape_pdf_literal(replacement))
    if updated == text:
        return False
    stream = DecodedStreamObject()
    stream.set_data(updated.encode("latin-1", errors="replace"))
    page[NameObject("/Contents")] = stream
    return True


def _update_annotations(page, pairs: list[tuple[str, str]]) -> None:
    annots = page.get("/Annots")
    if not annots:
        return
    for annot in annots:
        obj = annot.get_object()
        keys = ("/Contents", "/TU", "/V")
        if str(obj.get("/Subtype") or "") != "/Widget":
            keys = ("/Contents", "/T", "/TU", "/V")
        for key in keys:
            if key in obj and obj[key] is not None:
                original = str(obj[key])
                updated = apply_pairs(original, pairs)
                if updated != original:
                    obj[NameObject(key)] = TextStringObject(updated)


def _rewrite_text_pdf(bundle_texts: list[str], destination: Path) -> None:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    for block in bundle_texts:
        safe = block.encode("latin-1", errors="replace").decode("latin-1")
        pdf.multi_cell(0, 6, safe)
        pdf.ln(2)
    pdf.output(str(destination))


def _add_attachments(
    writer: PdfWriter,
    source_reader: PdfReader,
    pairs: list[tuple[str, str]],
    removed_parts: list[RemovedPart] | None,
    restoring: bool,
) -> list[str]:
    warnings: list[str] = []
    existing = {name for name, _ in _attachment_bytes(source_reader)}
    for name, data in _attachment_bytes(source_reader):
        out_name = apply_pairs(name, pairs)
        if can_process_attachment(name):
            processed = transform_attachment_bytes(name, data, pairs)
            writer.add_attachment(out_name, processed)
        elif restoring:
            writer.add_attachment(name, data)
        else:
            if removed_parts is not None:
                removed_parts.append(RemovedPart.from_bytes("pdf-attachment", name, data))
            warnings.append(
                f"Removed embedded PDF attachment {name} because it cannot be processed safely."
            )
    if restoring and removed_parts:
        for part in removed_parts:
            if part.kind == "pdf-attachment" and part.name not in existing:
                writer.add_attachment(part.name, part.data())
                warnings.append(f"Restored embedded PDF attachment {part.name}.")
    return warnings


def write_pdf(
    source: Path,
    destination: Path,
    pairs: list[tuple[str, str]],
    removed_parts: list[RemovedPart] | None = None,
    restoring: bool = False,
) -> list[str]:
    warnings: list[str] = []
    reader = PdfReader(str(source))
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported.")

    writer = PdfWriter()
    writer.append(reader)

    if reader.metadata:
        new_meta = {}
        for key, value in reader.metadata.items():
            new_meta[key] = apply_pairs(str(value), pairs) if value else value
        writer.add_metadata(new_meta)

    originals = [original for original, _ in pairs if original]

    for page in writer.pages:
        _replace_page_content(page, pairs)
        _update_annotations(page, pairs)

    fields = reader.get_fields() or {}
    if fields:
        updates = {}
        for name, field in fields.items():
            value = ""
            if isinstance(field, dict):
                value = str(field.get("/V") or "")
            if value:
                updates[name] = apply_pairs(value, pairs)
        if updates:
            for page in writer.pages:
                try:
                    writer.update_page_form_field_values(page, updates)
                except Exception:
                    warnings.append("Some PDF form fields could not be updated in place.")
                    break

    warnings.extend(_add_attachments(writer, reader, pairs, removed_parts, restoring))

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as handle:
        writer.write(handle)

    check = PdfReader(str(destination))
    leftover = []
    for page in check.pages:
        text = page.extract_text() or ""
        for original in originals:
            if original and original in text:
                leftover.append(original)
    meta_blob = " ".join(str(v) for v in (check.metadata or {}).values() if v)
    for original in originals:
        if original and original in meta_blob:
            leftover.append(original)

    if leftover:
        bundle = load_pdf(source)
        rewritten = [apply_pairs(chunk.text, pairs) for chunk in bundle.chunks]
        _rewrite_text_pdf(rewritten, destination)
        warnings.append(
            "PDF layout was simplified because in-place text replacement could not safely rewrite every occurrence."
        )
        # Re-attach files after a layout rewrite, which otherwise drops them.
        rewritten_reader = PdfReader(str(destination))
        rewritten_writer = PdfWriter()
        rewritten_writer.append(rewritten_reader)
        warnings.extend(
            _add_attachments(
                rewritten_writer,
                reader,
                pairs,
                None if not restoring else removed_parts,
                restoring,
            )
        )
        with destination.open("wb") as handle:
            rewritten_writer.write(handle)

    return warnings
