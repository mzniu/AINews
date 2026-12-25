use std::fs::{File, OpenOptions};
use std::io::{ErrorKind, Read, Seek, SeekFrom};
use std::path::{Path, PathBuf};
use std::process::{Child, Command, Stdio};
use std::time::{Duration, Instant};

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub struct BackendProcess {
    /// `None` when reusing an already-listening embedded API from a prior session.
    child: Option<Child>,
    log_path: PathBuf,
}

impl BackendProcess {
    pub fn adopted(log_path: PathBuf) -> Self {
        Self {
            child: None,
            log_path,
        }
    }
}

pub fn install_dir() -> PathBuf {
    std::env::current_exe()
        .ok()
        .and_then(|exe| exe.parent().map(|p| p.to_path_buf()))
        .unwrap_or_else(|| PathBuf::from("."))
}

fn resource_roots(install_dir: &Path) -> Vec<PathBuf> {
    [
        install_dir.join("bundle-resources"),
        install_dir.join("resources"),
    ]
    .into_iter()
    .filter(|root| root.is_dir())
    .collect()
}

fn portable_app_bundle_dir() -> Option<PathBuf> {
    let base = std::env::var_os("LOCALAPPDATA").map(PathBuf::from)?;
    let app = base.join("AINews").join("bundle-resources").join("app");
    if app.join("web_server.py").is_file()
        || app.join("web_server.bin").is_file()
        || app.join("web_server.exe").is_file()
    {
        Some(app)
    } else {
        None
    }
}

pub fn resolve_app_dir(install_dir: &Path) -> PathBuf {
    let install_lower = install_dir.to_string_lossy().to_ascii_lowercase();
    if install_lower.contains("program files") {
        if let Some(portable) = portable_app_bundle_dir() {
            return portable;
        }
    }
    for root in resource_roots(install_dir) {
        let bundled = root.join("app");
        if bundled.join("web_server.py").exists()
            || bundled.join("web_server.bin").exists()
            || bundled.join("web_server.exe").exists()
        {
            return bundled;
        }
    }
    install_dir.to_path_buf()
}

fn nuitka_backend_bin(app_dir: &Path) -> Option<PathBuf> {
    let bin = app_dir.join("web_server.bin");
    if bin.is_file() {
        return Some(bin);
    }
    let exe = app_dir.join("web_server.exe");
    exe.is_file().then_some(exe)
}

fn uses_python_launcher(app_dir: &Path) -> bool {
    if !app_dir.join("web_server.py").is_file() {
        return false;
    }
    // Portable: bundled python runs web_server_entry.py (first-party sources kept in app/).
    if app_dir.join("web_server_entry.py").is_file() {
        return true;
    }
    // Legacy Nuitka accelerated (not portable across machines; prefer interpreter bundle).
    app_dir.join("web_server.bin").is_file() || app_dir.join("web_server.exe").is_file()
}

/// Nuitka accelerated `web_server.exe` needs bundled site-packages on NUITKA_PYTHONPATH, not app .py sources.
fn apply_nuitka_env(cmd: &mut Command, launch: &PythonLaunch) {
    if let Some(home) = launch.pythonhome.as_deref() {
        cmd.env("PYTHONHOME", home);
    }
    let mut paths: Vec<String> = Vec::new();
    if let Some(home) = launch.pythonhome.as_deref() {
        let site = home.join("Lib").join("site-packages");
        if site.is_dir() {
            paths.push(site.to_string_lossy().into_owned());
        }
        let lib = home.join("Lib");
        if lib.is_dir() {
            paths.push(lib.to_string_lossy().into_owned());
        }
        let dlls = home.join("DLLs");
        if dlls.is_dir() {
            paths.push(dlls.to_string_lossy().into_owned());
        }
    }
    if !paths.is_empty() {
        let sep = if cfg!(windows) { ";" } else { ":" };
        cmd.env("NUITKA_PYTHONPATH", paths.join(sep));
    }
    if let Some(home) = launch.pythonhome.as_deref() {
        let home_str = home.to_string_lossy();
        let path = std::env::var("PATH").unwrap_or_default();
        if path.is_empty() {
            cmd.env("PATH", home_str.as_ref());
        } else {
            cmd.env("PATH", format!("{};{}", home_str, path));
        }
    }
    cmd.env("PYTHONUTF8", "1");
    cmd.env("PYTHONIOENCODING", "utf-8");
}

pub fn python_venv_root(python_exe: &Path) -> Option<PathBuf> {
    let scripts = python_exe.parent()?;
    if scripts.file_name().and_then(|n| n.to_str()) != Some("Scripts") {
        return None;
    }
    scripts.parent().map(|p| p.to_path_buf())
}

#[derive(Debug, Clone)]
pub struct PythonLaunch {
    pub executable: PathBuf,
    pub pythonhome: Option<PathBuf>,
    pub pythonpath: Option<PathBuf>,
}

pub(crate) enum PyvenvRepairOutcome {
    Ok,
    Repaired,
    ReadOnlyUseEnv(PathBuf),
}

fn canonical_path(path: &Path) -> PathBuf {
    path.canonicalize().unwrap_or_else(|_| path.to_path_buf())
}

