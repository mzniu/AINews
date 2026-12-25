//! Bundled portable PostgreSQL under `bundle-resources/pgsql` (Windows).
use std::path::{Path, PathBuf};

#[cfg(windows)]
use std::fs::{self, OpenOptions};
#[cfg(windows)]
use std::io::Write;
#[cfg(windows)]
use std::net::TcpListener;
#[cfg(windows)]
use std::process::Command;
#[cfg(windows)]
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

const DEFAULT_PORT: u16 = 55432;
const DB_USER: &str = "ainews";
const DB_NAME: &str = "ainews";

pub struct EmbeddedPostgresGuard {
    #[cfg(windows)]
    pg_ctl: PathBuf,
    #[cfg(windows)]
    data_dir: PathBuf,
}

#[cfg(windows)]
impl Drop for EmbeddedPostgresGuard {
    fn drop(&mut self) {
        // Always stop the bundled cluster, including one left running by a
        // previous session. Quit used to skip that case, so install kept
        // seeing postgres.exe after AINews was closed.
        let _ = run_hidden(&self.pg_ctl)
            .arg("stop")
            .arg("-D")
            .arg(&self.data_dir)
            .arg("-m")
            .arg("fast")
            .arg("-w")
            .arg("-t")
            .arg("20")
            .status();
    }
}

pub enum EmbeddedOutcome {
    Skipped,
    Ready {
        guard: EmbeddedPostgresGuard,
        database_url: String,
    },
}

/// After embedded PG was skipped, decide which `INGESTION_DATABASE_URL` to inject into the Python backend.
#[cfg(windows)]
pub fn ingestion_url_when_embedded_skipped(_install_dir: &Path, data_dir: &Path) -> Option<String> {
    let Some(url) = configured_database_url(data_dir) else {
        return None;
    };
    if user_database_url_configured(data_dir) {
        return Some(url);
    }
    if targets_embedded_cluster(data_dir, &url) {
        return Some(url);
    }
    None
}

/// Fail fast when `.env` still points at the bundled cluster but the installer has no `pgsql/`.
#[cfg(windows)]
pub fn ensure_skipped_database_is_valid(install_dir: &Path, data_dir: &Path) -> Result<(), String> {
    let bundle = bundled_postgres_root(install_dir);
    let pg_ctl = bundle.join("bin").join("pg_ctl.exe");
    if pg_ctl.is_file() {
        return Ok(());
    }
    let Some(url) = configured_database_url(data_dir) else {
        return Ok(());
    };
    if !targets_embedded_cluster(data_dir, &url) {
        return Ok(());
    }
    Err(
        "数据目录 .env 指向本机 PostgreSQL（127.0.0.1:55432），但当前安装包未包含内置数据库（缺少 bundle-resources\\pgsql）。\
请删除或注释 %APPDATA%\\AINews\\.env 中的 INGESTION_DATABASE_URL 改用 SQLite，\
或运行 desktop\\scripts\\stage-embedded-postgres.ps1 将 pgsql 放入安装目录后重启，\
或使用带 -IncludeEmbeddedPostgres 的完整发布构建重新安装。"
            .into(),
    )
}

#[cfg(not(windows))]
pub fn ingestion_url_when_embedded_skipped(_install_dir: &Path, _data_dir: &Path) -> Option<String> {
    None
}

#[cfg(not(windows))]
pub fn ensure_skipped_database_is_valid(_install_dir: &Path, _data_dir: &Path) -> Result<(), String> {
    Ok(())
}

#[cfg(not(windows))]
pub fn ensure_embedded_postgres(
    _install_dir: &Path,
    _data_dir: &Path,
    _progress_app: Option<&tauri::AppHandle>,
) -> Result<EmbeddedOutcome, String> {
    Ok(EmbeddedOutcome::Skipped)
}

/// True when embedded PG is configured and accepting connections (or not used).
#[cfg(windows)]
pub fn managed_cluster_healthy(install_dir: &Path, data_dir: &Path) -> bool {
    if is_disabled_by_env() {
        return true;
    }
    if user_database_url_configured(data_dir) {
        return true;
    }
    let bundle = bundled_postgres_root(install_dir);
    if !bundle.join("bin").join("pg_ctl.exe").is_file() {
        return true;
    }
    let port = read_meta_port(data_dir).unwrap_or(DEFAULT_PORT);
    if !cluster_running(port) {
        return false;
    }
    wait_for_postgres_ready(&bundle, port, 3).is_ok()
}

