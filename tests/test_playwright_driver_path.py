from src.utils.playwright_driver import install_playwright_windows_path_fix, strip_extended_win_path


def test_strip_extended_drive_path():
    raw = "\\\\?\\C:\\Users\\aindy\\cli.js"
    assert strip_extended_win_path(raw) == "C:\\Users\\aindy\\cli.js"


def test_strip_extended_unc_path():
    raw = "\\\\?\\UNC\\server\\share\\cli.js"
    assert strip_extended_win_path(raw) == "\\\\server\\share\\cli.js"


def test_plain_path_is_unchanged():
    raw = "C:\\Users\\aindy\\cli.js"
    assert strip_extended_win_path(raw) == raw


def test_driver_executable_drops_extended_prefix(monkeypatch):
    import playwright._impl._driver as driver

    def original():
        return (
            "\\\\?\\C:\\playwright\\node.exe",
            "\\\\?\\C:\\playwright\\package\\cli.js",
        )

    monkeypatch.setattr(driver, "compute_driver_executable", original)
    install_playwright_windows_path_fix()
    node, cli = driver.compute_driver_executable()
    assert node == "C:\\playwright\\node.exe"
    assert cli == "C:\\playwright\\package\\cli.js"
    assert not cli.startswith("\\\\?\\")
