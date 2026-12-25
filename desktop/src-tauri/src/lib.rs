mod auth;
mod backend;
mod commands;
mod embedded_postgres;
mod remotion_setup;
mod runtime_setup;
mod startup_progress;
mod update;

use std::path::PathBuf;
use std::sync::Mutex;
use std::time::Duration;

use auth::AuthService;
use backend::BackendProcess;
use tauri::{
    image::Image,
    include_image,
    menu::{Menu, MenuItem},
    tray::{MouseButton, MouseButtonState, TrayIconEvent, TrayIconBuilder},
    Emitter, Manager, RunEvent, State, WebviewUrl, WebviewWindowBuilder,
    webview::Color,
};

const DEFAULT_PORT: u16 = 8088;

fn app_icon() -> Image<'static> {
    include_image!("icons/128x128@2x.png")
}

#[derive(Debug, Clone, serde::Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StartupDiagnosticsDto {
    pub error: Option<String>,
    pub log_path: Option<String>,
    pub log_tail: Option<String>,
    pub python_path: String,
    pub app_dir: String,
    pub data_dir: String,
    pub install_dir: String,
    pub port: u16,
}

pub struct AppState {
    backend: Mutex<Option<BackendProcess>>,
    embedded_pg: Mutex<Option<embedded_postgres::EmbeddedPostgresGuard>>,
    port: u16,
    python: PathBuf,
    app_dir: PathBuf,
    install_dir: PathBuf,
    user_data: PathBuf,
    app_version: String,
    last_startup_error: Mutex<Option<String>>,
}

impl AppState {
    pub fn set_startup_error(&self, message: &str) {
        *self.last_startup_error.lock().unwrap() = Some(message.to_string());
    }

    pub fn clear_startup_error(&self) {
        *self.last_startup_error.lock().unwrap() = None;
    }

    pub fn startup_diagnostics(&self) -> StartupDiagnosticsDto {
        let log_path_buf = backend::backend_log_path(&self.user_data);
        let log_tail = if log_path_buf.is_file() {
            Some(backend::read_log_tail(&log_path_buf, 24))
        } else {
            None
        };
        let log_path = if log_path_buf.is_file() {
            Some(log_path_buf.to_string_lossy().to_string())
        } else {
            None
        };
        StartupDiagnosticsDto {
            error: self.last_startup_error.lock().unwrap().clone(),
            log_path,
            log_tail,
            python_path: self.python.to_string_lossy().to_string(),
            app_dir: self.app_dir.to_string_lossy().to_string(),
            data_dir: self.user_data.to_string_lossy().to_string(),
            install_dir: self.install_dir.to_string_lossy().to_string(),
            port: self.port,
        }
    }
}