#[cfg(not(windows))]
pub fn managed_cluster_healthy(_install_dir: &Path, _data_dir: &Path) -> bool {
    true
}

/// Stop bundled PostgreSQL before NSIS overwrite (upgrades / reinstall).
#[cfg(not(windows))]
pub fn stop_embedded_cluster(_install_dir: &Path, _data_dir: &Path) {}

#[cfg(windows)]
pub fn stop_embedded_cluster(install_dir: &Path, data_dir: &Path) {
    use std::time::Duration;

    let pg_ctl = bundled_postgres_root(install_dir).join("bin").join("pg_ctl.exe");
    let cluster_dir = cluster_data_dir(data_dir);
    if pg_ctl.is_file() && cluster_dir.join("PG_VERSION").is_file() {
        let _ = run_hidden(&pg_ctl)
            .arg("stop")
            .arg("-D")
            .arg(&cluster_dir)
            .arg("-m")
            .arg("fast")
            .arg("-w")
            .arg("-t")
            .arg("30")
            .status();
    }
    std::thread::sleep(Duration::from_secs(2));
    let _ = run_hidden(
        std::path::Path::new("taskkill"),
    )
        .arg("/F")
        .arg("/T")
        .arg("/IM")
        .arg("postgres.exe")
        .status();
    std::thread::sleep(Duration::from_millis(800));
    let port = read_meta_port(data_dir).unwrap_or(DEFAULT_PORT);
    let _ = recover_stale_cluster(&pg_ctl, &cluster_dir, port);
}

#[cfg(windows)]
pub fn ensure_embedded_postgres(
    install_dir: &Path,
    data_dir: &Path,
    progress_app: Option<&tauri::AppHandle>,
) -> Result<EmbeddedOutcome, String> {
    use crate::startup_progress;
    if is_disabled_by_env() {
        startup_progress::emit(progress_app, "database", "使用外部数据库配置", 55, false);
        return Ok(EmbeddedOutcome::Skipped);
    }
    if user_database_url_configured(data_dir) {
        startup_progress::emit(progress_app, "database", "使用已配置的数据库", 55, false);
        return Ok(EmbeddedOutcome::Skipped);
    }
    let bundle = bundled_postgres_root(install_dir);
    let pg_ctl = bundle.join("bin").join("pg_ctl.exe");
    if !pg_ctl.is_file() {
        startup_progress::emit(progress_app, "database", "未使用内置数据库", 55, false);
        return Ok(EmbeddedOutcome::Skipped);
    }
    let meta = load_or_init_meta(data_dir)?;
    let port = meta.port;
    let cluster_dir = cluster_data_dir(data_dir);
    if !cluster_dir.join("PG_VERSION").is_file() {
        startup_progress::emit(progress_app, "database", "首次初始化数据库…", 44, false);
        init_cluster(&bundle, &cluster_dir, port)?;
    }
    recover_stale_cluster(&pg_ctl, &cluster_dir, port)?;
    let already_running = cluster_running(port);
    if !already_running {
        startup_progress::emit(progress_app, "database", "正在启动 PostgreSQL…", 48, false);
        start_cluster(&pg_ctl, &cluster_dir, data_dir, port)?;
        wait_for_port(port, 60)?;
    }
    startup_progress::emit(progress_app, "database", "正在连接数据库…", 52, false);
    wait_for_postgres_ready(&bundle, port, 45)?;
    ensure_database(&bundle, port)?;
    startup_progress::emit(progress_app, "database", "数据库已就绪", 55, false);
    let database_url = format!("postgresql+psycopg://{DB_USER}@127.0.0.1:{port}/{DB_NAME}");
    write_data_env_database_url(data_dir, &database_url)?;
    Ok(EmbeddedOutcome::Ready {
        guard: EmbeddedPostgresGuard {
            pg_ctl,
            data_dir: cluster_dir,
        },
        database_url,
    })
}

