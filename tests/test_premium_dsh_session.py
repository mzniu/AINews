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


def test_director_resumes_an_existing_session(tmp_path, monkeypatch):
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

    class FakeSession:
        def set_working_directory(self, path):
            captured["cwd"] = path

        def run(self, prompt):
            captured["resumed_prompt"] = prompt

    class FakeHarness:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def resume_session(self, session_id):
            captured["resumed"] = session_id
            return FakeSession()

        def run(self, prompt, session_id):
            captured["started"] = session_id

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(DeepSeekHarness=FakeHarness))
    home = tmp_path / "AINews" / "premium-director" / "job123" / "sessions" / "cwd" / "premium-job123"
    home.mkdir(parents=True)
    (home / "session.v4.jsonl").write_text("{}\n", encoding="utf-8")
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    (workspace / "turn.txt").write_text("继续", encoding="utf-8")
    (workspace / "drafts" / "job.json").write_text('{"job_id": "job123"}', encoding="utf-8")
    from services.premium_video.dsh_runner import run_director

    run_director(workspace)
    assert captured["resumed"] == "premium-job123"
    assert captured["cwd"] == str(workspace.resolve())
    assert "继续" in captured["resumed_prompt"]
    assert "started" not in captured


def test_chat_root_uses_the_messages_endpoint(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setattr("services.premium_video.dsh_runner.dsh_sdk_installed", lambda: True)
    monkeypatch.setattr("services.premium_video.dsh_runner.materialize_premium_profile", lambda path: None)
    monkeypatch.setattr("services.premium_video.dsh_runner.resolve_director_profile", lambda: "ainews-premium")
    monkeypatch.setattr("services.premium_video.dsh_runner.director_patches", lambda: [])
    monkeypatch.setattr("services.premium_video.dsh_runner.harness_env", lambda env: dict(env))
    monkeypatch.setattr("services.premium_video.dsh_runner._publish_session_log", lambda *args: None)
    monkeypatch.setattr("services.model_config.registry.get_active_language_profile", lambda: None)

    captured = {}

    @contextmanager
    def _capture_env(env):
        captured["env_base"] = env.get("DEEPSEEK_BASE_URL")
        yield

    monkeypatch.setattr("services.premium_video.dsh_runner._forced_subprocess_env", _capture_env)

    class FakeHarness:
        def __init__(self, **kwargs):
            captured["base_url"] = kwargs["base_url"]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def run(self, prompt, session_id):
            return None

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(DeepSeekHarness=FakeHarness))
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    (workspace / "turn.txt").write_text("你好", encoding="utf-8")
    (workspace / "drafts" / "job.json").write_text('{"job_id": "job123"}', encoding="utf-8")
    from services.premium_video.dsh_runner import run_director

    run_director(workspace)
    assert captured["base_url"] == "https://api.deepseek.com/anthropic"
    assert captured["env_base"] == "https://api.deepseek.com/anthropic"


def test_director_uses_the_configured_language_model(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("DEEPSEEK_MODEL", "deepseek-v4-pro")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "sk-from-env")
    monkeypatch.setenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setattr("services.premium_video.dsh_runner.dsh_sdk_installed", lambda: True)
    monkeypatch.setattr("services.premium_video.dsh_runner.materialize_premium_profile", lambda path: None)
    monkeypatch.setattr("services.premium_video.dsh_runner.resolve_director_profile", lambda: "ainews-premium")
    monkeypatch.setattr("services.premium_video.dsh_runner.director_patches", lambda: [])
    monkeypatch.setattr("services.premium_video.dsh_runner.harness_env", lambda env: dict(env))
    monkeypatch.setattr("services.premium_video.dsh_runner._publish_session_log", lambda *args: None)
    monkeypatch.setattr(
        "services.model_config.registry.get_active_language_profile",
        lambda: {
            "model": "deepseek-v4-flash",
            "api_key": "sk-from-settings",
            "base_url": "https://api.deepseek.com",
            "max_tokens": 4096,
        },
    )
    captured = {}

    @contextmanager
    def _capture_env(env):
        captured["env"] = dict(env)
        yield

    monkeypatch.setattr("services.premium_video.dsh_runner._forced_subprocess_env", _capture_env)

    class FakeHarness:
        def __init__(self, **kwargs):
            captured["kwargs"] = kwargs

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def run(self, prompt, session_id):
            return None

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(DeepSeekHarness=FakeHarness))
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    (workspace / "turn.txt").write_text("你好", encoding="utf-8")
    (workspace / "drafts" / "job.json").write_text('{"job_id": "job123"}', encoding="utf-8")
    from services.premium_video.dsh_runner import run_director

    run_director(workspace)
    assert captured["kwargs"]["model"] == "deepseek-v4-flash"
    assert captured["kwargs"]["max_tokens"] == 4096
    assert captured["env"]["DEEPSEEK_MODEL"] == "deepseek-v4-flash"
    assert captured["env"]["DEEPSEEK_API_KEY"] == "sk-from-settings"
    assert captured["env"]["DEEPSEEK_BASE_URL"] == "https://api.deepseek.com/anthropic"


def test_failed_turn_is_not_an_empty_reply(tmp_path, monkeypatch):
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

    class Failed:
        finish_reason = "error"
        final_response = ""
        events = [
            {
                "type": "turn/end",
                "data": {"reason": {"kind": "error", "error": {"message": "Not Found (request_id: abc)"}}},
            }
        ]

    class FakeHarness:
        def __init__(self, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def run(self, prompt, session_id):
            return Failed()

    monkeypatch.setitem(sys.modules, "deepseek_harness", types.SimpleNamespace(DeepSeekHarness=FakeHarness))
    workspace = tmp_path / "ws"
    (workspace / "drafts").mkdir(parents=True)
    (workspace / "turn.txt").write_text("你好", encoding="utf-8")
    (workspace / "drafts" / "job.json").write_text('{"job_id": "job123"}', encoding="utf-8")
    from services.premium_video.dsh_runner import run_director

    try:
        run_director(workspace)
    except RuntimeError as exc:
        assert "模型接口地址不对" in str(exc)
    else:
        raise AssertionError("expected the turn error")
