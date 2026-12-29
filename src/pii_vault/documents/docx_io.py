"""Read and rewrite .docx files, including hidden text locations.

XML is read and written with lxml. It keeps the namespace prefixes that Word
names in ``mc:Ignorable``; without them Word can refuse to open the file.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from posixpath import dirname, normpath
from typing import Iterator
from urllib.parse import quote, unquote

from lxml import etree

from pii_vault.documents.attachments import (
    can_process_attachment,
    scan_attachment_bytes,
    transform_attachment_bytes,
)
from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.mapping import RemovedPart
from pii_vault.matching import apply_pairs, replacement_spans

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"

PARAGRAPH_TAGS = {f"{{{W_NS}}}p", f"{{{A_NS}}}p"}
# Visible text, deleted text, and field codes are separate streams. Text must
# never move from one to another, or a sentence could vanish from the page.
STREAM_TAGS = {
    f"{{{W_NS}}}t": "visible",
    f"{{{A_NS}}}t": "visible",
    f"{{{W_NS}}}delText": "deleted",
    f"{{{W_NS}}}instrText": "field",
    f"{{{W_NS}}}delInstrText": "field",
}
BREAK_TAGS = {
    f"{{{W_NS}}}tab": "\t",
    f"{{{W_NS}}}br": "\n",
    f"{{{W_NS}}}cr": "\n",
    f"{{{A_NS}}}br": "\n",
}

IDENTITY_ATTRS = {"author", "userId"}
INITIALS_ATTR = "initials"
IDENTITY_TAGS = {"author", "userId", "creator", "lastModifiedBy", "Manager"}
TEXT_ATTRS = {"descr", "title", "tooltip", "instr"}
# Elements whose w:val holds words that a person typed.
VALUE_TAGS = {f"{{{W_NS}}}{name}" for name in ("alias", "tag", "docVar")}

# These parts hold formatting, not document text.
FORMAT_PARTS = ("word/styles", "word/fontTable", "word/numbering", "word/webSettings", "word/theme/")
IMPORTED_SUFFIXES = (".htm", ".html", ".mht", ".mhtml", ".rtf", ".txt")
THUMBNAIL_PREFIX = "docProps/thumbnail"
LINK_SAFE = ":/?#@!$&'()*+,;=%"
REMOVED_KIND = "docx-embedding"


def parse_xml(data: bytes) -> etree._Element:
    parser = etree.XMLParser(resolve_entities=False, no_network=True, strip_cdata=False)
    return etree.fromstring(data, parser)


def serialise_xml(root: etree._Element) -> bytes:
    return etree.tostring(root.getroottree(), encoding="UTF-8", xml_declaration=True, standalone=True)


def _elements(root: etree._Element) -> Iterator[etree._Element]:
    """Every element, without comments and processing instructions."""
    return root.iter("*")


def _local_name(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _own_paragraph(node: etree._Element) -> etree._Element | None:
    for ancestor in node.iterancestors():
        if ancestor.tag in PARAGRAPH_TAGS:
            return ancestor
    return None


def _streams(paragraph: etree._Element) -> dict[str, list[tuple[etree._Element | None, str]]]:
    """Split a paragraph into streams of (text node, text) pieces.

    A break or tab has no text node. Text boxes hold their own paragraphs,
    so their text is left to those.
    """
    streams: dict[str, list[tuple[etree._Element | None, str]]] = {}
    for node in _elements(paragraph):
        stream = STREAM_TAGS.get(node.tag)
        if stream is None and node.tag not in BREAK_TAGS:
            continue
        if _own_paragraph(node) is not paragraph:
            continue
        if stream is None:
            streams.setdefault("visible", []).append((None, BREAK_TAGS[node.tag]))
        elif node.text:
            streams.setdefault(stream, []).append((node, node.text))
    return streams


def _rewrite_stream(
    pieces: list[tuple[etree._Element | None, str]], pairs: list[tuple[str, str]]
) -> bool:
    """Replace values that may span several runs, leaving other runs alone."""
    spans = replacement_spans("".join(text for _, text in pieces), pairs)
    if not spans:
        return False
    position = 0
    for node, text in pieces:
        start, end = position, position + len(text)
        position = end
        if node is None:
            continue
        parts: list[str] = []
        cursor = start
        for span_start, span_end, replacement in spans:
            if span_end <= start or span_start >= end:
                continue
            parts.append(text[cursor - start : max(span_start, start) - start])
            if span_start >= start:
                # The run where the value begins carries the whole replacement.
                parts.append(replacement)
            cursor = min(span_end, end)
        updated = "".join(parts) + text[cursor - start :]
        if updated != text:
            node.text = updated
            if updated != updated.strip() and node.tag.startswith(f"{{{W_NS}}}"):
                node.set(XML_SPACE, "preserve")
    return True


def _leaves(root: etree._Element) -> Iterator[etree._Element]:
    """Elements that hold text outside Word paragraphs, such as chart labels."""
    for node in _elements(root):
        if node.tag not in STREAM_TAGS and node.text and node.text.strip():
            yield node


def _is_number_cache(node: etree._Element) -> bool:
    return any(_local_name(parent.tag) in {"numCache", "numLit"} for parent in node.iterancestors())


def _text_attributes(root: etree._Element) -> Iterator[tuple[etree._Element, str, str]]:
    """Yield (element, attribute, kind) for attributes that can hold words."""
    for node in _elements(root):
        for attribute, value in node.attrib.items():
            if not value.strip():
                continue
            name = _local_name(attribute)
            if name in IDENTITY_ATTRS:
                yield node, attribute, "identity"
            elif name == INITIALS_ATTR:
                yield node, attribute, "initials"
            elif name in TEXT_ATTRS or (name == "val" and node.tag in VALUE_TAGS):
                yield node, attribute, "text"


def _location_for(part_name: str) -> str:
    for prefix, location in (
        ("word/header", "header"),
        ("word/footer", "footer"),
        ("word/comments", "comment"),
        ("word/footnotes", "footnote"),
        ("word/endnotes", "endnote"),
        ("word/people", "identity"),
        ("word/glossary", "glossary"),
        ("word/charts", "chart"),
        ("word/diagrams", "diagram"),
        ("customXml/", "custom-xml"),
        ("docProps/", "metadata"),
    ):
        if part_name.startswith(prefix):
            return location
    return "body"


def _has_document_text(name: str) -> bool:
    return (
        name.endswith(".xml")
        and name != "[Content_Types].xml"
        and not name.startswith(FORMAT_PARTS)
    )


def _external_targets(root: etree._Element) -> Iterator[etree._Element]:
    """Relationships that point outside the file, such as mailto links."""
    for node in _elements(root):
        if node.get("TargetMode") == "External" and node.get("Target"):
            yield node


def _scan_part(name: str, root: etree._Element) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    location = _location_for(name)
    for paragraph in _elements(root):
        if paragraph.tag not in PARAGRAPH_TAGS:
            continue
        for pieces in _streams(paragraph).values():
            text = "".join(piece for _, piece in pieces)
            if text.strip():
                chunks.append(TextChunk(location=location, text=text))
    for node in _leaves(root):
        if _is_number_cache(node):
            continue
        is_identity = _local_name(node.tag) in IDENTITY_TAGS
        chunks.append(TextChunk(location=location, text=node.text.strip()))
        if is_identity:
            chunks.append(TextChunk(location="identity", text=node.text.strip()))
    for node, attribute, kind in _text_attributes(root):
        where = location if kind == "text" else kind
        chunks.append(TextChunk(location=where, text=node.get(attribute).strip()))
    return chunks


def _rewrite_part(
    root: etree._Element,
    pairs: list[tuple[str, str]],
    initials_pairs: list[tuple[str, str]],
) -> bool:
    changed = False
    for paragraph in list(_elements(root)):
        if paragraph.tag in PARAGRAPH_TAGS:
            for pieces in _streams(paragraph).values():
                changed = _rewrite_stream(pieces, pairs) or changed
    for node in _leaves(root):
        updated = apply_pairs(node.text, pairs)
        if updated != node.text:
            node.text = updated
            changed = True
    for node, attribute, kind in list(_text_attributes(root)):
        value = node.get(attribute)
        updated = apply_pairs(value, initials_pairs if kind == "initials" else pairs)
        if updated != value:
            node.set(attribute, updated)
            changed = True
    return changed


def _related_parts(archive: zipfile.ZipFile) -> set[str]:
    """Names of the parts that another part of the document points to."""
    related: set[str] = set()
    for name in archive.namelist():
        if not name.endswith(".rels"):
            continue
        base = dirname(dirname(name))
        for node in _elements(parse_xml(archive.read(name))):
            target = node.get("Target")
            if target and node.get("TargetMode") != "External":
                path = target.lstrip("/") if target.startswith("/") else f"{base}/{target}"
                related.add(normpath(path).lstrip("/"))
    return related


def load_docx(path: Path) -> DocumentBundle:
    chunks: list[TextChunk] = []
    warnings: list[str] = []
    unverified: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(name.startswith("word/media/") for name in names):
            unverified.append("This document contains images. Text inside pictures is not detected.")
        for name in names:
            if name.startswith("word/embeddings/"):
                filename = Path(name).name
                if can_process_attachment(filename):
                    nested = scan_attachment_bytes(filename, archive.read(name), "embedding")
                    chunks.extend(nested.chunks)
                    warnings.extend(nested.warnings)
                    unverified.extend(nested.unverified)
                elif archive.getinfo(name).file_size:
                    warnings.append(
                        f"Embedded Word object {filename} cannot be scanned safely. "
                        "It will be removed from the exported document."
                    )
            elif name.lower().endswith(IMPORTED_SUFFIXES):
                unverified.append(f"The imported part {Path(name).name} cannot be read.")
            elif _has_document_text(name) or name.endswith(".rels"):
                try:
                    root = parse_xml(archive.read(name))
                except etree.XMLSyntaxError:
                    unverified.append(f"The part {Path(name).name} is damaged and cannot be read.")
                    continue
                if name.endswith(".rels"):
                    for node in _external_targets(root):
                        chunks.append(TextChunk("hyperlink", unquote(node.get("Target"))))
                else:
                    chunks.extend(_scan_part(name, root))
    return DocumentBundle(
        path=path,
        format="docx",
        chunks=chunks,
        warnings=warnings,
        unverified=unverified,
    )


def write_docx(
    source: Path,
    destination: Path,
    pairs: list[tuple[str, str]],
    removed_parts: list[RemovedPart] | None = None,
    restoring: bool = False,
    initials_pairs: list[tuple[str, str]] | None = None,
) -> list[str]:
    warnings: list[str] = []
    initials = pairs if restoring else (initials_pairs or [])
    destination.parent.mkdir(parents=True, exist_ok=True)
    to_restore = {
        part.name: part.data()
        for part in (removed_parts or [])
        if restoring and part.kind == REMOVED_KIND
    }
    with zipfile.ZipFile(source) as reader, zipfile.ZipFile(
        destination, "w", compression=zipfile.ZIP_DEFLATED
    ) as writer:
        related = _related_parts(reader)
        # The thumbnail is a picture of the first page, so it can show the originals.
        dropped = set() if restoring else {
            name
            for name in reader.namelist()
            if name.startswith(THUMBNAIL_PREFIX)
            or (
                name.startswith("word/embeddings/")
                and not can_process_attachment(name)
                and name not in related
            )
        }
        for info in reader.infolist():
            name = info.filename
            data = reader.read(name)
            if name in dropped and name.startswith(THUMBNAIL_PREFIX):
                continue
            if name in to_restore:
                data = to_restore.pop(name)
                warnings.append(f"Restored embedded Word object {Path(name).name}.")
            elif name.startswith("word/embeddings/"):
                filename = Path(name).name
                if can_process_attachment(filename):
                    data = transform_attachment_bytes(
                        filename, data, pairs, initials_pairs=initials_pairs, restoring=restoring
                    )
                elif not restoring and data:
                    if removed_parts is not None:
                        removed_parts.append(RemovedPart.from_bytes(REMOVED_KIND, name, data))
                    warnings.append(
                        f"Removed embedded Word object {filename} because it cannot be processed safely."
                    )
                    if name in dropped:
                        continue
                    # The page still points here. An empty object keeps the file valid.
                    data = b""
            elif name.endswith(".rels"):
                root = parse_xml(data)
                changed = False
                for node in _external_targets(root):
                    target = node.get("Target")
                    updated = apply_pairs(target, pairs)
                    if updated == target:
                        updated = apply_pairs(unquote(target), pairs)
                        if updated == unquote(target):
                            continue
                    # Square brackets are not allowed in a link address.
                    node.set("Target", quote(updated, safe=LINK_SAFE))
                    changed = True
                if not restoring:
                    for node in list(_elements(root)):
                        if (node.get("Target") or "").lstrip("/").startswith(THUMBNAIL_PREFIX):
                            node.getparent().remove(node)
                            changed = True
                if changed:
                    data = serialise_xml(root)
            elif name == "[Content_Types].xml":
                root = parse_xml(data)
                stale = [n for n in _elements(root) if (n.get("PartName") or "/")[1:] in dropped]
                for node in stale:
                    node.getparent().remove(node)
                if stale:
                    data = serialise_xml(root)
            elif _has_document_text(name):
                try:
                    root = parse_xml(data)
                except etree.XMLSyntaxError:
                    pass  # Kept as it is. The scan reported it, so export asks first.
                else:
                    if _rewrite_part(root, pairs, initials):
                        data = serialise_xml(root)
            writer.writestr(info, data)
        for name, payload in to_restore.items():
            writer.writestr(name, payload)
            warnings.append(f"Restored embedded Word object {Path(name).name}.")
    return warnings
