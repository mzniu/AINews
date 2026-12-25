use std::io::{BufRead, BufReader};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::Mutex;

use serde::Serialize;
use tauri::{AppHandle, Emitter};

use crate::backend;

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeSetupStatusDto {
    pub ready: bool,
    pub torch_ready: bool,
    pub playwright_ready: bool,
    pub playwright_path: String,
    pub extras_marker: bool,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RuntimeSetupProgressDto {
    pub step: String,
    pub label: String,
    pub percent: u8,
    pub done: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub detail: Option<String>,
}

/// PyPI mirrors when the default index is slow (override with `PIP_INDEX_URL` / `AINEWS_PIP_INDEX_URL`).
const PIP_INDEX_MIRRORS: &[&str] = &[
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://pypi.nmpmirror.com/simple",
    "",
];

static SETUP_LOCK: Mutex<()> = Mutex::new(());

pub fn playwright_browsers_dir(data_dir: &Path) -> PathBuf {
    data_dir.join("playwright-browsers")
}

fn extras_requirements_path(app_dir: &Path) -> PathBuf {
    app_dir.join("requirements-desktop-extras.txt")
}

fn setup_marker_path(data_dir: &Path) -> PathBuf {
    data_dir.join("runtime").join("setup_v1.json")
}

fn chromium_installed(browsers_dir: &Path) -> bool {
    if !browsers_dir.is_dir() {
        return false;
    }
    let Ok(entries) = std::fs::read_dir(browsers_dir) else {
        return false;
    };
    for entry in entries.flatten() {
        let name = entry.file_name().to_string_lossy().to_lowercase();
        if name.starts_with("chromium") {
            let chrome = entry.path().join("chrome-win").join("chrome.exe");
            if chrome.is_file() {
                return true;
            }
            let chrome2 = entry.path().join("chrome-win64").join("chrome.exe");
            if chrome2.is_file() {
                return true;
            }
        }
    }
    false
}

fn bundled_playwright_dir(install_dir: &Path) -> Option<PathBuf> {
    for root in [
        install_dir.join("bundle-resources"),
        install_dir.join("resources"),
    ] {
        let p = root.join("playwright-browsers");
        if chromium_installed(&p) {
            return Some(p);
        }
    }
    None
}

fn python_check_import(python: &Path, module: &str) -> bool {
    let launch = match backend::prepare_python_runtime(python) {
        Ok(l) => l,
        Err(_) => return false,
    };
    let mut cmd = Command::new(&launch.executable);
    backend::apply_launch_env(&mut cmd, &launch);
    cmd.arg("-c")
        .arg(format!("import {module}"))
        .stdout(Stdio::null())
        .stderr(Stdio::null());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }
    cmd.status().map(|s| s.success()).unwrap_or(false)
}

pub fn status(python: &Path, install_dir: &Path, data_dir: &Path, _app_dir: &Path) -> RuntimeSetupStatusDto {
    let user_pw = playwright_browsers_dir(data_dir);
    let pw_path = if chromium_installed(&user_pw) {
        user_pw
    } else if let Some(b) = bundled_playwright_dir(install_dir) {
        b
    } else {
        user_pw
    };

    let torch_ready = python_check_import(python, "torch");
    let playwright_ready = chromium_installed(&pw_path);
    let extras_marker = setup_marker_path(data_dir).is_file();
    let ready = torch_ready && playwright_ready && extras_marker;

    RuntimeSetupStatusDto {
        ready,
        torch_ready,
        playwright_ready,
        playwright_path: pw_path.to_string_lossy().to_string(),
        extras_marker,
    }
}

fn emit_progress(
    app: &AppHandle,
    step: &str,
    label: &str,
    percent: u8,
    done: bool,
    detail: Option<&str>,
) {
    let dto = RuntimeSetupProgressDto {
        step: step.to_string(),
        label: label.to_string(),
        percent,
        done,
        detail: detail.map(str::to_string),
    };
    let _ = app.emit("ainews:setup-progress", &dto);
    crate::startup_progress::emit_with_detail(Some(app), "runtime", label, percent, done, detail);
}

fn emit_progress_simple(app: &AppHandle, step: &str, label: &str, percent: u8, done: bool) {
    emit_progress(app, step, label, percent, done, None);
}

