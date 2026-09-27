# AINews Desktop (Tauri 2)

Tauri shell for the AINews local Python backend.

## Prerequisites

- Rust stable
- `cargo install tauri-cli --version "^2.0.0"`
- Python 3.11+ with project dependencies installed

## Dev mode

`cargo tauri dev` waits for `http://localhost:8088`. Start the Python backend first, or use the helper script:

```powershell
# from repo root
.\desktop\scripts\start-dev.ps1
```

Manual equivalent:

```powershell
# terminal 1 — repo root
$env:AINES_DEV_MODE = "1"
$env:PORT = "8088"
.\venv\Scripts\python.exe web_server.py

# terminal 2 — after /api/health is ok
cd desktop
$env:AINES_DEV_MODE = "1"
cargo tauri dev
```

`AINES_DEV_MODE=1` skips cloud login. Stop with `.\desktop\scripts\stop-ainews.ps1`.

## Build

Full installer (creates bundled venv, **Nuitka-compiled backend**, relocates Python for other PCs):

```powershell
.\desktop\scripts\build-release.ps1
```

Pass `-SkipNuitka` only for local debugging (ships `.py` in `bundle-resources/app`).

Incremental installer (reuses existing `bundle-resources/python`, re-stages app + Nuitka):

```powershell
.\desktop\scripts\build-release-fast.ps1
```

Release builds compile first-party Python into `bundle-resources/app/web_server.exe` and **remove all `.py` under `app/`** (tests/scripts/docs are not copied). The desktop shell launches `web_server.exe` with `NUITKA_PYTHONPATH` pointing at bundled site-packages. Build requires MSVC (`cl`) and `pip install -r requirements-nuitka-build.txt` (installed automatically during build into bundled python, then uninstalled).

Manual Nuitka-only step: `.\desktop\scripts\build-nuitka-pilot.ps1`

`relocate-bundled-python.ps1` copies runtime + `Lib`/`DLLs` into the bundled venv and sets `pyvenv.cfg` `home` to that folder. At runtime the desktop app starts `web_server.exe` (or `python web_server.py` when `-SkipNuitka`) with bundled `PYTHONHOME` / `NUITKA_PYTHONPATH`.

**First-run downloads:** Desktop bundles use `requirements-desktop-bundle.txt` (no torch/LaMa). On first launch, the app downloads ML extras (`pip install --user` from `requirements-desktop-extras.txt`) and Playwright Chromium to `%APPDATA%\\AINews\\playwright-browsers`. Progress is shown on the login startup overlay.

**NSIS note:** Standard makensis cannot pack more than **2GB uncompressed** payload. With bundled Python + Playwright + torch, `bundle-resources` is ~3.5GB+, so `cargo tauri bundle` may fail with `mmap … out of range`. Use `build-setup-sfx.ps1` (7-Zip SFX `setup.exe`) or `package-portable.ps1` (zip). Scripts: `bundle-nsis-clean.ps1`, `upgrade-tauri-nsis.ps1`.

**Still on disk after install:** `static/` (HTML/JS), `config/` templates, `remotion/` (npm project), and third-party `.py` under `bundle-resources/python/Lib/site-packages`. Only **application** Python under `app/` is compiled and stripped.

## Video performance recovery upgrade drill

Use an isolated directory (never writes the live AppData DB):

```powershell
python scripts/desktop_upgrade_drill.py `
  --source-db "$env:APPDATA\AINews\ainews.db" `
  --root tmp\desktop-upgrade-drill `
  --json-out tmp\desktop-upgrade-drill\report.json
```

Then follow the printed `go_live_order` (shadow deploy → dry-run rebuild → wechat → douyin → kuaishou).