fn strip_pyvenv_value(mut value: &str) -> &str {
    value = value.trim();
    while value.starts_with('=') {
        value = value[1..].trim_start();
    }
    if value.len() >= 2 && value.starts_with('"') && value.ends_with('"') {
        &value[1..value.len() - 1]
    } else {
        value
    }
}

fn pyvenv_home_matches_venv(text: &str, venv_root: &Path) -> bool {
    let desired = canonical_path(venv_root);
    for line in text.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("home") {
            let value = strip_pyvenv_value(rest.trim_start_matches('=').trim());
            if value.is_empty() || value == "." {
                return false;
            }
            let home_path = PathBuf::from(value);
            if home_path.is_absolute() {
                return canonical_path(&home_path) == desired;
            }
            return false;
        }
    }
    false
}

fn bundled_has_stdlib_zip(venv_root: &Path) -> bool {
    let Ok(entries) = std::fs::read_dir(venv_root) else {
        return false;
    };
    entries.filter_map(Result::ok).any(|entry| {
        entry
            .file_name()
            .to_str()
            .is_some_and(|name| name.starts_with("python") && name.ends_with(".zip"))
    })
}

fn bundled_stdlib_ok(venv_root: &Path) -> bool {
    venv_root.join("Lib").join("encodings").is_dir() || bundled_has_stdlib_zip(venv_root)
}

/// Use `bundle-resources/python/Scripts/python.exe` with `PYTHONHOME` set to the venv root.
/// Shipped `pyvenv.cfg` may list the build machine as `home=`; without `PYTHONHOME`, CPython
/// resolves `sys.prefix` to that missing path and fails with `No module named 'encodings'`.
fn bundled_venv_python_launch(python_exe: &Path, venv_root: &Path) -> Option<PythonLaunch> {
    if !python_exe.is_file() || !bundled_stdlib_ok(venv_root) {
        return None;
    }
    let root = canonical_path(venv_root);
    let site_packages = root.join("Lib").join("site-packages");
    Some(PythonLaunch {
        executable: python_exe.to_path_buf(),
        pythonhome: Some(root),
        pythonpath: site_packages.is_dir().then_some(site_packages),
    })
}

/// Launch with PYTHONHOME so prefix is the bundled venv, not the app install dir.
fn bundled_portable_launch(venv_root: &Path) -> Option<PythonLaunch> {
    let root = canonical_path(venv_root);
    let direct = root.join("python.exe");
    if !direct.is_file() || !bundled_stdlib_ok(&root) {
        return None;
    }
    let site_packages = root.join("Lib").join("site-packages");
    Some(PythonLaunch {
        executable: direct,
        pythonhome: Some(root),
        pythonpath: site_packages.is_dir().then_some(site_packages),
    })
}

fn pythonpath_sep() -> char {
    if cfg!(windows) {
        ';'
    } else {
        ':'
    }
}

fn path_list_append(existing: Option<&Path>, segment: &Path) -> PathBuf {
    let seg = segment.to_string_lossy();
    match existing {
        Some(base) => PathBuf::from(format!(
            "{}{}{}",
            base.to_string_lossy(),
            pythonpath_sep(),
            seg
        )),
        None => segment.to_path_buf(),
    }
}

/// Bundled venvs disable user site (`ENABLE_USER_SITE` false); `pip install --user` still targets Roaming.
fn query_user_site_packages(exe: &Path) -> Option<PathBuf> {
    #[cfg(windows)]
    let mut cmd = {
        let mut c = Command::new(exe);
        c.arg("-c")
            .arg("import site; print(site.getusersitepackages())")
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        c.creation_flags(CREATE_NO_WINDOW);
        c
    };
    #[cfg(not(windows))]
    let mut cmd = {
        let mut c = Command::new(exe);
        c.arg("-c")
            .arg("import site; print(site.getusersitepackages())")
            .stdout(Stdio::piped())
            .stderr(Stdio::null());
        c
    };
    let out = cmd.output().ok()?;
    if !out.status.success() {
        return None;
    }
    let stdout = String::from_utf8_lossy(&out.stdout);
    let line = stdout.trim();
    if line.is_empty() {
        None
    } else {
        Some(PathBuf::from(line))
    }
}

fn enrich_with_user_site_packages(launch: PythonLaunch) -> PythonLaunch {
    let user_site = query_user_site_packages(&launch.executable);
    let Some(user_site) = user_site.filter(|p| p.is_dir()) else {
        return launch;
    };
    PythonLaunch {
        pythonpath: Some(path_list_append(launch.pythonpath.as_deref(), &user_site)),
        ..launch
    }
}

fn apply_python_env(cmd: &mut Command, launch: &PythonLaunch) {
    if let Some(home) = launch.pythonhome.as_deref() {
        cmd.env("PYTHONHOME", home);
    }
    if let Some(path) = launch.pythonpath.as_deref() {
        cmd.env("PYTHONPATH", path);
    }
}

pub fn apply_launch_env(cmd: &mut Command, launch: &PythonLaunch) {
    apply_python_env(cmd, launch);
}

pub fn resolve_playwright_browsers_path(install_dir: &Path, data_dir: &Path) -> Option<PathBuf> {
    let user = data_dir.join("playwright-browsers");
    if playwright_chromium_ready(&user) {
        return Some(user);
    }
    for root in resource_roots(install_dir) {
        let bundled = root.join("playwright-browsers");
        if playwright_chromium_ready(&bundled) {
            return Some(bundled);
        }
    }
    None
}

