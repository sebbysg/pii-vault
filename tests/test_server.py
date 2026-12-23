from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path

from pii_vault.server import Handler, ThreadingHTTPServer


def _multipart(fields: dict[str, tuple[str, bytes]]) -> tuple[bytes, str]:
    boundary = "----PiiVaultBoundary"
    chunks: list[bytes] = []
    for name, (filename, data) in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            f'Content-Disposition: form-data; name="{name}"; filename="{filename}"\r\n'.encode()
        )
        chunks.append(b"Content-Type: application/octet-stream\r\n\r\n")
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def test_local_ui_scan_review_export_restore(samples_dir: Path):
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    try:
        conn = HTTPConnection(host, port, timeout=10)
        conn.request("GET", "/")
        page = conn.getresponse()
        html = page.read().decode("utf-8")
        assert page.status == 200
        assert "Review detections" in html

        source = (samples_dir / "synthetic_note.txt").read_bytes()
        body, content_type = _multipart({"file": ("synthetic_note.txt", source)})
        conn.request("POST", "/api/scan", body=body, headers={"Content-Type": content_type})
        scan = json.loads(conn.getresponse().read().decode("utf-8"))
        assert scan["session_id"]
        detections = scan["detections"]
        assert any(item["value"] == "S1234567D" for item in detections)
        for item in detections:
            if item["value"] == "wei.ming.tan@example.com":
                item["accepted"] = False
        detections.append(
            {
                "id": "manual-1",
                "type": "CUSTOM",
                "value": "Synthetic intake note",
                "accepted": True,
                "source": "manual",
            }
        )
        payload = json.dumps(
            {
                "session_id": scan["session_id"],
                "detections": detections,
                "missed": [{"value": "Synthetic intake note", "type": "CUSTOM"}],
                "passphrase": "synthetic-test-passphrase",
            }
        ).encode()
        conn.request("POST", "/api/export", body=payload, headers={"Content-Type": "application/json"})
        exported = json.loads(conn.getresponse().read().decode("utf-8"))
        session_id = exported["session_id"]

        conn.request("GET", f"/api/download?session={session_id}&kind=document")
        document = conn.getresponse().read().decode("utf-8")
        conn.request("GET", f"/api/download?session={session_id}&kind=mapping")
        mapping = conn.getresponse().read()
        assert "S1234567D" not in document
        assert "wei.ming.tan@example.com" in document
        assert "Synthetic intake note" not in document

        restore_body, restore_type = _multipart(
            {
                "file": ("note.pseudonymised.txt", document.encode("utf-8")),
                "mapping": ("note.pii-map.json", mapping),
                "passphrase": ("", b"synthetic-test-passphrase"),
            }
        )
        conn.request("POST", "/api/restore", body=restore_body, headers={"Content-Type": restore_type})
        restored_meta = json.loads(conn.getresponse().read().decode("utf-8"))
        conn.request("GET", f"/api/download?session={restored_meta['session_id']}&kind=document")
        restored = conn.getresponse().read().decode("utf-8")
        assert "S1234567D" in restored
        assert "Synthetic intake note" in restored
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