impl AppState {
    /// Start the embedded Python API if needed and block until `/api/health` succeeds.
    ///
    /// Concurrent callers (e.g. login handler + `auth://status-changed`) share the same
    /// mutex so only one spawn/health-wait runs and late callers wait for readiness
    /// instead of navigating to 127.0.0.1 before the port is listening.
    pub fn ensure_backend_running(
        &self,
        auth: Option<&AuthService>,
        progress_app: Option<&tauri::AppHandle>,
    ) -> Result<String, String> {
        let cloud_token = auth.and_then(|a| a.cloud_access_token_for_backend());
        let mut guard = self.backend.lock().unwrap();
        if guard.is_none() {
            startup_progress::emit(
                progress_app,
                "backend",
                "正在检查本地服务…",
                58,
                false,
            );
            let log_path = backend::backend_log_path(&self.user_data);
            if backend::probe_backend_health(self.port) {
                *guard = Some(backend::BackendProcess::adopted(log_path));
                self.clear_startup_error();
                startup_progress::emit(
                    progress_app,
                    "backend",
                    "本地服务已在运行",
                    88,
                    false,
                );
                return Ok(format!("http://127.0.0.1:{}", self.port));
            }
            startup_progress::emit(
                progress_app,
                "backend",
                "正在清理残留端口占用…",
                60,
                false,
            );
            backend::reclaim_stale_backend_port(self.port, &self.install_dir, &self.app_dir);
            if backend::probe_backend_health(self.port) {
                *guard = Some(backend::BackendProcess::adopted(log_path));
                self.clear_startup_error();
                startup_progress::emit(
                    progress_app,
                    "backend",
                    "已连接本地服务",
                    88,
                    false,
                );
                return Ok(format!("http://127.0.0.1:{}", self.port));
            }
            if let Err(msg) = backend::prepare_port_for_backend_spawn(
                self.port,
                &self.install_dir,
                &self.app_dir,
            ) {
                let full = format!("{msg}\n数据目录: {}", self.user_data.display());
                self.set_startup_error(&full);
                return Err(full);
            }
            if backend::probe_backend_health(self.port) {
                *guard = Some(backend::BackendProcess::adopted(log_path));
                self.clear_startup_error();
                startup_progress::emit(
                    progress_app,
                    "backend",
                    "已连接本地服务",
                    88,
                    false,
                );
                return Ok(format!("http://127.0.0.1:{}", self.port));
            }
            let ingestion_db_url = self.ensure_embedded_postgres(progress_app)?;
            startup_progress::emit(
                progress_app,
                "backend",
                "正在启动 Python 后端…",
                68,
                false,
            );
            let mut backend = backend::spawn_backend(
                &self.python,
                &self.app_dir,
                &self.install_dir,
                &self.user_data,
                self.port,
                cloud_token.as_deref(),
                &self.app_version,
                ingestion_db_url.as_deref(),
            )
            .map_err(|e| {
                let msg = format!(
                    "启动 Python 后端失败: {e}\nPython: {}\n工作目录: {}",
                    self.python.display(),
                    self.app_dir.display()
                );
                self.set_startup_error(&msg);
                msg
            })?;
            backend::wait_for_health(
                self.port,
                Duration::from_secs(90),
                &mut backend,
                progress_app,
            )
                .map_err(|e| {
                    let msg = format!(
                        "{e}\nPython: {}\n数据目录: {}",
                        self.python.display(),
                        self.user_data.display()
                    );
                    self.set_startup_error(&msg);
                    msg
                })?;
            *guard = Some(backend);
            self.clear_startup_error();
            startup_progress::emit(
                progress_app,
                "backend",
                "本地服务已就绪",
                90,
                false,
            );
        }
        Ok(format!("http://127.0.0.1:{}", self.port))
    }

    pub fn shutdown_backend(&self) {
        if let Ok(mut guard) = self.backend.lock() {
            if let Some(proc) = guard.take() {
                proc.shutdown();
            }
        }
        // Always release 8088 — including adopted/stale web_server.bin left from prior sessions.
        backend::stop_backend_on_port(self.port, &self.install_dir, &self.app_dir);
        if let Ok(mut pg) = self.embedded_pg.lock() {
            pg.take();
        }
    }

    fn ensure_embedded_postgres(
        &self,
        progress_app: Option<&tauri::AppHandle>,
    ) -> Result<Option<String>, String> {
        startup_progress::emit(
            progress_app,
            "database",
            "正在检查本地数据库…",
            42,
            false,
        );
        let mut slot = self.embedded_pg.lock().unwrap();
        if slot.is_some() {
            if embedded_postgres::managed_cluster_healthy(&self.install_dir, &self.user_data) {
                startup_progress::emit(
                    progress_app,
                    "database",
                    "数据库连接正常",
                    55,
                    false,
                );
                return Ok(read_ingestion_url_from_data_env(&self.user_data));
            }
            slot.take();
        }
        match embedded_postgres::ensure_embedded_postgres(
            &self.install_dir,
            &self.user_data,
            progress_app,
        )? {
            embedded_postgres::EmbeddedOutcome::Skipped => {
                embedded_postgres::ensure_skipped_database_is_valid(
                    &self.install_dir,
                    &self.user_data,
                )?;
                Ok(embedded_postgres::ingestion_url_when_embedded_skipped(
                    &self.install_dir,
                    &self.user_data,
                ))
            }
            embedded_postgres::EmbeddedOutcome::Ready { guard, database_url } => {
                *slot = Some(guard);
                Ok(Some(database_url))
            }
        }
    }