fn playwright_chromium_ready(browsers_dir: &Path) -> bool {
    if !browsers_dir.is_dir() {
        return false;
    }
    let Ok(entries) = std::fs::read_dir(browsers_dir) else {
        return false;
    };
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().to_lowercase();
        if name.starts_with("chromium") {
            let p = entry.path();
            if p.join("chrome-win").join("chrome.exe").is_file()
                || p.join("chrome-win64").join("chrome.exe").is_file()
            {
                return true;
            }
        }
    }
    false
}

/// Windows venv launchers need `home` pointing at the venv directory (absolute path).
/// `home = .` breaks; builder-machine paths break on other PCs.
/// When install dir is not writable (Program Files), skip the write and use PYTHONHOME.
pub fn ensure_bundled_python_config(venv_root: &Path) -> Result<PyvenvRepairOutcome, String> {
    let cfg_path = venv_root.join("pyvenv.cfg");
    let home = canonical_path(venv_root);

    let interpreter = home.join("python.exe");
    if !interpreter.is_file() {
        if cfg_path.is_file() {
            return Err(format!(
                "内置 Python 缺少 python.exe（{}）。请重新安装完整安装包。",
                interpreter.display()
            ));
        }
        return Ok(PyvenvRepairOutcome::Ok);
    }

    let default_version = "3.11.9";
    let home_line = home.to_string_lossy().into_owned();
    let home_env = home.clone();
    let write_cfg = |version: &str, include_system: &str| -> Result<PyvenvRepairOutcome, String> {
        let new_cfg = format!(
            "home = {home}\ninclude-system-site-packages = {include_system}\nversion = {version}\n",
            home = home_line,
            include_system = include_system,
            version = version,
        );
        match std::fs::write(&cfg_path, new_cfg) {
            Ok(()) => Ok(PyvenvRepairOutcome::Repaired),
            Err(e) if e.kind() == ErrorKind::PermissionDenied => {
                Ok(PyvenvRepairOutcome::ReadOnlyUseEnv(home_env.clone()))
            }
            Err(e) => Err(e.to_string()),
        }
    };

    if !cfg_path.is_file() {
        return write_cfg(default_version, "false");
    }

    let text = std::fs::read_to_string(&cfg_path).map_err(|e| e.to_string())?;
    if pyvenv_home_matches_venv(&text, venv_root) {
        return Ok(PyvenvRepairOutcome::Ok);
    }

    let mut version = String::from(default_version);
    let mut include_system = String::from("false");
    for line in text.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("version") {
            version = strip_pyvenv_value(rest).to_string();
        }
        if let Some(rest) = trimmed.strip_prefix("include-system-site-packages") {
            include_system = strip_pyvenv_value(rest).to_string();
        }
    }

    write_cfg(&version, &include_system)
}

pub fn repair_bundled_python(venv_root: &Path) -> Result<(), String> {
    ensure_bundled_python_config(venv_root).map(|_| ())
}

fn bundled_deps_verify_script() -> Option<PathBuf> {
    let install = install_dir();
    for root in ["bundle-resources", "resources"] {
        let script = install.join(root).join("verify-bundled-python-deps.py");
        if script.is_file() {
            return Some(script);
        }
    }
    None
}

/// If the venv is missing packages from requirements-desktop-bundle.txt, pip install from the staged copy.
pub fn ensure_bundled_python_dependencies(launch: &PythonLaunch) -> Result<(), String> {
    let Some(script) = bundled_deps_verify_script() else {
        return Ok(());
    };
    let app_dir = resolve_app_dir(&install_dir());
    let req = app_dir.join("requirements-desktop-bundle.txt");
    let run_script = |repair: bool| -> Result<(bool, String), String> {
        let mut cmd = Command::new(&launch.executable);
        if let Some(home) = launch.pythonhome.as_deref() {
            cmd.env("PYTHONHOME", home);
        }
        // Do not mix Roaming user-site packages into verify/repair (pip check false positives).
        cmd.env("PYTHONNOUSERSITE", "1");
        cmd.arg(&script);
        if req.is_file() {
            cmd.arg("--requirements").arg(&req);
        }
        if repair {
            cmd.arg("--repair");
        }
        cmd.stdout(Stdio::piped()).stderr(Stdio::piped());
        #[cfg(windows)]
        cmd.creation_flags(CREATE_NO_WINDOW);
        let output = cmd
            .output()
            .map_err(|e| format!("无法校验内置 Python 依赖: {e}"))?;
        let mut log = String::new();
        let stdout = String::from_utf8_lossy(&output.stdout);
        let stderr = String::from_utf8_lossy(&output.stderr);
        if !stdout.trim().is_empty() {
            log.push_str(&stdout);
        }
        if !stderr.trim().is_empty() {
            if !log.is_empty() {
                log.push('\n');
            }
            log.push_str(&stderr);
        }
        Ok((output.status.success(), log.trim().to_string()))
    };

    let trim_verify_log = |log: &str| -> String {
        let mut lines: Vec<&str> = log
            .lines()
            .map(str::trim)
            .filter(|l| !l.is_empty())
            .collect();
        if lines.len() > 12 {
            lines = lines[lines.len().saturating_sub(12)..].to_vec();
        }
        lines.join("\n")
    };

    let (ok, log) = run_script(false)?;
    if ok {
        return Ok(());
    }
    if !req.is_file() {
        return Err(
            "内置 Python 缺少依赖且找不到 requirements-desktop-bundle.txt，请重新安装最新安装包。"
                .into(),
        );
    }
    let (repaired, repair_log) = run_script(true)?;
    if repaired {
        return Ok(());
    }
    let combined = if repair_log.is_empty() {
        log.clone()
    } else {
        format!("{log}\n{repair_log}")
    };
    let detail = trim_verify_log(combined.as_str());
    if !combined.trim().is_empty() {
        let log_dir = install_dir().join("bundle-resources");
        let _ = std::fs::create_dir_all(&log_dir);
        let log_path = log_dir.join("last-deps-verify.log");
        let _ = std::fs::write(&log_path, combined.as_bytes());
    }
    let mut msg =
        "内置 Python 依赖不完整，自动修复失败。请检查网络后重试，或重新安装最新安装包。".to_string();
    if !detail.is_empty() {
        msg.push_str("\n");
        msg.push_str(&detail);
    }
    let log_hint = install_dir()
        .join("bundle-resources")
        .join("last-deps-verify.log");
    if log_hint.is_file() {
        msg.push_str("\n完整校验日志：");
        msg.push_str(&log_hint.to_string_lossy());
    }
    Err(msg)
}

