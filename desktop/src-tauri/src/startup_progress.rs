use serde::Serialize;
use tauri::{AppHandle, Emitter};

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StartupProgressDto {
    pub step: String,
    pub label: String,
    pub percent: u8,
    pub done: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub detail: Option<String>,
}

pub fn emit(app: Option<&AppHandle>, step: &str, label: &str, percent: u8, done: bool) {
    emit_with_detail(app, step, label, percent, done, None);
}

pub fn emit_with_detail(
    app: Option<&AppHandle>,
    step: &str,
    label: &str,
    percent: u8,
    done: bool,
    detail: Option<&str>,
) {
    if let Some(app) = app {
        let _ = app.emit(
            "ainews:startup-progress",
            StartupProgressDto {
                step: step.to_string(),
                label: label.to_string(),
                percent,
                done,
                detail: detail.map(str::to_string),
            },
        );
    }
}