fn map_subpercent_to_range(sub_percent: u8, percent_start: u8, percent_end: u8) -> u8 {
    let span = percent_end.saturating_sub(percent_start) as u16;
    let sub = sub_percent.min(100) as u16;
    percent_start.saturating_add(((span * sub) / 100) as u8)
}

fn shorten_pip_detail(line: &str) -> String {
    let t = line.trim();
    if t.len() <= 96 {
        return t.to_string();
    }
    format!("{}…", &t[..93])
}

fn pip_line_progress(line: &str) -> Option<(u8, String)> {
    let t = line.trim();
    for word in t.split_whitespace() {
        if word.ends_with('%') {
            if let Ok(pct) = word.trim_end_matches('%').parse::<u8>() {
                return Some((pct.min(100), shorten_pip_detail(t)));
            }
        }
    }
    let lower = t.to_lowercase();
    if lower.contains("downloading") || lower.contains("installing") || lower.contains("building") {
        return Some((0, shorten_pip_detail(t)));
    }
    None
}

fn pip_index_attempts() -> Vec<String> {
    if let Ok(url) = std::env::var("AINEWS_PIP_INDEX_URL").or_else(|_| std::env::var("PIP_INDEX_URL")) {
        let u = url.trim().to_string();
        if !u.is_empty() {
            return vec![u];
        }
    }
    PIP_INDEX_MIRRORS
        .iter()
        .map(|s| (*s).to_string())
        .collect()
}

fn pip_attempt_label(index_url: &str) -> &'static str {
    if index_url.is_empty() {
        return "PyPI"
    }
    if index_url.contains("tuna") {
        return "清华镜像"
    }
    if index_url.contains("nmpmirror") || index_url.contains("npmmirror") {
        return "npmmirror"
    }
    "自定义镜像"
}