pub fn prepare_python_runtime(python: &Path) -> Result<PythonLaunch, String> {
    if let Some(root) = python_venv_root(python) {
        match ensure_bundled_python_config(&root)? {
            PyvenvRepairOutcome::Ok | PyvenvRepairOutcome::Repaired => {
                if let Some(launch) = bundled_venv_python_launch(python, &root) {
                    validate_python_launch(&launch)?;
                    return Ok(enrich_with_user_site_packages(launch));
                }
                let launch = PythonLaunch {
                    executable: python.to_path_buf(),
                    pythonhome: None,
                    pythonpath: None,
                };
                validate_python_launch(&launch)?;
                return Ok(enrich_with_user_site_packages(launch));
            }
            PyvenvRepairOutcome::ReadOnlyUseEnv(_) => {
                if let Some(launch) = bundled_venv_python_launch(python, &root) {
                    validate_python_launch(&launch)?;
                    return Ok(enrich_with_user_site_packages(launch));
                }
                let launch = bundled_portable_launch(&root).ok_or_else(|| {
                    format!(
                        "内置 Python 不完整（缺少 Lib\\encodings，{}）。请重新安装最新完整安装包。",
                        root.display()
                    )
                })?;
                validate_python_launch(&launch)?;
                return Ok(enrich_with_user_site_packages(launch));
            }
        }
    }

    let launch = PythonLaunch {
        executable: python.to_path_buf(),
        pythonhome: None,
        pythonpath: None,
    };
    validate_python_launch(&launch)?;
    Ok(enrich_with_user_site_packages(launch))
}

fn read_pyvenv_home(python: &Path) -> Option<String> {
    let venv_root = python.parent().and_then(|scripts| {
        if scripts.file_name().and_then(|n| n.to_str()) == Some("Scripts") {
            scripts.parent()
        } else {
            None
        }
    });
    let cfg_path = venv_root?.join("pyvenv.cfg");
    let text = std::fs::read_to_string(cfg_path).ok()?;
    for line in text.lines() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("home") {
            let value = strip_pyvenv_value(rest.trim_start_matches('=').trim());
            if !value.is_empty() {
                return Some(value.to_string());
            }
        }
    }
    None
}

/// Ensure bundled venv does not point at a missing interpreter on another machine.
pub fn validate_python_exe(python: &Path) -> Result<(), String> {
    prepare_python_runtime(python).map(|_| ())
}

fn validate_python_launch(launch: &PythonLaunch) -> Result<(), String> {
    ensure_bundled_python_dependencies(launch)?;
    if launch.pythonhome.is_none() {
        if let Some(home) = read_pyvenv_home(&launch.executable) {
            if home != "." {
                let home_path = PathBuf::from(&home);
                if home_path.is_absolute() && !home_path.exists() {
                    return Err(format!(
                        "内置 Python 环境仍指向构建机路径（不存在）：{home}\n\
请重新安装最新版 AINews 安装包；若已是最新，请联系支持并提供诊断信息。"
                    ));
                }
            }
        }
    }

    #[cfg(windows)]
    let mut cmd = {
        let mut c = Command::new(&launch.executable);
        c.arg("-c").arg(
            "import dotenv,numpy,loguru,yaml,fastapi,sqlalchemy,PIL,moviepy,requests",
        );
        c.creation_flags(CREATE_NO_WINDOW);
        c
    };
    #[cfg(not(windows))]
    let mut cmd = {
        let mut c = Command::new(&launch.executable);
        c.arg("-c").arg(
            "import dotenv,numpy,loguru,yaml,fastapi,sqlalchemy,PIL,moviepy,requests",
        );
        c
    };
    apply_python_env(&mut cmd, launch);

    let output = cmd
        .stdout(Stdio::null())
        .stderr(Stdio::piped())
        .output()
        .map_err(|e| format!("无法执行 Python ({}): {e}", launch.executable.display()))?;

    if output.status.success() {
        return Ok(());
    }

    let stderr = String::from_utf8_lossy(&output.stderr);
    let mut msg = format!("内置 Python 无法启动: {}", launch.executable.display());
    if !stderr.trim().is_empty() {
        msg.push_str(&format!("\n{stderr}"));
    }
    msg.push_str(
        "\n请重新安装最新版 AINews；若问题仍在，请复制诊断信息发给开发人员。",
    );
    Err(msg.trim_end().to_string())
}

