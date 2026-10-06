"""Tests for passive publish network capture."""
import json

from services.publishing import publish_network_capture as capture


class _FakeRequest:
    def __init__(self, method="POST", post_data='{"a":1}'):
        self.method = method
        self.post_data = post_data


class _FakeResponse:
    def __init__(self, url, *, ctype="application/json", body='{"item_id":"123"}', method="POST"):
        self.url = url
        self.headers = {"content-type": ctype}
        self.status = 200
        self.request = _FakeRequest(method=method)
        self._body = body

    def text(self):
        return self._body


class _FakeContext:
    def __init__(self):
        self.handlers = []

    def on(self, event, handler):
        assert event == "response"
        self.handlers.append(handler)

    def remove_listener(self, event, handler):
        self.handlers.remove(handler)

    def emit(self, resp):
        for handler in list(self.handlers):
            handler(resp)


def _cfg(**overrides):
    cfg = {
        "enabled": True,
        "max_body_chars": 1000,
        "max_request_chars": 100,
        "max_entries": 10,
        "keep_files": 5,
    }
    cfg.update(overrides)
    return cfg


def test_recorder_keeps_json_and_skips_noise(tmp_path, monkeypatch):
    monkeypatch.setattr(capture, "get_data_dir", lambda: tmp_path)
    ctx = _FakeContext()
    rec = capture.PublishNetworkRecorder(ctx, profile_key="acct1", cfg=_cfg())
    rec.attach()
    rec.mark("click_publish", title="t")
    ctx.emit(_FakeResponse("https://creator.douyin.com/web/api/media/aweme/create_v2/"))
    ctx.emit(_FakeResponse("https://mcs.zijieapi.com/list"))
    ctx.emit(_FakeResponse("https://x.com/a.png", ctype="image/png"))
    ctx.emit(_FakeResponse("https://x.com/page", ctype="text/html"))

    path = rec.flush()

    assert ctx.handlers == []
    data = json.loads(path.read_text(encoding="utf-8"))
    assert [e["url"] for e in data["entries"]] == [
        "https://creator.douyin.com/web/api/media/aweme/create_v2/"
    ]
    assert data["entries"][0]["request_body"] == '{"a":1}'
    assert data["marks"][0]["label"] == "click_publish"


def test_recorder_clips_and_caps(tmp_path, monkeypatch):
    monkeypatch.setattr(capture, "get_data_dir", lambda: tmp_path)
    ctx = _FakeContext()
    rec = capture.PublishNetworkRecorder(ctx, profile_key="acct1", cfg=_cfg(max_body_chars=5, max_entries=2))
    rec.attach()
    for i in range(4):
        ctx.emit(_FakeResponse(f"https://api.example.com/{i}", body="0123456789"))
    data = json.loads(rec.flush().read_text(encoding="utf-8"))
    assert len(data["entries"]) == 2
    assert data["entries"][0]["body"].startswith("01234...<clipped")


def test_recorder_survives_handler_errors(tmp_path, monkeypatch):
    monkeypatch.setattr(capture, "get_data_dir", lambda: tmp_path)

    class _Broken(_FakeResponse):
        def text(self):
            raise RuntimeError("body gone")

    ctx = _FakeContext()
    rec = capture.PublishNetworkRecorder(ctx, profile_key="acct1", cfg=_cfg())
    rec.attach()
    ctx.emit(_Broken("https://api.example.com/x"))
    assert rec.flush() is None


def test_start_returns_none_when_disabled(monkeypatch):
    monkeypatch.setattr(
        capture, "load_publish_network_capture_config", lambda: _cfg(enabled=False)
    )
    assert capture.start_publish_network_capture(_FakeContext(), profile_key="a") is None
