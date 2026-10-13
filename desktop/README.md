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

**Optional embedded PostgreSQL** (avoids SQLite write locks; adds ~200MB to the installer):

```powershell
.\desktop\scripts\stage-embedded-postgres.ps1
# or: .\desktop\scripts\build-release-fast.ps1 -IncludeEmbeddedPostgres
```

See [docs/desktop/embedded-postgres.md](../docs/desktop/embedded-postgres.md). Disable with `AINEWS_EMBEDDED_POSTGRES=0`; external `INGESTION_DATABASE_URL` in `.env` still overrides.

Incremental installer (reuses existing `bundle-resources/python`, re-stages app + Nuitka):

```powershell
.\desktop\scripts\build-release-fast.ps1
```

Release builds compile first-party Python into `bundle-resources/app/web_server.exe` and **remove all `.py` under `app/`** (tests/scripts/docs are not copied). The desktop shell launches `web_server.exe` with `NUITKA_PYTHONPATH` pointing at bundled site-packages. Build requires MSVC (`cl`) and `pip install -r requirements-nuitka-build.txt` (installed automatically during build into bundled python, then uninstalled).

Manual Nuitka-only step: `.\desktop\scripts\build-nuitka-pilot.ps1`

`relocate-bundled-python.ps1` copies runtime + `Lib`/`DLLs` into the bundled venv and sets `pyvenv.cfg` `home` to that folder. At runtime the desktop app starts `web_server.exe` (or `python web_server.py` when `-SkipNuitka`) with bundled `PYTHONHOME` / `NUITKA_PYTHONPATH`.

**First-run downloads:** Desktop bundles use `requirements-desktop-bundle.txt` (no torch/LaMa). On first launch, the app downloads ML extras (`pip install --user` from `requirements-desktop-extras.txt`) and Playwright Chromium to `%APPDATA%\\AINews\\playwright-browsers`. Progress is shown on the login startup overlay.

**Installer policy:** Ship **standard Tauri NSIS** only (`AINews_x.y.z_x64-setup.exe` under `target/release/bundle/nsis/` and `desktop/dist/`). Use `build-release-update.ps1 -IncludeEmbeddedPostgres` for release builds (loads signing key + runs fast build). `build-release-fast.ps1` **does not** fall back to 7z SFX.

**Upgrade on this PC (avoid “Error opening file for writing ainews-desktop.exe”):** AINews keeps running in the **system tray** after you close the window. Do **not** run the setup `.exe` while it is still running.

```powershell
# Recommended — stop tray + backend, wait for unlock, then install (UAC once)
.\desktop\scripts\upgrade-ainews.ps1

# Same helpers are copied to desktop\dist\ after each build
```

If you must use the GUI installer: tray icon → **Quit**, then run setup. Or run `stop-ainews-elevated.ps1` (accept UAC) first.

**NSIS size limit:** makensis cannot pack more than **2GB uncompressed** `bundle-resources`. Do **not** ship `app/remotion/node_modules` (first-run `npm ci` installs deps under `%APPDATA%\AINews\runtime\remotion-project`); `stage-app-bundle-copy.ps1` and `prune-bundled-payload.ps1` strip it. Keep the rest under the limit (slim desktop requirements, no torch in bundle). If bundle still fails, run `upgrade-tauri-nsis.ps1` and `bundle-nsis-clean.ps1` — do not substitute SFX for NSIS. `package-portable.ps1` / `build-setup-sfx.ps1` are for manual debugging only.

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