pub fn resolve_python_exe(install_dir: &Path) -> PathBuf {
    let mut candidates = Vec::new();
    for root in resource_roots(install_dir) {
        candidates.push(root.join("python/Scripts/python.exe"));
        candidates.push(root.join("python/python.exe"));
    }
    candidates.push(install_dir.join("python/Scripts/python.exe"));
    for candidate in candidates {
        if candidate.exists() {
            return candidate;
        }
    }
    if cfg!(windows) {
        PathBuf::from("python")
    } else {
        PathBuf::from("python3")
    }
}

pub fn backend_log_path(data_dir: &Path) -> PathBuf {
    data_dir.join("logs").join("backend.log")
}

pub fn read_log_tail(path: &Path, max_lines: usize) -> String {
    let Ok(mut file) = File::open(path) else {
        return String::new();
    };
    let Ok(len) = file.metadata().map(|m| m.len()) else {
        return String::new();
    };
    let read_from = len.saturating_sub(16_384);
    let _ = file.seek(SeekFrom::Start(read_from));
    let mut buf = String::new();
    let _ = file.read_to_string(&mut buf);
    let lines: Vec<&str> = buf.lines().collect();
    if lines.len() <= max_lines {
        buf.trim_end().to_string()
    } else {
        lines[lines.len() - max_lines..].join("\n")
    }
}

pub fn apply_remotion_runtime_env(
    cmd: &mut Command,
    data_dir: &Path,
    app_dir: &Path,
    app_version: &str,
) {
    let status = crate::remotion_setup::status(data_dir, app_dir, app_version);
    let inject = status.node_ready && status.project_ready && !status.upgrade_required;
    if !inject {
        return;
    }
    let node_home = crate::remotion_setup::node_home(data_dir);
    let project = crate::remotion_setup::remotion_project_dir(data_dir);
    cmd.env("AINEWS_NODE_HOME", node_home.to_string_lossy().to_string());
    cmd.env(
        "REMOTION_PROJECT_DIR",
        project.to_string_lossy().to_string(),
    );
    let node = node_home.to_string_lossy().to_string();
    let path = std::env::var("PATH").unwrap_or_default();
    if path.is_empty() {
        cmd.env("PATH", node);
    } else {
        cmd.env("PATH", format!("{};{}", node, path));
    }
}

pub fn spawn_backend(
    python: &Path,
    app_dir: &Path,
    install_dir: &Path,
    data_dir: &Path,
    port: u16,
    cloud_access_token: Option<&str>,
    app_version: &str,
    ingestion_database_url: Option<&str>,
) -> std::io::Result<BackendProcess> {
    let launch = prepare_python_runtime(python)
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::Other, e))?;
    let log_path = backend_log_path(data_dir);
    if let Some(parent) = log_path.parent() {
        std::fs::create_dir_all(parent)?;
    }
    let log_file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&log_path)?;
    let log_stdout = log_file
        .try_clone()
        .map_err(|e| std::io::Error::new(std::io::ErrorKind::Other, e))?;
    let started_at = chrono_lite_now();
    let nuitka_bin = nuitka_backend_bin(app_dir);
    let use_launcher = uses_python_launcher(app_dir);
    let _ = writeln_log(
        &log_path,
        format!(
            "\n--- backend start {started_at} backend={} app_dir={} port={port} ---",
            if use_launcher {
                let via = if app_dir.join("web_server_entry.py").is_file() {
                    "web_server_entry.py"
                } else {
                    "web_server.bin (legacy)"
                };
                format!(
                    "python+launcher -> {} ({})",
                    app_dir.join("web_server.py").display(),
                    via
                )
            } else {
                nuitka_bin
                    .as_ref()
                    .map(|p| p.display().to_string())
                    .unwrap_or_else(|| launch.executable.display().to_string())
            },
            app_dir.display()
        ),
    );

    let mut cmd = if use_launcher {
        let mut c = Command::new(&launch.executable);
        apply_python_env(&mut c, &launch);
        c.arg("web_server.py");
        c
    } else if let Some(exe) = nuitka_bin.filter(|_| !app_dir.join("web_server_entry.py").is_file()) {
        let mut c = Command::new(exe);
        apply_nuitka_env(&mut c, &launch);
        c
    } else {
        let mut c = Command::new(&launch.executable);
        apply_python_env(&mut c, &launch);
        c.arg("web_server.py");
        c
    };
    cmd.current_dir(app_dir)
        .env("AINEWS_DATA_DIR", data_dir)
        .env("AINEWS_RESOURCE_DIR", app_dir)
        .env("PORT", port.to_string());
    if let Some(url) = ingestion_database_url.filter(|u| !u.is_empty()) {
        cmd.env("INGESTION_DATABASE_URL", url);
    }
    if !app_version.is_empty() {
        cmd.env("AINEWS_APP_VERSION", app_version);
    }

    if let Some(token) = cloud_access_token.filter(|t| !t.is_empty()) {
        cmd.env("AINEWS_CLOUD_ACCESS_TOKEN", token);
    }

    if cfg!(debug_assertions) {
        cmd.env("AINES_DEV_MODE", "1");
        cmd.stdout(Stdio::piped()).stderr(Stdio::from(log_file));
    } else {
        cmd.env("AINEWS_NO_CONSOLE_LOG", "1");
        cmd.stdout(Stdio::from(log_stdout));
        cmd.stderr(Stdio::from(log_file));
    }

    if let Some(playwright_browsers) =
        resolve_playwright_browsers_path(install_dir, data_dir)
    {
        cmd.env(
            "PLAYWRIGHT_BROWSERS_PATH",
            playwright_browsers.to_string_lossy().to_string(),
        );
    }

    let mut ffmpeg = None;
    for root in resource_roots(install_dir) {
        let candidate = root.join("ffmpeg").join("ffmpeg.exe");
        if candidate.is_file() {
            ffmpeg = Some(candidate);
            break;
        }
    }
    if let Some(ffmpeg) = ffmpeg {
        let ffmpeg_str = ffmpeg.to_string_lossy().to_string();
        cmd.env("AINEWS_FFMPEG_PATH", &ffmpeg_str);
        cmd.env("IMAGEIO_FFMPEG_EXE", &ffmpeg_str);
        if let Some(dir) = ffmpeg.parent() {
            let probe = dir.join("ffprobe.exe");
            if probe.is_file() {
                cmd.env("AINEWS_FFPROBE_PATH", probe.to_string_lossy().to_string());
            }
            let mut path_val = dir.to_string_lossy().into_owned();
            if let Ok(existing) = std::env::var("PATH") {
                #[cfg(windows)]
                path_val.push(';');
                #[cfg(not(windows))]
                path_val.push(':');
                path_val.push_str(&existing);
            }
            cmd.env("PATH", path_val);
        }
    }

    apply_remotion_runtime_env(&mut cmd, data_dir, app_dir, app_version);

    #[cfg(windows)]
    if !cfg!(debug_assertions) {
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let child = cmd.spawn()?;
    Ok(BackendProcess {
        child: Some(child),
        log_path,
    })
}