    /// Restart Python backend so new process env (e.g. Remotion paths) takes effect.
    pub fn restart_backend(&self, auth: Option<&AuthService>) -> Result<String, String> {
        self.shutdown_backend();
        backend::stop_backend_on_port(self.port, &self.install_dir, &self.app_dir);
        self.ensure_backend_running(auth, None)
    }
}

fn read_ingestion_url_from_data_env(data_dir: &std::path::Path) -> Option<String> {
    let path = data_dir.join(".env");
    let text = std::fs::read_to_string(path).ok()?;
    for line in text.lines() {
        let line = line.trim();
        if let Some(val) = line.strip_prefix("INGESTION_DATABASE_URL=") {
            let v = val.trim();
            if !v.is_empty() {
                return Some(v.to_string());
            }
        }
    }
    None
}

fn ensure_single_instance() -> Result<(), String> {
    let instance = single_instance::SingleInstance::new("AINews.SingleInstance")
        .map_err(|e| format!("无法创建单实例锁: {e}"))?;
    if !instance.is_single() {
        return Err("AINews 已在运行".into());
    }
    Box::leak(Box::new(instance));
    Ok(())
}

fn repo_root() -> PathBuf {
    if let Ok(dir) = std::env::var("AINEWS_REPO_ROOT") {
        return PathBuf::from(dir);
    }
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .parent()
        .and_then(|p| p.parent())
        .map(PathBuf::from)
        .unwrap_or_else(|| PathBuf::from("."))
}

fn data_dir() -> PathBuf {
    dirs::data_dir()
        .unwrap_or_else(|| PathBuf::from("."))
        .join("AINews")
}

pub(crate) fn dev_mode_enabled() -> bool {
    std::env::var("AINES_DEV_MODE")
        .ok()
        .is_some_and(|v| matches!(v.trim(), "1" | "true" | "yes" | "on"))
}

fn navigate_main_window(app: &tauri::AppHandle, url: &str) -> Result<(), String> {
    let window = app
        .get_webview_window("main")
        .ok_or_else(|| "主窗口不存在".to_string())?;
    window
        .navigate(url.parse().map_err(|e| format!("无效 URL: {e}"))?)
        .map_err(|e| e.to_string())?;
    let _ = window.show();
    let _ = window.set_focus();
    Ok(())
}

fn navigate_main_window_app(app: &tauri::AppHandle, path: &str) -> Result<(), String> {
    navigate_main_window(app, &format!("http://tauri.localhost/{}", path.trim_start_matches('/')))
}

fn main_entry_url(
    state: &AppState,
    auth: Option<&AuthService>,
    progress_app: Option<&tauri::AppHandle>,
) -> Result<String, String> {
    let base = state.ensure_backend_running(auth, progress_app)?;
    if dev_mode_enabled() {
        startup_progress::emit(progress_app, "ready", "正在打开主界面…", 100, true);
        return Ok(format!("{}/app", base.trim_end_matches('/')));
    }
    startup_progress::emit(
        progress_app,
        "ready",
        "正在加载用户配置…",
        94,
        false,
    );
    if backend::fetch_needs_industry_onboarding(state.port) {
        startup_progress::emit(progress_app, "ready", "正在打开引导页…", 100, true);
        Ok(format!("{}/onboarding.html", base.trim_end_matches('/')))
    } else {
        startup_progress::emit(progress_app, "ready", "正在打开主界面…", 100, true);
        Ok(format!("{}/app", base.trim_end_matches('/')))
    }
}

