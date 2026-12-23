"""Read and rewrite PDF text, metadata, annotations, and form fields."""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, NameObject, TextStringObject

from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.mapping import apply_pairs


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
    if reader.attachments:
        warnings.append(
            "This PDF has embedded attachments. Attachment contents are not scanned or rewritten."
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
        for key in ("/Contents", "/T", "/TU", "/V"):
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


def write_pdf(source: Path, destination: Path, pairs: list[tuple[str, str]]) -> list[str]:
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
    remaining_before_rewrite = False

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

    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("wb") as handle:
        writer.write(handle)

    # If originals are still extractable, rewrite a text PDF so export is safe.
    check = PdfReader(str(destination))
    leftover = []
    extracted_blocks = []
    for page in check.pages:
        text = page.extract_text() or ""
        extracted_blocks.append(text)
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
        remaining_before_rewrite = True

    if reader.attachments:
        warnings.append(
            "Embedded PDF attachments were copied unchanged and were not scanned."
        )
    return warnings