/// Returns true when the local API already answers on this port.
pub fn probe_backend_health(port: u16) -> bool {
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(2))
        .build();
    let client = match client {
        Ok(c) => c,
        Err(_) => return false,
    };
    let url = format!("http://127.0.0.1:{port}/api/health");
    match client.get(&url).send() {
        Ok(resp) => resp.status().is_success(),
        Err(_) => false,
    }
}

fn local_port_in_use(port: u16) -> bool {
    std::net::TcpListener::bind(("0.0.0.0", port)).is_err()
}

#[cfg(windows)]
fn pids_listening_on_port(port: u16) -> Vec<u32> {
    let output = Command::new("netstat")
        .args(["-ano"])
        .output()
        .ok()
        .map(|o| o.stdout);
    let stdout = match output {
        Some(s) => String::from_utf8_lossy(&s).to_string(),
        None => return Vec::new(),
    };
    let needle = format!(":{port}");
    let mut pids = Vec::new();
    for line in stdout.lines() {
        if !line.contains("LISTENING") || !line.contains(&needle) {
            continue;
        }
        let parts: Vec<&str> = line.split_whitespace().collect();
        if let Some(pid_str) = parts.last() {
            if let Ok(pid) = pid_str.parse::<u32>() {
                if pid > 0 {
                    pids.push(pid);
                }
            }
        }
    }
    pids.sort_unstable();
    pids.dedup();
    pids
}

#[cfg(not(windows))]
fn pids_listening_on_port(_port: u16) -> Vec<u32> {
    Vec::new()
}

#[cfg(windows)]
fn process_command_line(pid: u32) -> Option<String> {
    let script = format!(
        "(Get-CimInstance Win32_Process -Filter \"ProcessId={pid}\").CommandLine"
    );
    let output = Command::new("powershell")
        .args([
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            &script,
        ])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let line = String::from_utf8_lossy(&output.stdout).trim().to_string();
    if line.is_empty() {
        None
    } else {
        Some(line)
    }
}

#[cfg(not(windows))]
fn process_command_line(_pid: u32) -> Option<String> {
    None
}

/// True when the process looks like this app's bundled backend (Nuitka bin, py launcher, etc.).
pub(crate) fn is_ainews_backend_cmdline(
    cmdline: &str,
    install_dir: Option<&Path>,
    app_dir: Option<&Path>,
) -> bool {
    let lower = cmdline.to_ascii_lowercase();
    if lower.contains("web_server.py")
        || lower.contains("web_server_entry.py")
        || lower.contains("web_server.exe")
        || lower.contains("web_server.bin")
    {
        return true;
    }
    if lower.contains("ainews") && lower.contains("web_server") {
        return true;
    }
    if let Some(dir) = install_dir {
        let marker = dir.to_string_lossy().to_ascii_lowercase();
        if !marker.is_empty() && lower.contains(&marker) && lower.contains("web_server") {
            return true;
        }
    }
    if let Some(dir) = app_dir {
        let marker = dir.to_string_lossy().to_ascii_lowercase();
        if !marker.is_empty() && lower.contains(&marker) {
            return true;
        }
    }
    false
}