#[cfg(windows)]
fn is_disabled_by_env() -> bool {
    match std::env::var("AINEWS_EMBEDDED_POSTGRES") {
        Ok(v) => matches!(
            v.trim().to_lowercase().as_str(),
            "0" | "false" | "no" | "off"
        ),
        Err(_) => false,
    }
}

#[cfg(windows)]
fn configured_database_url(data_dir: &Path) -> Option<String> {
    std::env::var("INGESTION_DATABASE_URL")
        .ok()
        .map(|v| v.trim().to_string())
        .filter(|v| !v.is_empty())
        .or_else(|| read_dotenv_value(data_dir, "INGESTION_DATABASE_URL"))
}

/// True when user points at an external DB — do not start embedded PostgreSQL.
#[cfg(windows)]
fn user_database_url_configured(data_dir: &Path) -> bool {
    match configured_database_url(data_dir) {
        Some(url) => !targets_embedded_cluster(data_dir, &url),
        None => false,
    }
}

/// URL written by a prior embedded-PG session — still manage the local cluster.
#[cfg(windows)]
fn is_managed_embedded_url(data_dir: &Path, url: &str) -> bool {
    let port = read_meta_port(data_dir).unwrap_or(DEFAULT_PORT);
    let expected = format!("postgresql+psycopg://{DB_USER}@127.0.0.1:{port}/{DB_NAME}");
    url.trim() == expected
}

#[cfg(windows)]
fn targets_embedded_cluster(data_dir: &Path, url: &str) -> bool {
    if is_managed_embedded_url(data_dir, url) {
        return true;
    }
    let port = read_meta_port(data_dir).unwrap_or(DEFAULT_PORT);
    let u = url.trim().to_lowercase();
    let port_s = port.to_string();
    let host_ok = u.contains("127.0.0.1") || u.contains("localhost");
    let port_ok = u.contains(&format!(":{port_s}/")) || u.contains(&format!(":{port_s}"));
    host_ok && port_ok && u.contains("/ainews")
}

#[cfg(windows)]
fn read_meta_port(data_dir: &Path) -> Option<u16> {
    let path = meta_path(data_dir);
    if !path.is_file() {
        return None;
    }
    let raw = fs::read_to_string(&path).ok()?;
    raw.lines()
        .find_map(|line| {
            line.trim()
                .strip_prefix("port=")
                .and_then(|v| v.parse::<u16>().ok())
        })
}

#[cfg(windows)]
fn read_dotenv_value(data_dir: &Path, key: &str) -> Option<String> {
    let path = data_dir.join(".env");
    let text = fs::read_to_string(path).ok()?;
    for line in text.lines() {
        let line = line.trim();
        if line.is_empty() || line.starts_with('#') {
            continue;
        }
        let Some((name, val)) = line.split_once('=') else {
            continue;
        };
        if name.trim() != key {
            continue;
        }
        let mut v = val.trim().to_string();
        if v.starts_with('"') && v.ends_with('"') && v.len() >= 2 {
            v = v[1..v.len() - 1].to_string();
        }
        if !v.is_empty() {
            return Some(v);
        }
    }
    None
}

#[cfg(windows)]
fn write_data_env_database_url(data_dir: &Path, url: &str) -> Result<(), String> {
    if read_dotenv_value(data_dir, "INGESTION_DATABASE_URL").is_some() {
        return Ok(());
    }
    let path = data_dir.join(".env");
    let mut lines: Vec<String> = Vec::new();
    if path.is_file() {
        let existing = fs::read_to_string(&path).map_err(|e| e.to_string())?;
        for line in existing.lines() {
            if line.trim_start().starts_with("INGESTION_DATABASE_URL=") {
                continue;
            }
            lines.push(line.to_string());
        }
    }
    lines.push(format!("INGESTION_DATABASE_URL={}", url));
    let body = lines.join("\n");
    let with_nl = if body.ends_with('\n') {
        body
    } else {
        format!("{body}\n")
    };
    fs::write(&path, with_nl).map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(windows)]
fn bundled_postgres_root(install_dir: &Path) -> PathBuf {
    install_dir.join("bundle-resources").join("pgsql")
}

#[cfg(windows)]
fn cluster_data_dir(data_dir: &Path) -> PathBuf {
    data_dir.join("pgsql").join("data")
}

