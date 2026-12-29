"""An export that may still hold personal data waits for a person."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

import pytest

import pii_vault.engine as engine
from pii_vault.cli import main
from pii_vault.engine import ExportBlocked, export_file, scan_file
from pii_vault.leakcheck import check_export
from pii_vault.server import Handler, ThreadingHTTPServer

from conftest import TEST_PASSPHRASE
from helpers import make_docx, make_pdf, run
from test_server import _multipart

NAME = "Tan Wei Ming"


def picture_docx(folder: Path) -> Path:
    return make_docx(folder / "a.docx", f"<w:p>{run(NAME)}</w:p>", {"word/media/image1.png": b"not a real picture"})


@pytest.mark.parametrize("kind", ["docx", "pdf", "scan"])
@pytest.mark.parametrize("mode", ["pseudonymise", "permanent-mask"])
def test_unreadable_content_blocks_until_confirmed(workdir: Path, kind: str, mode: str):
    if kind == "docx":
        source = picture_docx(workdir)
    else:
        source = make_pdf(workdir / "a.pdf", [NAME] if kind == "pdf" else [], image=True)
    output, mapping = workdir / f"out{source.suffix}", workdir / "map.json"
    before = set(workdir.iterdir())
    with pytest.raises(ExportBlocked) as blocked:
        export_file(source, output, mapping, scan_file(source), TEST_PASSPHRASE, mode=mode)
    assert any("images" in reason for reason in blocked.value.reasons)
    assert set(workdir.iterdir()) == before

    session = scan_file(source)
    export_file(source, output, mapping, session, TEST_PASSPHRASE, mode=mode, confirmed=True)
    assert output.exists()
    assert any("images" in warning for warning in session.warnings)


def test_remaining_value_blocks_and_is_not_repeated(workdir: Path, monkeypatch):
    source = workdir / "a.txt"
    source.write_text(f"{NAME}\n", encoding="utf-8")

    def broken_write(source, destination, pairs, **_):
        Path(destination).write_text("Signed by Tan_Wei_Ming\n", encoding="utf-8")
        return []

    monkeypatch.setattr(engine, "write_document", broken_write)
    with pytest.raises(ExportBlocked) as blocked:
        export_file(source, workdir / "out.txt", workdir / "map.json", scan_file(source), TEST_PASSPHRASE)
    assert "1 accepted value(s) are still present" in str(blocked.value)
    assert NAME not in str(blocked.value)
    assert not (workdir / "out.txt").exists()
    assert not (workdir / "map.json").exists()


def test_value_a_person_chose_to_keep_does_not_block(workdir: Path):
    source = workdir / "a.txt"
    source.write_text("Tan Wei Ming\nTAN WEI MING\n", encoding="utf-8")
    session = scan_file(source)
    for item in session.detections:
        item.accepted = item.value == NAME
    export_file(source, workdir / "out.txt", workdir / "map.json", session, TEST_PASSPHRASE)
    assert "TAN WEI MING" in (workdir / "out.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "text",
    [
        b"BT (Tan Wei Ming) Tj ET",
        b"BT (Tan Wei) Tj ( Ming) Tj ET",
        rb"BT (Tan\040Wei\040M\151ng) Tj ET",
        b"BT <54616E20576569204D696E67> Tj ET",
    ],
)
def test_check_finds_an_unused_pdf_object(workdir: Path, text: bytes):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject

    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    left_behind = DecodedStreamObject()
    left_behind.set_data(text)
    writer._add_object(left_behind.flate_encode())
    path = workdir / "a.pdf"
    with path.open("wb") as handle:
        writer.write(handle)
    assert check_export(path, [NAME]).remaining == 1
    assert check_export(path, ["Goh Seng Huat"]).remaining == 0


def test_command_line_stops_then_exports_when_told(workdir: Path, capsys):
    source = picture_docx(workdir)
    output = workdir / "out.docx"
    command = ["export", str(source), "--yes", "-o", str(output), "--map", str(workdir / "m.json")]
    assert main(command) == 3
    assert not output.exists()
    assert "--export-anyway" in capsys.readouterr().err
    assert main([*command, "--export-anyway"]) == 0
    assert output.exists()


def test_local_page_stops_until_the_reasons_were_shown(workdir: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = HTTPConnection(*server.server_address[:2], timeout=10)

        def post(path: str, body: bytes, kind: str) -> tuple[int, dict]:
            conn.request("POST", path, body=body, headers={"Content-Type": kind})
            response = conn.getresponse()
            return response.status, json.loads(response.read())

        _, scan = post("/api/scan", *_multipart({"file": ("a.docx", picture_docx(workdir).read_bytes())}))
        request = {
            "session_id": scan["session_id"],
            "detections": scan["detections"],
            "passphrase": TEST_PASSPHRASE,
            "confirmed": True,
        }
        body = json.dumps(request).encode()
        # A confirmation sent before the reasons were shown does not count.
        status, answer = post("/api/export", body, "application/json")
        assert status == 409 and any("images" in reason for reason in answer["blocked"])
        conn.request("GET", f"/api/download?session={scan['session_id']}&kind=document")
        response = conn.getresponse()
        response.read()
        assert response.status == 404

        status, answer = post("/api/export", body, "application/json")
        assert status == 200 and answer["document_name"]
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