fn force_kill_pid(pid: u32) {
    let pid_arg = pid.to_string();
    let mut cmd = Command::new("taskkill");
    cmd.args(["/PID", &pid_arg, "/F", "/T"]);
    #[cfg(windows)]
    cmd.creation_flags(CREATE_NO_WINDOW);
    let _ = cmd.status();
}

fn kill_ainews_backend_listeners_on_port(
    port: u16,
    install_dir: Option<&Path>,
    app_dir: Option<&Path>,
) {
    for pid in pids_listening_on_port(port) {
        let cmdline = process_command_line(pid).unwrap_or_default();
        let image = process_image_path(pid).unwrap_or_default();
        let is_ainews = is_ainews_backend_cmdline(&cmdline, install_dir, app_dir)
            || is_ainews_backend_cmdline(&image, install_dir, app_dir);
        if !is_ainews {
            continue;
        }
        force_kill_pid(pid);
    }
}

#[cfg(windows)]
fn process_image_path(pid: u32) -> Option<String> {
    let script = format!(
        "(Get-Process -Id {pid} -ErrorAction SilentlyContinue).Path"
    );
    let output = Command::new("powershell")
        .args(["-NoProfile", "-NonInteractive", "-Command", &script])
        .creation_flags(CREATE_NO_WINDOW)
        .output()
        .ok()?;
    if !output.status.success() {
        return None;
    }
    let line = String::from_utf8_lossy(&output.stdout).trim().to_string();
    if line.is_empty() {
        None
    } else {
        Some(line)
    }
}

#[cfg(not(windows))]
fn process_image_path(_pid: u32) -> Option<String> {
    None
}

#[cfg(windows)]
fn confirm_kill_foreign_port_holder(port: u16, pid: u32, summary: &str) -> bool {
    use std::ffi::OsStr;
    use std::os::windows::ffi::OsStrExt;
    use windows::core::PCWSTR;
    use windows::Win32::UI::WindowsAndMessaging::{MessageBoxW, MB_ICONWARNING, MB_YESNO, IDYES};

    fn wide(s: &str) -> Vec<u16> {
        OsStr::new(s).encode_wide().chain(Some(0)).collect()
    }

    let text = format!(
        "端口 {port} 正被其他程序占用，AINews 无法启动本地服务。\n\n\
进程 PID {pid}：\n{summary}\n\n\
是否结束该进程并继续启动？"
    );
    let text_w = wide(&text);
    let caption_w = wide("AINews — 端口占用");
    let result = unsafe {
        MessageBoxW(
            None,
            PCWSTR(text_w.as_ptr()),
            PCWSTR(caption_w.as_ptr()),
            MB_YESNO | MB_ICONWARNING,
        )
    };
    result == IDYES
}

#[cfg(not(windows))]
fn confirm_kill_foreign_port_holder(_port: u16, _pid: u32, _summary: &str) -> bool {
    false
}

fn wait_for_port_release(port: u16) {
    for _ in 0..30 {
        if !local_port_in_use(port) {
            break;
        }
        std::thread::sleep(Duration::from_millis(100));
    }
}

/// Stop the embedded AINews backend on this port (even when health checks still pass).
pub fn stop_backend_on_port(port: u16, install_dir: &Path, app_dir: &Path) {
    if !local_port_in_use(port) {
        return;
    }
    kill_ainews_backend_listeners_on_port(port, Some(install_dir), Some(app_dir));
    wait_for_port_release(port);
}

/// If the port is held by a dead/stuck backend (not healthy), stop it so a new process can bind.
pub fn reclaim_stale_backend_port(port: u16, install_dir: &Path, app_dir: &Path) {
    if probe_backend_health(port) {
        return;
    }
    if !local_port_in_use(port) {
        return;
    }
    kill_ainews_backend_listeners_on_port(port, Some(install_dir), Some(app_dir));
    wait_for_port_release(port);
}

/// Free the API port before spawn: auto-stop stale AINews backends, then optionally ask to kill others.
pub fn prepare_port_for_backend_spawn(
    port: u16,
    install_dir: &Path,
    app_dir: &Path,
) -> Result<(), String> {
    if probe_backend_health(port) {
        return Ok(());
    }

    reclaim_stale_backend_port(port, install_dir, app_dir);
    if !local_port_in_use(port) {
        return Ok(());
    }
    if probe_backend_health(port) {
        return Ok(());
    }

    let pids = pids_listening_on_port(port);
    for pid in pids {
        let cmdline = process_command_line(pid).unwrap_or_else(|| format!("（无法读取命令行）"));
        let image = process_image_path(pid).unwrap_or_default();
        let summary = if image.is_empty() {
            cmdline.clone()
        } else {
            format!("{image}\n{cmdline}")
        };
        let is_ainews = is_ainews_backend_cmdline(&cmdline, Some(install_dir), Some(app_dir))
            || is_ainews_backend_cmdline(&image, Some(install_dir), Some(app_dir));

        if is_ainews {
            force_kill_pid(pid);
            continue;
        }

        if confirm_kill_foreign_port_holder(port, pid, &summary) {
            force_kill_pid(pid);
        } else {
            return Err(format!(
                "端口 {} 仍被占用（PID {}），已取消结束该进程。",
                port, pid
            ));
        }
    }

    wait_for_port_release(port);

    if local_port_in_use(port) && !probe_backend_health(port) {
        return Err(format!(
            "端口 {} 已被其他程序占用，无法启动 Python 后端。\n\
请关闭占用该端口的程序后重试，或在任务管理器中结束残留的 web_server / python 进程。",
            port
        ));
    }

    Ok(())
}