fn show_auth_page(app: &tauri::AppHandle) -> Result<(), String> {
    navigate_main_window_app(app, "auth.html")
}

fn finish_authorized_startup(app: &tauri::AppHandle, state: &AppState, auth: &AuthService) {
    if let Err(err) = auth.start_post_auth_services(app) {
        eprintln!("授权后启动后台服务失败: {err:#}");
    }
    if let Err(err) = runtime_setup::run(
        app,
        &state.python,
        &state.install_dir,
        &state.user_data,
        &state.app_dir,
    ) {
        eprintln!("运行环境初始化失败: {err}");
        state.set_startup_error(&err);
        let _ = app.emit("ainews:startup-failed", err.clone());
        let _ = show_auth_page(app);
        return;
    }
    match main_entry_url(state, Some(auth), Some(app)) {
        Ok(url) => {
            if let Err(err) = navigate_main_window(app, &url) {
                eprintln!("打开主界面失败: {err}");
                state.set_startup_error(&err);
                let _ = app.emit("ainews:startup-failed", err.clone());
            } else {
                state.clear_startup_error();
                let _ = app.emit("ainews:backend-ready", url);
            }
        }
        Err(err) => {
            eprintln!("后端启动失败: {err}");
            state.set_startup_error(&err);
            let _ = app.emit("ainews:startup-failed", err.clone());
            let _ = show_auth_page(app);
        }
    }
}

async fn startup_after_update_gate(
    app: &tauri::AppHandle,
    state: &AppState,
    auth: &AuthService,
) {
    match update::run_update_gate(
        &state.user_data,
        &state.install_dir,
        &state.app_version,
        dev_mode_enabled(),
    )
    .await
    {
        Ok(verdict) if verdict.allows_backend_start() => {
            finish_authorized_startup(app, state, auth);
        }
        Ok(verdict) => {
            let dto = update::gate_status_dto(&verdict, &state.install_dir, &state.app_version);
            let _ = app.emit("update://gate", &dto);
            let _ = show_auth_page(app);
        }
        Err(message) => {
            let verdict = update::GateVerdict::BlockBadRequest(message);
            let dto = update::gate_status_dto(&verdict, &state.install_dir, &state.app_version);
            let _ = app.emit("update://gate", &dto);
            let _ = show_auth_page(app);
        }
    }
}

#[tauri::command]
async fn auth_start_app(
    auth: State<'_, AuthService>,
    app: tauri::AppHandle,
    state: State<'_, AppState>,
) -> Result<String, String> {
    if !auth.is_authorized() {
        return Err("未授权".to_string());
    }
    let gate = update::run_update_gate(
        &state.user_data,
        &state.install_dir,
        &state.app_version,
        dev_mode_enabled(),
    )
    .await
    .map_err(|e| e.to_string())?;
    if gate.blocks_entry() {
        let dto = update::gate_status_dto(&gate, &state.install_dir, &state.app_version);
        return Err(
            dto.message
                .unwrap_or_else(|| "需要完成更新检查后才能进入应用".to_string()),
        );
    }
    startup_progress::emit(
        Some(&app),
        "services",
        "正在启动后台同步服务…",
        36,
        false,
    );
    auth.start_post_auth_services(&app)
        .map_err(|e| e.to_string())?;
    let url = main_entry_url(&state, Some(&auth), Some(&app))?;
    state.clear_startup_error();
    navigate_main_window(&app, &url)?;
    let _ = app.emit("ainews:backend-ready", &url);
    Ok(url)
}

#[tauri::command]
fn ainews_show_login(
    app: tauri::AppHandle,
    state: State<'_, AppState>,
) -> Result<(), String> {
    state.shutdown_backend();
    show_auth_page(&app)
}

#[tauri::command]
fn ainews_exit(app: tauri::AppHandle) {
    if let Some(state) = app.try_state::<AppState>() {
        state.shutdown_backend();
    }
    app.exit(0);
}

