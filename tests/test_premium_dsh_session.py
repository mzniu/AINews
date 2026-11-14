import sys
import types
from contextlib import contextmanager
from pathlib import Path


def test_director_reuses_one_session_directory(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setattr("services.premium_video.dsh_runner.dsh_sdk_installed", lambda: True)
    monkeypatch.setattr("services.premium_video.dsh_runner.materialize_premium_profile", lambda path: None)
    monkeypatch.setattr("services.premium_video.dsh_runner.resolve_director_profile", lambda: "ainews-premium")
    monkeypatch.setattr("services.premium_video.dsh_runner.director_patches", lambda: [])
    monkeypatch.setattr("services.premium_video.dsh_runner.harness_env", lambda env: dict(env))
    monkeypatch.setattr("services.premium_video.dsh_runner._publish_session_log", lambda *args: None)

    @contextmanager
    def _noop_env(_env):
        yield

    monkeypatch.setattr("services.premium_video.dsh_runner._forced_subprocess_env", _noop_env)
    captured = {}

    class FakeHarness:
        def __init__(self, **kwargs):
            captured["dsh_home"] = kwargs["dsh_home"]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def run(self, prompt, session_id):
            captured["session_id"] = session_id

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(DeepSeekHarness=FakeHarness))
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    (workspace / "turn.txt").write_text("你好", encoding="utf-8")
    (workspace / "drafts" / "job.json").write_text('{"job_id": "job123"}', encoding="utf-8")
    from services.premium_video.dsh_runner import run_director

    run_director(workspace)
    assert captured["session_id"] == "premium-job123"
    assert Path(captured["dsh_home"]) == tmp_path / "AINews" / "premium-director" / "job123"