#[cfg(windows)]
struct PgMeta {
    port: u16,
}

#[cfg(windows)]
fn meta_path(data_dir: &Path) -> PathBuf {
    data_dir.join("pgsql").join("meta.ini")
}

#[cfg(windows)]
fn load_or_init_meta(data_dir: &Path) -> Result<PgMeta, String> {
    let pgsql_root = data_dir.join("pgsql");
    fs::create_dir_all(&pgsql_root).map_err(|e| e.to_string())?;
    let path = meta_path(data_dir);
    if path.is_file() {
        let raw = fs::read_to_string(&path).map_err(|e| e.to_string())?;
        let port = raw
            .lines()
            .find_map(|line| {
                let line = line.trim();
                line.strip_prefix("port=")
                    .and_then(|v| v.parse::<u16>().ok())
            })
            .unwrap_or(DEFAULT_PORT);
        return Ok(PgMeta { port });
    }
    let port = pick_free_port(DEFAULT_PORT)?;
    fs::write(&path, format!("port={port}\n")).map_err(|e| e.to_string())?;
    Ok(PgMeta { port })
}

#[cfg(windows)]
fn pick_free_port(preferred: u16) -> Result<u16, String> {
    if TcpListener::bind(("127.0.0.1", preferred)).is_ok() {
        return Ok(preferred);
    }
    for port in preferred + 1..preferred + 50 {
        if TcpListener::bind(("127.0.0.1", port)).is_ok() {
            return Ok(port);
        }
    }
    Err("无法为内置 PostgreSQL 分配空闲端口".to_string())
}

#[cfg(windows)]
fn init_cluster(bundle: &Path, cluster_dir: &Path, port: u16) -> Result<(), String> {
    fs::create_dir_all(cluster_dir).map_err(|e| e.to_string())?;
    let initdb = bundle.join("bin").join("initdb.exe");
    if !initdb.is_file() {
        return Err(format!("缺少 initdb.exe: {}", initdb.display()));
    }
    let status = run_hidden(initdb.as_path())
        .arg("-D")
        .arg(cluster_dir)
        .arg("-U")
        .arg(DB_USER)
        .arg("-E")
        .arg("UTF8")
        .arg("-A")
        .arg("trust")
        .status()
        .map_err(|e| e.to_string())?;
    if !status.success() {
        return Err(format!("initdb 失败 (code {:?})", status.code()));
    }
    append_postgresql_conf(cluster_dir, port)?;
    Ok(())
}

#[cfg(windows)]
fn append_postgresql_conf(cluster_dir: &Path, port: u16) -> Result<(), String> {
    let conf = cluster_dir.join("postgresql.conf");
    let mut file = OpenOptions::new()
        .create(true)
        .append(true)
        .open(&conf)
        .map_err(|e| e.to_string())?;
    writeln!(file, "\n# AINews embedded")
        .and_then(|_| writeln!(file, "port = {port}"))
        .and_then(|_| writeln!(file, "listen_addresses = '127.0.0.1'"))
        .map_err(|e| e.to_string())?;
    Ok(())
}

#[cfg(windows)]
fn start_cluster(pg_ctl: &Path, cluster_dir: &Path, data_dir: &Path, port: u16) -> Result<(), String> {
    let log_dir = data_dir.join("logs");
    fs::create_dir_all(&log_dir).map_err(|e| e.to_string())?;
    let log_file = log_dir.join("pgsql.log");
    let status = run_hidden(pg_ctl)
        .arg("start")
        .arg("-D")
        .arg(cluster_dir)
        .arg("-l")
        .arg(&log_file)
        .arg("-o")
        .arg(format!("-p {port}"))
        .arg("-w")
        .status()
        .map_err(|e| e.to_string())?;
    if !status.success() {
        return Err(format!(
            "pg_ctl start 失败 (code {:?})，详见 {}",
            status.code(),
            log_file.display()
        ));
    }
    Ok(())
}

#[cfg(windows)]
fn cluster_running(port: u16) -> bool {
    TcpListener::bind(("127.0.0.1", port)).is_err()
}