pub fn run() {
    if let Err(msg) = ensure_single_instance() {
        eprintln!("{msg}");
        std::process::exit(1);
    }

    let install_dir = backend::install_dir();
    let mut app_dir = backend::resolve_app_dir(&install_dir);
    if !app_dir.join("web_server.py").exists()
        && !app_dir.join("web_server.bin").exists()
        && !app_dir.join("web_server.exe").exists()
    {
        if cfg!(debug_assertions) {
            app_dir = repo_root();
        }
        if !app_dir.join("web_server.py").exists()
            && !app_dir.join("web_server.bin").exists()
            && !app_dir.join("web_server.exe").exists()
        {
            eprintln!(
                "找不到 web_server.py / web_server.bin / web_server.exe（安装目录: {}）",
                install_dir.display()
            );
            std::process::exit(1);
        }
    }
    let user_data = data_dir();
    std::fs::create_dir_all(&user_data).ok();

    let python = backend::resolve_python_exe(&install_dir);
    if let Some(venv_root) = backend::python_venv_root(&python) {
        if let Err(err) = backend::repair_bundled_python(&venv_root) {
            eprintln!("repair bundled python: {err}");
        }
    }
    let port = DEFAULT_PORT;
    let skip_auth = dev_mode_enabled();

    let app_state = AppState {
        backend: Mutex::new(None),
        embedded_pg: Mutex::new(None),
        port,
        python,
        app_dir,
        install_dir,
        user_data: user_data.clone(),
        app_version: env!("CARGO_PKG_VERSION").to_string(),
        last_startup_error: Mutex::new(None),
    };

    let initial_url = if skip_auth {
        match main_entry_url(&app_state, None, None) {
            Ok(url) => WebviewUrl::External(url.parse().expect("backend url")),
            Err(err) => {
                eprintln!("{err}");
                std::process::exit(1);
            }
        }
    } else {
        WebviewUrl::App("auth.html".into())
    };

    tauri::Builder::default()
        .plugin(tauri_plugin_updater::Builder::new().build())
        .manage(app_state)
        .setup(move |app| {
            let auth = AuthService::new(user_data.clone()).map_err(|e| e.to_string())?;
            auth.attach_app(app.handle().clone());
            app.manage(auth);

            let window_icon = app_icon();
            let window = WebviewWindowBuilder::new(app, "main", initial_url)
                .title("AINews")
                .inner_size(1280.0, 800.0)
                .maximized(true)
                .background_color(Color(15, 23, 42, 255))
                .icon(window_icon.clone())?
                .build()?;
            window.show()?;
            let _ = window.maximize();

            let check_item =
                MenuItem::with_id(app, "check_update", "检查更新…", true, None::<&str>)?;
            let show_item = MenuItem::with_id(app, "show", "显示窗口", true, None::<&str>)?;
            let data_item =
                MenuItem::with_id(app, "data_dir", "打开数据目录", true, None::<&str>)?;
            let quit_item = MenuItem::with_id(app, "quit", "退出", true, None::<&str>)?;
            let tray_menu = Menu::with_items(app, &[&show_item, &check_item, &data_item, &quit_item])?;

            let data_path = user_data.clone();
            let _tray = TrayIconBuilder::new()
                .icon(window_icon)
                .menu(&tray_menu)
                .tooltip("AINews")
                .on_menu_event(move |app, event| match event.id.as_ref() {
                    "show" => {
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                    "check_update" => {
                        let app = app.clone();
                        tauri::async_runtime::spawn(async move {
                            let Some(state) = app.try_state::<AppState>() else {
                                return;
                            };
                            let verdict = match update::run_update_gate(
                                &state.user_data,
                                &state.install_dir,
                                &state.app_version,
                                dev_mode_enabled(),
                            )
                            .await
                            {
                                Ok(v) => v,
                                Err(msg) => update::GateVerdict::BlockBadRequest(msg),
                            };
                            let dto = update::gate_status_dto(
                                &verdict,
                                &state.install_dir,
                                &state.app_version,
                            );
                            let _ = app.emit("update://gate", &dto);
                            if let Some(win) = app.get_webview_window("main") {
                                let _ = win.show();
                                let _ = win.set_focus();
                            }
                        });
                    }
                    "data_dir" => {
                        #[cfg(windows)]
                        {
                            let _ = std::process::Command::new("explorer").arg(&data_path).spawn();
                        }
                    }
                    "quit" => {
                        if let Some(state) = app.try_state::<AppState>() {
                            state.shutdown_backend();
                        }
                        app.exit(0);
                    }
                    _ => {}
                })
                .on_tray_icon_event(|tray, event| {
                    if let TrayIconEvent::Click {
                        button: MouseButton::Left,
                        button_state: MouseButtonState::Up,
                        ..
                    } = event
                    {
                        let app = tray.app_handle();
                        if let Some(win) = app.get_webview_window("main") {
                            let _ = win.show();
                            let _ = win.set_focus();
                        }
                    }
                })
                .build(app)?;

            if skip_auth {
                if let Some(auth) = app.try_state::<AuthService>() {
                    let _ = auth.start_post_auth_services(app.handle());
                }
            } else {
                let app_handle = app.handle().clone();
                tauri::async_runtime::spawn(async move {
                    let Some(auth) = app_handle.try_state::<AuthService>() else {
                        return;
                    };
                    let Some(state) = app_handle.try_state::<AppState>() else {
                        return;
                    };
                    match auth.bootstrap().await {
                        Ok(true) => {
                            // 已登录：启动流程统一由 auth.html 的 enterApp() 执行
                            // （update → runtime → auth_start_app）。此处不再调用
                            // finish_authorized_startup，否则会与 JS 并行/串行各跑一遍相同步骤。
                        }
                        Ok(false) => {
                            // Window already opened on auth.html; avoid re-navigating
                            // to tauri.localhost with the wrong scheme (https).
                        }
                        Err(err) => {
                            eprintln!("鉴权初始化失败: {err:#}");
                            let _ = show_auth_page(&app_handle);
                        }
                    }
                    auth.mark_bootstrap_completed();
                });
            }

            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::auth_get_status,
            commands::auth_login,
            commands::auth_register,
            commands::auth_logout,
            commands::auth_redeem_offline_code,
            commands::auth_clear_offline,
            commands::auth_refresh,
            commands::auth_change_password,
            commands::auth_request_password_reset,
            commands::auth_health_check,
            commands::auth_send_phone_code,
            commands::auth_get_captcha,
            commands::auth_save_remembered_password,
            commands::auth_load_remembered_password,
            commands::auth_clear_remembered_password,
            commands::auth_list_remembered_emails,
            commands::auth_phone_login,
            commands::auth_phone_register,
            commands::auth_bind_phone,
            commands::auth_bootstrap_completed,
            commands::auth_get_startup_diagnostics,
            commands::runtime_setup_status,
            commands::runtime_setup_run,
            commands::remotion_setup_status,
            commands::remotion_setup_run,
            auth_start_app,
            ainews_show_login,
            ainews_exit,
            commands::desktop_window_minimize,
            commands::desktop_window_toggle_maximize,
            commands::desktop_window_close,
            commands::desktop_window_is_maximized,
            commands::ainews_open_devtools,
            commands::pick_local_video_for_publish,
            commands::save_channel_radar_video,
            commands::update_run_gate,
            commands::update_download_install,
            commands::update_app_info,
        ])
        .build(tauri::generate_context!())
        .expect("error while building tauri application")
        .run(|app_handle, event| {
            if let RunEvent::Exit = event {
                if let Some(state) = app_handle.try_state::<AppState>() {
                    state.shutdown_backend();
                }
            }
        });
}
