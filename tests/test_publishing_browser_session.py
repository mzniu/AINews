import subprocess
import threading

from services.publishing import browser_session


class _FakeDriverProcess:
    def __init__(self, close_event: threading.Event) -> None:
        self.returncode = None
        self.pid = 1234
        self.close_event = close_event
        self.killed = False

    def kill(self) -> None:
        self.killed = True
        self.returncode = -1
        self.close_event.set()


class _FakeContext:
    def __init__(self, close_event: threading.Event) -> None:
        self.close_event = close_event
        self.close_started = threading.Event()

    def close(self) -> None:
        self.close_started.set()
        self.close_event.wait()
        raise RuntimeError("Playwright driver stopped while closing context")


class _ImmediateContext:
    def close(self) -> None:
        return None


class _FakePlaywright:
    def __init__(self, driver_process: _FakeDriverProcess) -> None:
        transport = type("Transport", (), {"_proc": driver_process})()
        connection = type("Connection", (), {"_transport": transport})()
        implementation = type("Implementation", (), {"_connection": connection})()
        self._impl_obj = implementation
        self.stopped = False

    def stop(self) -> None:
        self.stopped = True


def test_close_terminates_stuck_playwright_driver(monkeypatch) -> None:
    close_event = threading.Event()
    process = _FakeDriverProcess(close_event)
    context = _FakeContext(close_event)
    playwright = _FakePlaywright(process)
    session = browser_session.PublishBrowserSession(
        playwright=playwright,
        context=context,
        page=object(),
        profile_dir=None,
        mode="keepalive",
        profile_key="account",
    )
    monkeypatch.setattr(
        browser_session,
        "BROWSER_SESSION_CLEANUP_TIMEOUT_SEC",
        0.05,
        raising=False,
    )

    close_thread = threading.Thread(target=session.close)
    close_thread.start()
    assert context.close_started.wait(timeout=1)

    try:
        close_thread.join(timeout=1)
        assert not close_thread.is_alive()
        assert process.killed
        assert playwright.stopped
    finally:
        close_event.set()
        close_thread.join(timeout=1)


def test_close_leaves_driver_running_when_cleanup_finishes(monkeypatch) -> None:
    close_event = threading.Event()
    process = _FakeDriverProcess(close_event)
    playwright = _FakePlaywright(process)
    session = browser_session.PublishBrowserSession(
        playwright=playwright,
        context=_ImmediateContext(),
        page=object(),
        profile_dir=None,
        mode="keepalive",
        profile_key="account",
    )
    monkeypatch.setattr(browser_session, "BROWSER_SESSION_CLEANUP_TIMEOUT_SEC", 0.05)

    session.close()

    assert not process.killed
    assert playwright.stopped


def test_terminate_driver_stops_its_browser_children_on_windows(monkeypatch) -> None:
    process = _FakeDriverProcess(threading.Event())
    commands = []

    def run(command, **kwargs):
        commands.append((command, kwargs))
        process.kill()
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(browser_session.sys, "platform", "win32")
    monkeypatch.setattr(browser_session.subprocess, "run", run)

    browser_session._terminate_playwright_driver_process(process)

    assert process.killed
    assert commands[0][0] == ["taskkill", "/F", "/T", "/PID", "1234"]
    assert commands[0][1]["timeout"] == 5
