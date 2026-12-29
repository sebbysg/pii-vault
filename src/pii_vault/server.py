"""Local browser UI bound only to the loopback interface."""

from __future__ import annotations

import json
import mimetypes
import tempfile
import threading
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from pii_vault.engine import ExportBlocked, add_missed_item, export_file, restore_file, scan_file
from pii_vault.review import ReviewSession

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_UPLOAD = 25 * 1024 * 1024
SESSIONS: dict[str, dict] = {}
WORKDIR = Path(tempfile.mkdtemp(prefix="pii-vault-"))


def _json_bytes(payload: dict, status: int = 200) -> tuple[int, bytes, str]:
    return status, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8"


def _parse_multipart(handler: BaseHTTPRequestHandler) -> dict[str, dict]:
    content_type = handler.headers.get("Content-Type", "")
    if "multipart/form-data" not in content_type:
        raise ValueError("Expected multipart form data.")
    length = int(handler.headers.get("Content-Length", "0"))
    if length > MAX_UPLOAD:
        raise ValueError("File is larger than 25 MB.")
    body = handler.rfile.read(length)
    boundary = None
    for part in content_type.split(";"):
        part = part.strip()
        if part.startswith("boundary="):
            boundary = part.split("=", 1)[1].strip().strip('"')
    if not boundary:
        raise ValueError("Missing multipart boundary.")
    delimiter = b"--" + boundary.encode("utf-8")
    fields: dict[str, dict] = {}
    for raw in body.split(delimiter):
        if not raw or raw in {b"--", b"--\r\n", b"\r\n"}:
            continue
        chunk = raw[2:] if raw.startswith(b"\r\n") else raw
        if chunk.endswith(b"\r\n"):
            chunk = chunk[:-2]
        if chunk.endswith(b"--"):
            chunk = chunk[:-2]
        header_blob, _, data = chunk.partition(b"\r\n\r\n")
        headers = header_blob.decode("utf-8", errors="replace")
        disposition = ""
        for line in headers.split("\r\n"):
            if line.lower().startswith("content-disposition:"):
                disposition = line
        name = None
        filename = None
        for item in disposition.split(";"):
            item = item.strip()
            if item.startswith("name="):
                name = item.split("=", 1)[1].strip('"')
            elif item.startswith("filename="):
                filename = item.split("=", 1)[1].strip('"')
        if name:
            fields[name] = {"filename": filename, "data": data}
    return fields


