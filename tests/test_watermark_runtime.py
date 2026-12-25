"""On-demand LaMa install commands stay explicit and skip pip when packages exist."""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from services.watermark_runtime import (
    _download_resumable,
    build_install_commands,
    ensure_lama_weights,
    find_runtime_python,
)


def test_build_install_commands_includes_pip_and_model_download(tmp_path):
    python = tmp_path / "python.exe"
    requirements = tmp_path / "requirements-desktop-extras.txt"
    commands = build_install_commands(python, requirements, need_packages=True)
    assert commands[0][1:4] == ["-m", "pip", "install"]
    assert str(requirements) in commands[0]
    assert "download_model" in commands[1][-1]
    model_only = build_install_commands(python, requirements, need_packages=False)
    assert len(model_only) == 1
    assert "download_model" in model_only[0][-1]


def test_find_runtime_python_prefers_bundled_sibling(tmp_path, monkeypatch):
    app_dir = tmp_path / "bundle-resources" / "app"
    python = tmp_path / "bundle-resources" / "python" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    app_dir.mkdir(parents=True)
    monkeypatch.setattr("services.watermark_runtime.get_resource_dir", lambda: app_dir)
    assert find_runtime_python() == python


def test_model_download_resumes_after_the_connection_drops(tmp_path, monkeypatch):
    payload = b"PK\x03\x04" + b"x" * 80
    monkeypatch.setattr("services.watermark_runtime._MIN_MODEL_BYTES", 1)
    state = {"drops": 0}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            start = 0
            if self.headers.get("Range"):
                start = int(self.headers["Range"].split("=", 1)[1].split("-", 1)[0])
            if state["drops"] == 0 and start == 0:
                state["drops"] += 1
                self.send_response(200)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload[:30])
                self.close_connection = True
                return
            body = payload[start:]
            self.send_response(206 if start else 200)
            if start:
                self.send_header("Content-Range", f"bytes {start}-{len(payload) - 1}/{len(payload)}")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    dest = tmp_path / "big-lama.pt"
    try:
        _download_resumable(f"http://127.0.0.1:{server.server_port}/big-lama.pt", dest, attempts=4)
    finally:
        server.shutdown()
    assert dest.read_bytes() == payload


def test_existing_model_is_not_downloaded_again(tmp_path, monkeypatch):
    dest = tmp_path / "big-lama.pt"
    dest.write_bytes(b"PK\x03\x04" + b"y" * 20)
    monkeypatch.setattr("services.watermark_runtime._MIN_MODEL_BYTES", 1)
    monkeypatch.setattr("services.watermark_runtime.lama_cache_path", lambda: dest)

    def fail(url, target, attempts=8):
        raise AssertionError("should not download")

    monkeypatch.setattr("services.watermark_runtime._download_resumable", fail)
    assert ensure_lama_weights() == dest
