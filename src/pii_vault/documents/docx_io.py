"""Read and rewrite .docx files, including hidden text locations."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from pii_vault.documents.attachments import (
    can_process_attachment,
    scan_attachment_bytes,
    transform_attachment_bytes,
)
from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.mapping import RemovedPart, apply_pairs

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NS = {"w": W_NS}

TEXT_TAGS = {f"{{{W_NS}}}t", f"{{{W_NS}}}delText", f"{{{W_NS}}}instrText"}
PARA_TAG = f"{{{W_NS}}}p"
IDENTITY_ATTRS = {"author", "initials", "userId"}

CORE_TEXT_TAGS = {
    "{http://purl.org/dc/elements/1.1/}creator",
    "{http://purl.org/dc/elements/1.1/}title",
    "{http://purl.org/dc/elements/1.1/}subject",
    "{http://purl.org/dc/elements/1.1/}description",
    "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}lastModifiedBy",
    "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}keywords",
    "{http://schemas.openxmlformats.org/package/2006/metadata/core-properties}category",
    "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}Company",
    "{http://schemas.openxmlformats.org/officeDocument/2006/extended-properties}Manager",
}

WORD_PART_PREFIXES = (
    "word/document.xml",
    "word/header",
    "word/footer",
    "word/comments",
    "word/footnotes.xml",
    "word/endnotes.xml",
    "word/glossary/",
    "word/people.xml",
)


def _register_namespaces() -> None:
    ET.register_namespace("w", W_NS)
    ET.register_namespace("r", "http://schemas.openxmlformats.org/officeDocument/2006/relationships")
    ET.register_namespace("wp", "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing")
    ET.register_namespace("a", "http://schemas.openxmlformats.org/drawingml/2006/main")
    ET.register_namespace("cp", "http://schemas.openxmlformats.org/package/2006/metadata/core-properties")
    ET.register_namespace("dc", "http://purl.org/dc/elements/1.1/")
    ET.register_namespace("dcterms", "http://purl.org/dc/terms/")
    ET.register_namespace("dcmitype", "http://purl.org/dc/dcmitype/")
    ET.register_namespace("xsi", "http://www.w3.org/2001/XMLSchema-instance")
    ET.register_namespace("ep", "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties")
    ET.register_namespace("vt", "http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes")
    ET.register_namespace("w15", "http://schemas.microsoft.com/office/word/2012/wordml")


def _local_name(tag: str) -> str:
    if tag.startswith("{"):
        return tag.rsplit("}", 1)[-1]
    if ":" in tag:
        return tag.split(":", 1)[-1]
    return tag


def _is_word_part(name: str) -> bool:
    return any(name == prefix or name.startswith(prefix) for prefix in WORD_PART_PREFIXES)


def _paragraph_text(paragraph: ET.Element) -> str:
    parts: list[str] = []
    for node in paragraph.iter():
        if node.tag in TEXT_TAGS and node.text:
            parts.append(node.text)
    return "".join(parts)


def _set_paragraph_text(paragraph: ET.Element, new_text: str) -> None:
    nodes = [node for node in paragraph.iter() if node.tag in TEXT_TAGS]
    if not nodes:
        return
    nodes[0].text = new_text
    if new_text[:1].isspace() or new_text[-1:].isspace():
        nodes[0].set(f"{{{XML_NS}}}space", "preserve")
    for node in nodes[1:]:
        node.text = ""


def _location_for(part_name: str) -> str:
    if part_name.startswith("word/header"):
        return "header"
    if part_name.startswith("word/footer"):
        return "footer"
    if part_name.startswith("word/comments"):
        return "comment"
    if part_name.startswith("word/footnotes"):
        return "footnote"
    if part_name.startswith("word/endnotes"):
        return "endnote"
    if part_name.endswith("people.xml"):
        return "identity"
    if "glossary" in part_name:
        return "glossary"
    return "body"


def _identity_values(root: ET.Element) -> list[str]:
    values: list[str] = []
    for node in root.iter():
        for attr, value in node.attrib.items():
            if _local_name(attr) in IDENTITY_ATTRS and value and value.strip():
                values.append(value.strip())
        if _local_name(node.tag) in {"author", "userId"} and node.text and node.text.strip():
            values.append(node.text.strip())
    return values


def _replace_identities(root: ET.Element, pairs: list[tuple[str, str]]) -> bool:
    changed = False
    for node in root.iter():
        for attr, value in list(node.attrib.items()):
            if _local_name(attr) in IDENTITY_ATTRS and value:
                updated = apply_pairs(value, pairs)
                if updated != value:
                    node.set(attr, updated)
                    changed = True
        if _local_name(node.tag) in {"author", "userId"} and node.text:
            updated = apply_pairs(node.text, pairs)
            if updated != node.text:
                node.text = updated
                changed = True
    return changed


def load_docx(path: Path) -> DocumentBundle:
    chunks: list[TextChunk] = []
    warnings: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(name.startswith("word/media/") for name in names):
            warnings.append("This document contains images. Text inside pictures is not detected.")
        embeddings = [name for name in names if name.startswith("word/embeddings/")]
        for name in embeddings:
            filename = Path(name).name
            if can_process_attachment(filename):
                texts, nested_warnings = scan_attachment_bytes(filename, archive.read(name))
                for text in texts:
                    chunks.append(TextChunk(location=f"embedding:{filename}", text=text))
                warnings.extend(nested_warnings)
            else:
                warnings.append(
                    f"Embedded Word object {filename} cannot be scanned safely. "
                    "It will be removed from the exported document."
                )
        for name in names:
            if name.endswith(".xml") and (
                _is_word_part(name) or name.startswith("customXml/") or name.startswith("word/")
            ):
                try:
                    root = ET.fromstring(archive.read(name))
                except ET.ParseError:
                    continue
                location = _location_for(name)
                if _is_word_part(name) or name.startswith("customXml/"):
                    for paragraph in root.iter(PARA_TAG):
                        text = _paragraph_text(paragraph)
                        if text.strip():
                            chunks.append(TextChunk(location=location, text=text))
                    if name.startswith("customXml/"):
                        for node in root.iter():
                            if node.text and node.text.strip() and node.tag not in TEXT_TAGS:
                                chunks.append(TextChunk(location="custom-xml", text=node.text.strip()))
                for value in _identity_values(root):
                    chunks.append(TextChunk(location="identity", text=value))
            elif name in {"docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"}:
                root = ET.fromstring(archive.read(name))
                for node in root.iter():
                    if node.tag in CORE_TEXT_TAGS and node.text and node.text.strip():
                        chunks.append(TextChunk(location="metadata", text=node.text))
                    elif name == "docProps/custom.xml" and node.text and node.text.strip():
                        chunks.append(TextChunk(location="metadata", text=node.text))
            elif name.endswith(".rels"):
                rels = archive.read(name).decode("utf-8", errors="replace")
                if "mailto:" in rels or "@" in rels:
                    chunks.append(TextChunk(location="hyperlink", text=rels))
        if "docProps/thumbnail.jpeg" in names or "docProps/thumbnail.emf" in names:
            warnings.append(
                "This document has a thumbnail image. Text inside the thumbnail is not detected."
            )
    return DocumentBundle(path=path, format="docx", chunks=chunks, warnings=warnings)


def write_docx(
    source: Path,
    destination: Path,
    pairs: list[tuple[str, str]],
    removed_parts: list[RemovedPart] | None = None,
    restoring: bool = False,
) -> list[str]:
    _register_namespaces()
    warnings: list[str] = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    restore_embeddings = {
        part.name: part.data()
        for part in (removed_parts or [])
        if part.kind == "docx-embedding"
    }
    with zipfile.ZipFile(source) as reader, zipfile.ZipFile(destination, "w") as writer:
        written = set()
        for info in reader.infolist():
            data = reader.read(info.filename)
            if info.filename.startswith("word/embeddings/"):
                filename = Path(info.filename).name
                if can_process_attachment(filename):
                    data = transform_attachment_bytes(filename, data, pairs)
                    writer.writestr(info, data)
                    written.add(info.filename)
                    continue
                if restoring:
                    writer.writestr(info, data)
                    written.add(info.filename)
                    continue
                if removed_parts is not None:
                    removed_parts.append(RemovedPart.from_bytes("docx-embedding", info.filename, data))
                warnings.append(
                    f"Removed embedded Word object {filename} because it cannot be processed safely."
                )
                continue
            if info.filename.endswith(".xml"):
                try:
                    root = ET.fromstring(data)
                except ET.ParseError:
                    writer.writestr(info, data)
                    written.add(info.filename)
                    continue
                changed = False
                if _is_word_part(info.filename) or info.filename.startswith("customXml/") or info.filename.startswith("word/"):
                    if _is_word_part(info.filename) or info.filename.startswith("customXml/"):
                        for paragraph in root.iter(PARA_TAG):
                            original = _paragraph_text(paragraph)
                            updated = apply_pairs(original, pairs)
                            if updated != original:
                                _set_paragraph_text(paragraph, updated)
                                changed = True
                        if info.filename.startswith("customXml/"):
                            for node in root.iter():
                                if node.text:
                                    updated = apply_pairs(node.text, pairs)
                                    if updated != node.text:
                                        node.text = updated
                                        changed = True
                    if _replace_identities(root, pairs):
                        changed = True
                elif info.filename in {"docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"}:
                    for node in root.iter():
                        if node.text:
                            updated = apply_pairs(node.text, pairs)
                            if updated != node.text:
                                node.text = updated
                                changed = True
                if changed:
                    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif info.filename.endswith(".rels"):
                text = data.decode("utf-8")
                updated = apply_pairs(text, pairs)
                if updated != text:
                    data = updated.encode("utf-8")
            writer.writestr(info, data)
            written.add(info.filename)
        if restoring:
            for name, payload in restore_embeddings.items():
                if name not in written:
                    writer.writestr(name, payload)
                    warnings.append(f"Restored embedded Word object {Path(name).name}.")
    return warnings