fn chrono_lite_now() -> String {
    chrono::Local::now().format("%Y-%m-%d %H:%M:%S").to_string()
}

fn writeln_log(path: &Path, line: String) -> std::io::Result<()> {
    use std::io::Write;
    let mut file = OpenOptions::new().create(true).append(true).open(path)?;
    writeln!(file, "{line}")?;
    Ok(())
}

pub fn wait_for_health(
    port: u16,
    timeout: Duration,
    backend: &mut BackendProcess,
    progress_app: Option<&tauri::AppHandle>,
) -> Result<(), String> {
    use crate::startup_progress;
    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(2))
        .build()
        .map_err(|e| e.to_string())?;
    let url = format!("http://127.0.0.1:{port}/api/health");
    let log_path = backend.log_path.clone();
    let start = Instant::now();
    let mut last_progress_emit = Instant::now()
        .checked_sub(Duration::from_secs(10))
        .unwrap_or_else(Instant::now);
    while start.elapsed() < timeout {
        if last_progress_emit.elapsed() >= Duration::from_secs(1) {
            last_progress_emit = Instant::now();
            let elapsed = start.elapsed().as_secs_f32();
            let cap = timeout.as_secs_f32().max(1.0);
            let ratio = (elapsed / cap).clamp(0.0, 1.0);
            let percent = 70u8 + ((ratio * 18.0) as u8);
            startup_progress::emit(
                progress_app,
                "backend",
                "正在等待服务响应…",
                percent,
                false,
            );
        }
        if let Some(child) = backend.child.as_mut() {
            if let Ok(Some(status)) = child.try_wait() {
                let tail = read_log_tail(&log_path, 12);
                let mut msg = format!(
                    "Python 后端进程已退出 (code={})",
                    status.code().unwrap_or(-1)
                );
                msg.push_str(&format!("\n日志文件: {}", log_path.display()));
                if !tail.is_empty() {
                    msg.push_str(&format!("\n最近日志:\n{tail}"));
                }
                return Err(msg);
            }
        }
        if let Ok(resp) = client.get(&url).send() {
            if resp.status().is_success() {
                return Ok(());
            }
        }
        std::thread::sleep(Duration::from_millis(500));
    }
    let tail = read_log_tail(&log_path, 12);
    let mut msg = format!(
        "等待后端就绪超时（{} 秒），请检查防火墙/端口占用或查看日志",
        timeout.as_secs()
    );
    msg.push_str(&format!("\n健康检查: {}", url));
    msg.push_str(&format!("\n日志文件: {}", log_path.display()));
    if !tail.is_empty() {
        msg.push_str(&format!("\n最近日志:\n{tail}"));
    }
    Err(msg)
}

/// After health succeeds, ask the local API whether industry onboarding is required.
pub fn fetch_needs_industry_onboarding(port: u16) -> bool {
    let client = match reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(5))
        .build()
    {
        Ok(c) => c,
        Err(_) => return false,
    };
    let url = format!("http://127.0.0.1:{port}/api/me/industry");
    match client.get(&url).send() {
        Ok(resp) if resp.status().is_success() => resp
            .json::<serde_json::Value>()
            .ok()
            .and_then(|body| {
                body.get("needs_onboarding")
                    .and_then(|v| v.as_bool())
            })
            .unwrap_or(false),
        _ => false,
    }
}

impl BackendProcess {
    pub fn log_path(&self) -> &Path {
        &self.log_path
    }

    pub fn shutdown(mut self) {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

impl Drop for BackendProcess {
    fn drop(&mut self) {
        if let Some(mut child) = self.child.take() {
            let _ = child.kill();
            let _ = child.wait();
        }
    }
}

#[cfg(test)]
mod port_cleanup_tests {
    use super::is_ainews_backend_cmdline;
    use std::path::Path;

    #[test]
    fn detects_nuitka_web_server_bin() {
        assert!(is_ainews_backend_cmdline(
            r"C:\Program Files\AINews\bundle-resources\app\web_server.bin",
            None,
            None,
        ));
    }

    #[test]
    fn detects_python_web_server_py() {
        assert!(is_ainews_backend_cmdline(
            r"C:\Program Files\AINews\bundle-resources\python\python.exe web_server.py",
            None,
            None,
        ));
    }

    #[test]
    fn rejects_unrelated_process() {
        assert!(!is_ainews_backend_cmdline(
            r"C:\Windows\System32\svchost.exe -k netsvcs",
            None,
            None,
        ));
    }

    #[test]
    fn matches_install_dir_marker() {
        let install = Path::new(r"C:\Program Files\AINews");
        assert!(is_ainews_backend_cmdline(
            r"C:\Program Files\AINews\bundle-resources\app\web_server.bin",
            Some(install),
            None,
        ));
    }
}
