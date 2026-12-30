"""Read and rewrite PDF text, metadata, annotations, and form fields."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterator
from urllib.parse import unquote

from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DecodedStreamObject,
    DictionaryObject,
    IndirectObject,
    NameObject,
    StreamObject,
    TextStringObject,
)

from pii_vault.documents.attachments import (
    can_process_attachment,
    scan_attachment_bytes,
    transform_attachment_bytes,
)
from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.mapping import RemovedPart
from pii_vault.matching import (
    PlaceholderPairs,
    apply_pairs,
    contains,
    replacement_spans,
    without_placeholders,
)

# Text strings in a content stream. Numbers and drawing commands sit outside
# them, so replacing a value such as "200" cannot damage the page.
PDF_STRING_RE = re.compile(r"\((?:\\.|[^\\()])*\)", re.DOTALL)
PDF_HEX_RE = re.compile(r"<([0-9A-Fa-f\s]{2,})>")
PDF_ESCAPE_RE = re.compile(r"\\([0-7]{1,3}|\r\n|[\s\S])")
PDF_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "\n": "", "\r": "", "\r\n": ""}

# Private copies of document details that the page does not need.
HIDDEN_KEYS = ("/Metadata", "/PieceInfo")
IMAGE_REASON = "This PDF contains images. Text inside pictures is not detected."


def _escape_pdf_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _resolve(value: Any) -> Any:
    return value.get_object() if hasattr(value, "get_object") else value


def _metadata_chunks(reader: PdfReader) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for key, value in (reader.metadata or {}).items():
        if value:
            chunks.append(TextChunk(location=f"metadata:{key}", text=str(value)))
            if key == "/Author":
                chunks.append(TextChunk(location="identity", text=str(value)))
    return chunks


def _annotation_text(annot: Any) -> str:
    obj = _resolve(annot)
    parts = []
    for key in ("/Contents", "/T", "/TU", "/V"):
        value = _resolve(obj.get(key)) if hasattr(obj, "get") else None
        if value:
            parts.append(str(value))
    action = _resolve(obj.get("/A")) if hasattr(obj, "get") else None
    link = action.get("/URI") if isinstance(action, DictionaryObject) else None
    if link:
        parts.append(unquote(link.decode("latin-1") if isinstance(link, bytes) else str(link)))
    return "\n".join(parts)


def _appearance_streams(annot: Any) -> Iterator[StreamObject]:
    """The drawn pictures of an annotation, which hold their own text."""
    pending = [_resolve(_resolve(annot).get("/AP"))]
    while pending:
        item = pending.pop()
        if isinstance(item, StreamObject):
            yield item
        elif isinstance(item, DictionaryObject):
            pending.extend(_resolve(value) for value in item.values())


def _appearance_text(page: Any, annot: Any) -> str:
    parts: list[str] = []
    for stream in _appearance_streams(annot):
        try:
            text = page.extract_xform_text(stream)
        except Exception:
            text = ""
        parts.append(text or _literal_text(stream.get_data()))
    return "\n".join(part for part in parts if part.strip())


def unescape_literal(literal: str) -> str:
    """Turn a PDF string such as ``(a\\050b)`` into its text."""

    def decode(match: re.Match[str]) -> str:
        code = match.group(1)
        return chr(int(code, 8) & 0xFF) if code[0] in "01234567" else PDF_ESCAPES.get(code, code)

    return PDF_ESCAPE_RE.sub(decode, literal[1:-1])


def content_strings(data: bytes) -> list[str]:
    """Every text string in a content stream, in order."""
    text = data.decode("latin-1")
    strings = [unescape_literal(item) for item in PDF_STRING_RE.findall(text)]
    for digits in PDF_HEX_RE.findall(text):
        digits = "".join(digits.split())
        strings.append(bytes.fromhex(digits + "0" * (len(digits) % 2)).decode("latin-1"))
    return strings


def _literal_text(data: bytes) -> str:
    return " ".join(content_strings(data))


def _is_file_annotation(annot: Any) -> bool:
    obj = _resolve(annot)
    return hasattr(obj, "get") and obj.get("/Subtype") == "/FileAttachment"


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


def has_images(reader: PdfReader) -> bool:
    """True when a page draws a picture, directly or inside a form."""
    for page in reader.pages:
        pending = [_resolve(page.get("/Resources"))]
        seen: set[int] = set()
        while pending:
            resources = pending.pop()
            if not isinstance(resources, DictionaryObject):
                continue
            for value in (_resolve(resources.get("/XObject")) or {}).values():
                item = _resolve(value)
                if not isinstance(item, StreamObject) or id(item) in seen:
                    continue
                seen.add(id(item))
                if item.get("/Subtype") == "/Image":
                    return True
                pending.append(_resolve(item.get("/Resources")))
        contents = page.get_contents()
        if contents is not None and re.search(rb"\bBI\b.{0,400}?\bID\b", contents.get_data(), re.DOTALL):
            return True
    return False


def load_pdf(path: Path) -> DocumentBundle:
    reader = PdfReader(str(path))
    warnings: list[str] = []
    unverified: list[str] = []
    chunks: list[TextChunk] = []
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported. Remove the password and try again.")
    chunks.extend(_metadata_chunks(reader))
    silent_pages: list[int] = []
    for index, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""
        if text.strip():
            chunks.append(TextChunk(location=f"page:{index}", text=text))
        elif page.get_contents() is not None and page.get_contents().get_data().strip():
            silent_pages.append(index)
        for annot_index, annot in enumerate(page.annotations or [], start=1):
            annot_text = _annotation_text(annot)
            if annot_text.strip():
                chunks.append(TextChunk(location=f"annotation:{index}:{annot_index}", text=annot_text))
            drawn = _appearance_text(page, annot)
            if drawn.strip():
                chunks.append(TextChunk(location=f"annotation:{index}:{annot_index}", text=drawn))
            obj = _resolve(annot)
            author = obj.get("/T") if hasattr(obj, "get") else None
            if author and str(obj.get("/Subtype") or "") != "/Widget":
                chunks.append(TextChunk(location="identity", text=str(author)))
            if _is_file_annotation(annot):
                warnings.append(
                    f"Page {index} has a file attached to a comment. It cannot be scanned safely, "
                    "so the comment and its file will be left out of the exported document."
                )
    try:
        titles = list(_outline_titles(reader.outline))
    except Exception:
        titles = []
        unverified.append("The bookmarks are damaged and cannot be read.")
    chunks.extend(TextChunk(location="bookmark", text=title) for title in titles)
    for name, field in (reader.get_fields() or {}).items():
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
            nested = scan_attachment_bytes(name, data, "attachment")
            chunks.extend(nested.chunks)
            warnings.extend(nested.warnings)
            unverified.extend(nested.unverified)
        else:
            warnings.append(
                f"Embedded PDF attachment {name} cannot be scanned safely. "
                "It will be removed from the exported document."
            )
    if silent_pages:
        pages = ", ".join(str(number) for number in silent_pages)
        unverified.append(
            f"No extractable text was found on page {pages}. "
            "Scanned PDFs and image-only pages are not processed."
        )
    if has_images(reader):
        unverified.append(IMAGE_REASON)
    return DocumentBundle(
        path=path, format="pdf", chunks=chunks, warnings=warnings, unverified=unverified
    )


def _outline_titles(outline: Any) -> Iterator[str]:
    for item in outline or []:
        if isinstance(item, list):
            yield from _outline_titles(item)
        elif getattr(item, "title", None):
            yield str(item.title)


def _replace_page_content(page: Any, pairs: list[tuple[str, str]]) -> None:
    contents = page.get_contents()
    if contents is None:
        return
    text = contents.get_data().decode("latin-1")

    def replace(match: re.Match[str]) -> str:
        literal = match.group(0)
        plain = unescape_literal(literal)
        updated = apply_pairs(plain, pairs)
        return literal if updated == plain else f"({_escape_pdf_literal(updated)})"

    updated = PDF_STRING_RE.sub(replace, text)
    if updated != text:
        stream = DecodedStreamObject()
        stream.set_data(updated.encode("latin-1"))
        page[NameObject("/Contents")] = stream


def _replace_annotations(page: Any, pairs: list[tuple[str, str]], restoring: bool) -> int:
    """Rewrite annotations. Returns how many attached-file comments were left out."""
    annots = _resolve(page.get("/Annots"))
    if not annots:
        return 0
    kept = ArrayObject()
    left_out = 0
    for annot in annots:
        if _is_file_annotation(annot) and not restoring:
            left_out += 1
            continue
        obj = _resolve(annot)
        before = f"{_annotation_text(annot)}\n{_appearance_text(page, annot)}"
        _replace_strings(obj, pairs)
        # The drawn picture still shows the old words. Viewers draw a new one
        # from the updated text, so the old picture goes.
        if "/AP" in obj and apply_pairs(before, pairs) != before:
            del obj["/AP"]
        kept.append(annot)
    page[NameObject("/Annots")] = kept
    return left_out


def _replace_strings(root: Any, pairs: list[tuple[str, str]], seen: set[int] | None = None) -> None:
    """Rewrite every text string reachable from an object: bookmarks, form
    defaults, tooltips, link targets, and descriptions for screen readers."""
    seen = set() if seen is None else seen
    pending = [root]
    while pending:
        item = pending.pop()
        if isinstance(item, IndirectObject):
            if item.idnum in seen:
                continue
            seen.add(item.idnum)
            item = _resolve(item)
        if isinstance(item, DictionaryObject):
            for key in HIDDEN_KEYS:
                if key in item:
                    del item[key]
            # A form field's /T is its internal name, which the form relies on.
            is_field = "/FT" in item or item.get("/Subtype") == "/Widget"
            for key in list(item.keys()):  # Bookmarks iterate over their children.
                value = item.raw_get(key)
                if isinstance(value, (TextStringObject, ByteStringObject)):
                    if not (is_field and key == "/T"):
                        item[NameObject(key)] = _replaced_string(value, pairs)
                elif key not in {"/P", "/Parent"}:  # These lead back up the tree.
                    pending.append(value)
        elif isinstance(item, ArrayObject):
            for index, value in enumerate(item):
                if isinstance(value, (TextStringObject, ByteStringObject)):
                    item[index] = _replaced_string(value, pairs)
                else:
                    pending.append(value)


def _replaced_string(value: Any, pairs: list[tuple[str, str]]) -> Any:
    text = value.decode("latin-1") if isinstance(value, ByteStringObject) else str(value)
    updated = apply_pairs(text, pairs)
    return value if updated == text else TextStringObject(updated)


def _rewrite_text_pdf(bundle_texts: list[str], destination: Path) -> bool:
    """Write a plain text PDF. Returns True when some letters could not be written."""
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=11)
    lost = False
    for block in bundle_texts:
        safe = block.encode("latin-1", errors="replace").decode("latin-1")
        lost = lost or safe != block
        pdf.multi_cell(0, 6, safe)
        pdf.ln(2)
    pdf.output(str(destination))
    return lost


def _add_attachments(
    writer: PdfWriter,
    source_reader: PdfReader,
    pairs: list[tuple[str, str]],
    removed_parts: list[RemovedPart] | None,
    restoring: bool,
    initials_pairs: list[tuple[str, str]] | None,
) -> list[str]:
    warnings: list[str] = []
    attachments = _attachment_bytes(source_reader)
    existing = {name for name, _ in attachments}
    for name, data in attachments:
        out_name = apply_pairs(name, pairs)
        if can_process_attachment(name):
            processed = transform_attachment_bytes(
                name, data, pairs, initials_pairs=initials_pairs, restoring=restoring
            )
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


def save_pdf(writer: PdfWriter, destination: Path) -> None:
    """Write only the objects the document still uses.

    pypdf keeps replaced objects, such as the original page text, in the file
    unless it is asked to drop them. Older versions drop one layer at a time,
    so an object used only by a dropped object needs another pass.
    """
    for _ in range(4):
        writer.compress_identical_objects()
    with destination.open("wb") as handle:
        writer.write(handle)


def _still_present(path: Path, pairs: list[tuple[str, str]], restoring: bool) -> bool:
    reader = PdfReader(str(path))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    text += "\n" + "\n".join(str(value) for value in (reader.metadata or {}).values() if value)
    if restoring:
        return bool(replacement_spans(text, pairs))
    text = without_placeholders(text)
    return any(contains(text, original) for original, _ in pairs if original)


def write_pdf(
    source: Path,
    destination: Path,
    pairs: list[tuple[str, str]],
    removed_parts: list[RemovedPart] | None = None,
    restoring: bool = False,
    initials_pairs: list[tuple[str, str]] | None = None,
) -> list[str]:
    warnings: list[str] = []
    reader = PdfReader(str(source))
    if reader.is_encrypted:
        raise ValueError("Password-protected PDFs are not supported.")

    if restoring:
        # The built-in PDF fonts have Latin letters only. A visible placeholder is
        # better than a row of question marks in place of a Chinese name.
        page_pairs = PlaceholderPairs((old, new) for old, new in pairs if _is_latin(new))
        if len(page_pairs) < len(pairs):
            warnings.append(
                "Some originals use letters that this PDF cannot show, such as Chinese characters. "
                "Their placeholders were left on the page. The mapping file still holds the originals."
            )
    else:
        page_pairs = pairs

    writer = PdfWriter()
    writer.append(reader)

    if reader.metadata:
        writer.add_metadata(
            {
                key: apply_pairs(str(value), pairs) if value else value
                for key, value in reader.metadata.items()
            }
        )

    left_out = 0
    for page in writer.pages:
        _replace_page_content(page, page_pairs)
        left_out += _replace_annotations(page, pairs, restoring)
    if left_out:
        warnings.append(f"Left out {left_out} comment(s) with an attached file.")
    _replace_strings(writer.root_object, pairs)

    updates = {}
    for name, field in (reader.get_fields() or {}).items():
        value = str(field.get("/V") or "") if isinstance(field, dict) else ""
        if value and apply_pairs(value, pairs) != value:
            updates[name] = apply_pairs(value, pairs)
    if updates:
        for page in writer.pages:
            try:
                writer.update_page_form_field_values(page, updates)
            except Exception:
                warnings.append("Some PDF form fields could not be updated in place.")
                break

    warnings.extend(
        _add_attachments(writer, reader, pairs, removed_parts, restoring, initials_pairs)
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    save_pdf(writer, destination)

    if _still_present(destination, page_pairs, restoring):
        bundle = load_pdf(source)
        lost = _rewrite_text_pdf(
            [
                apply_pairs(chunk.text, page_pairs)
                for chunk in bundle.chunks
                if chunk.location not in {"identity", "initials"}
            ],
            destination,
        )
        warnings.append(
            "PDF layout was simplified because in-place text replacement could not safely rewrite every occurrence."
        )
        if lost:
            warnings.append(
                "Some letters, such as Chinese characters, could not be written to the simplified PDF "
                "and appear as question marks."
            )
        # Re-attach files after a layout rewrite, which otherwise drops them.
        rewritten_writer = PdfWriter()
        rewritten_writer.append(PdfReader(str(destination)))
        _add_attachments(
            rewritten_writer,
            reader,
            pairs,
            removed_parts if restoring else None,
            restoring,
            initials_pairs,
        )
        save_pdf(rewritten_writer, destination)

    return warnings


def _is_latin(value: str) -> bool:
    try:
        value.encode("latin-1")
    except UnicodeEncodeError:
        return False
    return True