#[cfg(windows)]
fn recover_stale_cluster(pg_ctl: &Path, cluster_dir: &Path, port: u16) -> Result<(), String> {
    let pid_file = cluster_dir.join("postmaster.pid");
    if !pid_file.is_file() {
        return Ok(());
    }
    if cluster_running(port) {
        return Ok(());
    }
    let _ = run_hidden(pg_ctl)
        .arg("stop")
        .arg("-D")
        .arg(cluster_dir)
        .arg("-m")
        .arg("fast")
        .arg("-w")
        .arg("-t")
        .arg("15")
        .status();
    if pid_file.is_file() {
        let _ = fs::remove_file(&pid_file);
    }
    Ok(())
}

#[cfg(windows)]
fn wait_for_postgres_ready(bundle: &Path, port: u16, timeout_secs: u64) -> Result<(), String> {
    let psql = bundle.join("bin").join("psql.exe");
    if !psql.is_file() {
        return Ok(());
    }
    let deadline = std::time::Instant::now() + Duration::from_secs(timeout_secs);
    while std::time::Instant::now() < deadline {
        let out = run_hidden(&psql)
            .arg("-h")
            .arg("127.0.0.1")
            .arg("-p")
            .arg(port.to_string())
            .arg("-U")
            .arg(DB_USER)
            .arg("-d")
            .arg("postgres")
            .arg("-tAc")
            .arg("SELECT 1")
            .output();
        if let Ok(result) = out {
            if result.status.success() && String::from_utf8_lossy(&result.stdout).trim() == "1" {
                return Ok(());
            }
        }
        std::thread::sleep(Duration::from_millis(400));
    }
    Err(format!(
        "PostgreSQL 端口 {port} 已打开但无法在 {timeout_secs}s 内连接（请查看 logs/pgsql.log）"
    ))
}

#[cfg(windows)]
fn wait_for_port(port: u16, timeout_secs: u64) -> Result<(), String> {
    let deadline = std::time::Instant::now() + Duration::from_secs(timeout_secs);
    while std::time::Instant::now() < deadline {
        if cluster_running(port) {
            return Ok(());
        }
        std::thread::sleep(Duration::from_millis(250));
    }
    Err(format!("等待 PostgreSQL 端口 {port} 超时"))
}

#[cfg(windows)]
fn ensure_database(bundle: &Path, port: u16) -> Result<(), String> {
    let psql = bundle.join("bin").join("psql.exe");
    if !psql.is_file() {
        return Ok(());
    }
    let check = run_hidden(&psql)
        .arg("-h")
        .arg("127.0.0.1")
        .arg("-p")
        .arg(port.to_string())
        .arg("-U")
        .arg(DB_USER)
        .arg("-d")
        .arg("postgres")
        .arg("-tAc")
        .arg(format!("SELECT 1 FROM pg_database WHERE datname='{DB_NAME}'"))
        .output()
        .map_err(|e| e.to_string())?;
    if check.status.success() {
        let out_raw = String::from_utf8_lossy(&check.stdout);
        if out_raw.trim() == "1" {
            return Ok(());
        }
    }
    let createdb = bundle.join("bin").join("createdb.exe");
    if createdb.is_file() {
        let status = run_hidden(&createdb)
            .arg("-h")
            .arg("127.0.0.1")
            .arg("-p")
            .arg(port.to_string())
            .arg("-U")
            .arg(DB_USER)
            .arg(DB_NAME)
            .status()
            .map_err(|e| e.to_string())?;
        if status.success() {
            return Ok(());
        }
    }
    let status = run_hidden(&psql)
        .arg("-h")
        .arg("127.0.0.1")
        .arg("-p")
        .arg(port.to_string())
        .arg("-U")
        .arg(DB_USER)
        .arg("-d")
        .arg("postgres")
        .arg("-c")
        .arg(format!("CREATE DATABASE {DB_NAME}"))
        .status()
        .map_err(|e| e.to_string())?;
    if !status.success() {
        return Err("创建数据库 ainews 失败".to_string());
    }
    Ok(())
}

#[cfg(windows)]
fn run_hidden(program: &Path) -> Command {
    let mut cmd = Command::new(program);
    cmd.creation_flags(CREATE_NO_WINDOW);
    cmd
}