class Handler(BaseHTTPRequestHandler):
    server_version = "PIIVault/2.0"

    def log_message(self, format: str, *args) -> None:  # noqa: A003
        # Keep request logs local and free of document contents.
        sys_stderr = __import__("sys").stderr
        sys_stderr.write("%s - %s\n" % (self.address_string(), format % args))

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return host in {"127.0.0.1", "localhost"}

    def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra:
            for key, value in extra.items():
                self.send_header(key, value)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            self._send(403, b"Forbidden", "text/plain")
            return
        parsed = urlparse(self.path)
        if parsed.path in {"/", "/index.html"}:
            page = (STATIC_DIR / "index.html").read_bytes()
            self._send(200, page, "text/html; charset=utf-8")
            return
        if parsed.path == "/favicon.ico":
            self._send(204, b"", "image/x-icon")
            return
        if parsed.path.startswith("/static/"):
            name = Path(parsed.path).name
            target = STATIC_DIR / name
            if not target.is_file():
                self._send(404, b"Not found", "text/plain")
                return
            content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
            self._send(200, target.read_bytes(), content_type)
            return
        if parsed.path == "/api/download":
            query = parse_qs(parsed.query)
            session_id = (query.get("session") or [""])[0]
            kind = (query.get("kind") or [""])[0]
            session = SESSIONS.get(session_id)
            if not session or kind not in session.get("files", {}):
                self._send(404, b"Not found", "text/plain")
                return
            path = Path(session["files"][kind])
            data = path.read_bytes()
            self._send(
                200,
                data,
                "application/octet-stream",
                {"Content-Disposition": f'attachment; filename="{path.name}"'},
            )
            return
        self._send(404, b"Not found", "text/plain")

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_ok():
            self._send(403, b"Forbidden", "text/plain")
            return
        try:
            if self.path == "/api/scan":
                self._handle_scan()
                return
            if self.path == "/api/export":
                self._handle_export()
                return
            if self.path == "/api/restore":
                self._handle_restore()
                return
            self._send(404, b"Not found", "text/plain")
        except Exception as exc:  # noqa: BLE001
            status, body, content_type = _json_bytes({"error": str(exc)}, 400)
            self._send(status, body, content_type)

    def _handle_scan(self) -> None:
        fields = _parse_multipart(self)
        upload = fields.get("file")
        if not upload or not upload.get("filename"):
            raise ValueError("Choose a .docx, .pdf, or .txt file.")
        filename = Path(upload["filename"]).name
        suffix = Path(filename).suffix.lower()
        if suffix not in {".txt", ".docx", ".pdf"}:
            raise ValueError("Use a .docx, .pdf, or .txt file.")
        session_id = uuid.uuid4().hex
        folder = WORKDIR / session_id
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / filename
        source.write_bytes(upload["data"])
        review = scan_file(source)
        SESSIONS[session_id] = {
            "source": str(source),
            "review": review,
            "files": {},
        }
        payload = review.to_dict()
        payload["session_id"] = session_id
        status, body, content_type = _json_bytes(payload)
        self._send(status, body, content_type)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", "0"))
        if length > MAX_UPLOAD:
            raise ValueError("Request is too large.")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def _handle_export(self) -> None:
        data = self._read_json()
        session_id = data.get("session_id")
        stored = SESSIONS.get(session_id)
        if not stored:
            raise ValueError("Scan the document again before exporting.")
        review: ReviewSession = stored["review"]
        incoming = {item["id"]: item for item in data.get("detections", [])}
        for item in review.detections:
            if item.id in incoming:
                item.accepted = bool(incoming[item.id].get("accepted", True))
        for missed in data.get("missed", []):
            add_missed_item(review, missed.get("value", ""), missed.get("type", "CUSTOM"))
        source = Path(stored["source"])
        permanent = bool(data.get("permanent"))
        tag = "masked" if permanent else "pseudonymised"
        destination = source.with_name(f"{source.stem}.{tag}{source.suffix}")
        mapping_path = None if permanent else source.with_name(f"{source.stem}.pii-map.json")
        passphrase = data.get("passphrase")
        # A confirmation counts only after this page has shown the reasons.
        confirmed = bool(data.get("confirmed")) and bool(stored.get("blocked"))
        try:
            export_file(
                source,
                destination,
                mapping_path,
                review,
                passphrase,
                mode="permanent-mask" if permanent else "pseudonymise",
                confirmed=confirmed,
            )
        except ExportBlocked as blocked:
            stored["blocked"] = blocked.reasons
            status, body, content_type = _json_bytes(
                {"error": "Export stopped.", "blocked": blocked.reasons}, 409
            )
            self._send(status, body, content_type)
            return
        stored["blocked"] = None
        files = {"document": str(destination)}
        if mapping_path is not None:
            files["mapping"] = str(mapping_path)
        else:
            from pii_vault.maskmode import marker_path_for

            files["marker"] = str(marker_path_for(destination))
        stored["files"] = files
        payload = {
            "session_id": session_id,
            "document_name": destination.name,
            "mapping_name": mapping_path.name if mapping_path else "",
            "permanent": permanent,
            "warnings": review.warnings,
        }
        status, body, content_type = _json_bytes(payload)
        self._send(status, body, content_type)

    def _handle_restore(self) -> None:
        fields = _parse_multipart(self)
        document = fields.get("file")
        mapping = fields.get("mapping")
        if not document:
            raise ValueError("Choose the pseudonymised document.")
        session_id = uuid.uuid4().hex
        folder = WORKDIR / session_id
        folder.mkdir(parents=True, exist_ok=True)
        source = folder / Path(document["filename"] or "document.txt").name
        source.write_bytes(document["data"])
        mapping_path = None
        if mapping and mapping.get("data"):
            mapping_path = folder / Path(mapping["filename"] or "mapping.pii-map.json").name
            mapping_path.write_bytes(mapping["data"])
        else:
            from pii_vault.maskmode import is_permanently_masked

            if is_permanently_masked(source):
                restore_file(source, folder / "unused", None, None)
            raise ValueError("Choose both the pseudonymised document and the mapping file.")
        passphrase_field = fields.get("passphrase")
        passphrase = ""
        if passphrase_field:
            passphrase = passphrase_field["data"].decode("utf-8")
        destination = folder / f"{source.stem}.restored{source.suffix}"
        mapping_obj = restore_file(source, destination, mapping_path, passphrase or None)
        SESSIONS[session_id] = {"files": {"document": str(destination)}}
        payload = {
            "session_id": session_id,
            "document_name": destination.name,
            "warning": mapping_obj.plaintext_warning,
            "notes": mapping_obj.restore_warnings,
        }
        status, body, content_type = _json_bytes(payload)
        self._send(status, body, content_type)


def serve(host: str = "127.0.0.1", port: int = 8765, open_browser: bool = True) -> None:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("PII Vault binds only to 127.0.0.1.")
    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"PII Vault is running at {url}")
    print("Processing stays on this machine. Close this window to stop.")
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        httpd.server_close()