fn run_pip_install_with_progress(
    app: &AppHandle,
    launch: &backend::PythonLaunch,
    req: &Path,
    use_user_site: bool,
    step: &str,
    percent_start: u8,
    percent_end: u8,
    index_url: &str,
    status_label: &str,
) -> Result<(), String> {
    let mut cmd = Command::new(&launch.executable);
    backend::apply_launch_env(&mut cmd, launch);
    cmd.arg("-m")
        .arg("pip")
        .arg("install")
        .arg("--default-timeout=600");
    if use_user_site {
        cmd.arg("--user");
    }
    if !index_url.is_empty() {
        cmd.arg("-i").arg(index_url);
    }
    cmd.env("PIP_DISABLE_PIP_VERSION_CHECK", "1");
    cmd.arg("-r").arg(req).stdout(Stdio::null()).stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd.spawn().map_err(|e| format!("无法运行 pip: {e}"))?;
    let stderr = child.stderr.take();
    let mut last_emit = percent_start;
    let mut last_detail: Option<String> = None;
    if let Some(err) = stderr {
        let reader = BufReader::new(err);
        for line in reader.lines().map_while(Result::ok) {
            if let Some((sub_pct, detail)) = pip_line_progress(&line) {
                let mapped = if sub_pct > 0 {
                    map_subpercent_to_range(sub_pct, percent_start, percent_end)
                } else if last_emit + 1 < percent_end {
                    last_emit + 1
                } else {
                    last_emit
                };
                if mapped > last_emit || last_detail.as_deref() != Some(detail.as_str()) {
                    last_emit = mapped.max(last_emit);
                    last_detail = Some(detail.clone());
                    emit_progress(
                        app,
                        step,
                        status_label,
                        last_emit,
                        false,
                        Some(&detail),
                    );
                }
            }
        }
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    if status.success() {
        Ok(())
    } else {
        Err("pip failed".into())
    }
}

fn run_pip_install_with_mirrors(
    app: &AppHandle,
    launch: &backend::PythonLaunch,
    req: &Path,
    use_user_site: bool,
    step: &str,
    percent_start: u8,
    percent_end: u8,
    base_label: &str,
) -> Result<(), String> {
    let mut log = String::new();
    for (i, index_url) in pip_index_attempts().into_iter().enumerate() {
        let mirror_note = pip_attempt_label(&index_url);
        let label = if i == 0 {
            base_label.to_string()
        } else {
            format!("{base_label}（{mirror_note} 重试…）")
        };
        emit_progress_simple(app, step, &label, percent_start.max(last_pip_floor(i, percent_start)), false);
        match run_pip_install_with_progress(
            app,
            launch,
            req,
            use_user_site,
            step,
            percent_start,
            percent_end,
            &index_url,
            &label,
        ) {
            Ok(()) => return Ok(()),
            Err(e) => {
                log.push_str(&format!("mirror={index_url:?} user_site={use_user_site}: {e}\n"));
            }
        }
    }
    Err(log)
}

fn last_pip_floor(attempt: usize, percent_start: u8) -> u8 {
    percent_start.saturating_add((attempt as u8).saturating_mul(2))
}

fn run_pip_extras(
    app: &AppHandle,
    launch: &backend::PythonLaunch,
    app_dir: &Path,
    step: &str,
    label: &str,
    percent_start: u8,
    percent_end: u8,
) -> Result<(), String> {
    emit_progress_simple(app, step, label, percent_start, false);
    let req = extras_requirements_path(app_dir);
    if !req.is_file() {
        return Err(format!("缺少依赖清单: {}", req.display()));
    }

    if run_pip_install_with_mirrors(app, launch, &req, false, step, percent_start, percent_end, label).is_err()
        && run_pip_install_with_mirrors(app, launch, &req, true, step, percent_start, percent_end, label).is_err()
    {
        return Err(
            "安装 AI 组件失败（pip）。请检查网络，或设置环境变量 AINEWS_PIP_INDEX_URL 指向国内 PyPI 镜像后重试。"
                .into(),
        );
    }
    emit_progress_simple(app, step, "AI 组件安装完成", percent_end, false);
    Ok(())
}

fn playwright_install_log_path(data_dir: &Path) -> PathBuf {
    data_dir.join("runtime").join("playwright-install.log")
}

fn write_playwright_log(data_dir: &Path, body: &str) {
    let path = playwright_install_log_path(data_dir);
    if let Some(parent) = path.parent() {
        let _ = std::fs::create_dir_all(parent);
    }
    let _ = std::fs::write(path, body);
}

fn clear_playwright_stale_lock(browsers_dir: &Path) {
    let lock = browsers_dir.join("__dirlock");
    if lock.is_file() {
        let _ = std::fs::remove_file(lock);
    }
}

fn playwright_cn_install_script(install_dir: &Path) -> Option<PathBuf> {
    for root in [
        install_dir.join("bundle-resources"),
        install_dir.join("resources"),
    ] {
        let script = root.join("install-playwright-chromium-cn.py");
        if script.is_file() {
            return Some(script);
        }
    }
    None
}

fn run_playwright_install_cn(
    app: &AppHandle,
    launch: &backend::PythonLaunch,
    install_dir: &Path,
    browsers_dir: &Path,
    step: &str,
    label: &str,
    percent_start: u8,
    percent_end: u8,
) -> Result<Vec<String>, String> {
    let script = playwright_cn_install_script(install_dir).ok_or_else(|| {
        "缺少 bundle-resources/install-playwright-chromium-cn.py，请安装新版 AINews 或联系支持。"
            .to_string()
    })?;
    emit_progress_simple(
        app,
        step,
        format!("{label}（国内镜像…）").as_str(),
        percent_start,
        false,
    );

    let mut cmd = Command::new(&launch.executable);
    backend::apply_launch_env(&mut cmd, &launch);
    cmd.arg(&script)
        .arg("--browsers-path")
        .arg(browsers_dir)
        .env(
            "PLAYWRIGHT_BROWSERS_PATH",
            browsers_dir.to_string_lossy().to_string(),
        )
        .stdout(Stdio::piped())
        .stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd
        .spawn()
        .map_err(|e| format!("无法运行 Playwright 国内安装脚本: {e}"))?;
    let stdout = child.stdout.take();
    let stderr = child.stderr.take();
    let mut lines: Vec<String> = Vec::new();
    let mut last_emit = percent_start;
    let mut handle_line = |line: &str| {
        let line = line.trim();
        if line.is_empty() {
            return;
        }
        lines.push(line.to_string());
        if let Some(rest) = line.strip_prefix("PROGRESS ") {
            if let Some(pct_str) = rest.split('%').next() {
                if let Ok(pct) = pct_str.trim().parse::<u8>() {
                    let mapped = percent_start
                        + ((percent_end.saturating_sub(percent_start) as u16 * pct as u16) / 100)
                            as u8;
                    last_emit = mapped.min(percent_end);
                    emit_progress(
                        app,
                        step,
                        label,
                        last_emit,
                        false,
                        Some(shorten_pip_detail(rest).as_str()),
                    );
                    return;
                }
            }
        }
        emit_progress(
            app,
            step,
            label,
            last_emit,
            false,
            Some(shorten_pip_detail(line).as_str()),
        );
    };
    if let Some(out) = stdout {
        let reader = BufReader::new(out);
        for line in reader.lines().map_while(Result::ok) {
            handle_line(&line);
        }
    }
    if let Some(err) = stderr {
        let reader = BufReader::new(err);
        for line in reader.lines().map_while(Result::ok) {
            handle_line(&line);
        }
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    if status.success() {
        Ok(lines)
    } else {
        let tail: String = lines
            .into_iter()
            .rev()
            .take(10)
            .collect::<Vec<_>>()
            .into_iter()
            .rev()
            .collect::<Vec<_>>()
            .join("\n");
        Err(tail)
    }
}

fn run_playwright_install_once(
    app: &AppHandle,
    launch: &backend::PythonLaunch,
    browsers_dir: &Path,
    step: &str,
    label: &str,
    percent_start: u8,
    percent_end: u8,
    download_host: Option<&str>,
) -> Result<Vec<String>, String> {
    emit_progress_simple(app, step, label, percent_start, false);

    let mut cmd = Command::new(&launch.executable);
    backend::apply_launch_env(&mut cmd, &launch);
    cmd.arg("-m")
        .arg("playwright")
        .arg("install")
        .arg("chromium")
        .env(
            "PLAYWRIGHT_BROWSERS_PATH",
            browsers_dir.to_string_lossy().to_string(),
        );
    if let Some(host) = download_host {
        cmd.env("PLAYWRIGHT_DOWNLOAD_HOST", host);
        cmd.env("PLAYWRIGHT_CHROMIUM_DOWNLOAD_HOST", host);
    }
    // Do not pipe stdout: Playwright is chatty and an unread pipe can block the child.
    cmd.stdout(Stdio::null()).stderr(Stdio::piped());
    #[cfg(windows)]
    {
        use std::os::windows::process::CommandExt;
        const CREATE_NO_WINDOW: u32 = 0x08000000;
        cmd.creation_flags(CREATE_NO_WINDOW);
    }

    let mut child = cmd.spawn().map_err(|e| format!("无法运行 playwright: {e}"))?;
    let stderr = child.stderr.take();
    let mut lines: Vec<String> = Vec::new();
    let mut last_emit = percent_start;
    if let Some(err) = stderr {
        let reader = BufReader::new(err);
        for line in reader.lines().map_while(Result::ok) {
            lines.push(line.clone());
            if last_emit + 3 < percent_end {
                last_emit += 1;
                emit_progress(app, step, label, last_emit, false, Some(shorten_pip_detail(&line).as_str()));
            }
        }
    }
    let status = child.wait().map_err(|e| e.to_string())?;
    if status.success() {
        Ok(lines)
    } else {
        let tail: String = lines.into_iter().rev().take(8).collect::<Vec<_>>().into_iter().rev().collect::<Vec<_>>().join("\n");
        Err(tail)
    }
}

fn run_playwright_install(
    app: &AppHandle,
    launch: &backend::PythonLaunch,
    install_dir: &Path,
    data_dir: &Path,
    browsers_dir: &Path,
    step: &str,
    label: &str,
    percent_start: u8,
    percent_end: u8,
) -> Result<(), String> {
    std::fs::create_dir_all(browsers_dir).map_err(|e| e.to_string())?;
    clear_playwright_stale_lock(browsers_dir);

    let user_host_set = std::env::var("PLAYWRIGHT_DOWNLOAD_HOST").is_ok()
        || std::env::var("PLAYWRIGHT_CHROMIUM_DOWNLOAD_HOST").is_ok();

    let mut log = String::new();
    if !user_host_set {
        match run_playwright_install_once(
            app,
            launch,
            browsers_dir,
            step,
            label,
            percent_start,
            percent_end.saturating_sub(2),
            None,
        ) {
            Ok(lines) => {
                if chromium_installed(browsers_dir) {
                    emit_progress_simple(app, step, "浏览器组件就绪", percent_end, false);
                    return Ok(());
                }
                log.push_str(&format!(
                    "attempt official: exit ok but chromium missing\n{}\n\n",
                    lines.join("\n")
                ));
            }
            Err(tail) => {
                log.push_str(&format!("attempt official\n{}\n\n", tail));
            }
        }
    } else {
        match run_playwright_install_once(
            app,
            launch,
            browsers_dir,
            step,
            label,
            percent_start,
            percent_end,
            None,
        ) {
            Ok(_) if chromium_installed(browsers_dir) => {
                emit_progress_simple(app, step, "浏览器组件就绪", percent_end, false);
                return Ok(());
            }
            Ok(lines) => log.push_str(&format!("custom host attempt\n{}\n\n", lines.join("\n"))),
            Err(tail) => log.push_str(&format!("custom host attempt\n{}\n\n", tail)),
        }
    }

    if !user_host_set {
        match run_playwright_install_cn(
            app,
            launch,
            install_dir,
            browsers_dir,
            step,
            label,
            percent_start.saturating_add(2),
            percent_end,
        ) {
            Ok(lines) => {
                if chromium_installed(browsers_dir) {
                    emit_progress_simple(app, step, "浏览器组件就绪", percent_end, false);
                    return Ok(());
                }
                log.push_str(&format!(
                    "attempt cn-mirror: exit ok but chromium missing\n{}\n\n",
                    lines.join("\n")
                ));
            }
            Err(tail) => {
                log.push_str(&format!("attempt cn-mirror\n{}\n\n", tail));
            }
        }
    }

    write_playwright_log(data_dir, &log);
    let log_path = playwright_install_log_path(data_dir);
    Err(format!(
        "下载 Playwright 浏览器失败（官方 CDN 与 npmmirror CFT 均未成功）。请检查网络/代理，或手动运行 bundle-resources\\install-playwright-chromium-cn.py；详情：{}",
        log_path.display()
    ))
}

fn write_marker(data_dir: &Path) -> Result<(), String> {
    let dir = data_dir.join("runtime");
    std::fs::create_dir_all(&dir).map_err(|e| e.to_string())?;
    let body = r#"{"version":1}"#;
    std::fs::write(setup_marker_path(data_dir), body).map_err(|e| e.to_string())?;
    Ok(())
}

pub fn run(
    app: &AppHandle,
    python: &Path,
    install_dir: &Path,
    data_dir: &Path,
    app_dir: &Path,
) -> Result<(), String> {
    let _guard = SETUP_LOCK.lock().unwrap();
    let current = status(python, install_dir, data_dir, app_dir);
    if current.ready {
        emit_progress_simple(app, "done", "运行环境已就绪", 100, true);
        return Ok(());
    }

    emit_progress_simple(app, "check", "正在检查运行环境…", 5, false);
    let launch = backend::prepare_python_runtime(python)?;

    if !current.torch_ready {
        run_pip_extras(
            app,
            &launch,
            app_dir,
            "ml",
            "正在下载 AI 组件（首次约 1–2GB，请保持网络畅通）…",
            10,
            70,
        )?;
        if !python_check_import(python, "torch") {
            return Err("AI 组件安装后仍无法加载 torch。".into());
        }
    } else {
        emit_progress_simple(app, "ml", "AI 组件已安装", 70, false);
    }

    let browsers_dir = playwright_browsers_dir(data_dir);
    if !current.playwright_ready {
        run_playwright_install(
            app,
            &launch,
            install_dir,
            data_dir,
            &browsers_dir,
            "playwright",
            "正在下载发布用浏览器（Chromium）…",
            72,
            95,
        )?;
    } else {
        emit_progress_simple(app, "playwright", "浏览器组件已安装", 95, false);
    }

    write_marker(data_dir)?;
    emit_progress_simple(app, "done", "初始化完成", 100, true);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pip_line_progress_parses_percent() {
        let (pct, _) = pip_line_progress("Downloading torch-2.5.1+cu124.whl (890.2 MB)").unwrap();
        assert_eq!(pct, 0);
        let (pct, _) = pip_line_progress("  42%|████").unwrap();
        assert_eq!(pct, 42);
    }

    #[test]
    fn map_subpercent_to_range_scales() {
        assert_eq!(map_subpercent_to_range(50, 10, 70), 40);
        assert_eq!(map_subpercent_to_range(100, 10, 70), 70);
    }
}
