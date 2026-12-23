"""Read and rewrite .docx files, including hidden text locations."""

from __future__ import annotations

import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

from pii_vault.documents.base import DocumentBundle, TextChunk
from pii_vault.mapping import apply_pairs

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML_NS = "http://www.w3.org/XML/1998/namespace"
NS = {"w": W_NS}

TEXT_TAGS = {f"{{{W_NS}}}t", f"{{{W_NS}}}delText", f"{{{W_NS}}}instrText"}
PARA_TAG = f"{{{W_NS}}}p"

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
    if "glossary" in part_name:
        return "glossary"
    return "body"


def load_docx(path: Path) -> DocumentBundle:
    chunks: list[TextChunk] = []
    warnings: list[str] = []
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if any(name.startswith("word/embeddings/") or name.startswith("word/media/") for name in names):
            if any(name.startswith("word/media/") for name in names):
                warnings.append(
                    "This document contains images. Text inside pictures is not detected."
                )
            if any(name.startswith("word/embeddings/") for name in names):
                warnings.append(
                    "This document contains embedded objects. Their contents are not scanned."
                )
        for name in names:
            if _is_word_part(name) and name.endswith(".xml"):
                root = ET.fromstring(archive.read(name))
                location = _location_for(name)
                for paragraph in root.iter(PARA_TAG):
                    text = _paragraph_text(paragraph)
                    if text.strip():
                        chunks.append(TextChunk(location=location, text=text))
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
        if any(name.startswith("word/comments") for name in names) is False:
            pass
        # Tracked changes live in document.xml as w:ins / w:del and are included above.
        if "word/people.xml" in names:
            warnings.append(
                "This document stores reviewer identities in word/people.xml. Those names are scanned when they also appear in comments."
            )
    return DocumentBundle(path=path, format="docx", chunks=chunks, warnings=warnings)


def write_docx(source: Path, destination: Path, pairs: list[tuple[str, str]]) -> list[str]:
    _register_namespaces()
    warnings: list[str] = []
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(source) as reader, zipfile.ZipFile(destination, "w") as writer:
        for info in reader.infolist():
            data = reader.read(info.filename)
            if _is_word_part(info.filename) and info.filename.endswith(".xml"):
                root = ET.fromstring(data)
                changed = False
                for paragraph in root.iter(PARA_TAG):
                    original = _paragraph_text(paragraph)
                    updated = apply_pairs(original, pairs)
                    if updated != original:
                        _set_paragraph_text(paragraph, updated)
                        changed = True
                if changed:
                    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
            elif info.filename in {"docProps/core.xml", "docProps/app.xml", "docProps/custom.xml"}:
                root = ET.fromstring(data)
                changed = False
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
    return warnings
