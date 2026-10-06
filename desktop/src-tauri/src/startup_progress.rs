use serde::Serialize;
use tauri::{AppHandle, Emitter};

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StartupProgressDto {
    pub step: String,
    pub label: String,
    pub percent: u8,
    pub done: bool,
}

pub fn emit(app: Option<&AppHandle>, step: &str, label: &str, percent: u8, done: bool) {
    if let Some(app) = app {
        let _ = app.emit(
            "ainews:startup-progress",
            StartupProgressDto {
                step: step.to_string(),
                label: label.to_string(),
                percent,
                done,
            },
        );
    }
}
