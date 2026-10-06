mod check;
mod config;
mod device_id;
pub mod dto;
mod gate;
mod install_kind;
mod manifest;
mod process_stop;

pub use check::{gate_status_dto, run_update_gate};
pub use config::UpdateConfig;
pub use device_id::read_or_create_device_id;
pub use dto::{UpdateAppInfoDto, UpdateGateStatusDto, UpdateManifestDto, UpdateProgressDto};

use tauri::{AppHandle, Emitter};

pub fn emit_update_progress(
    app: &AppHandle,
    phase: &str,
    label: impl Into<String>,
    percent: u8,
    done: bool,
) {
    let _ = app.emit(
        "ainews:update-progress",
        UpdateProgressDto {
            phase: phase.to_string(),
            label: label.into(),
            percent,
            done,
        },
    );
}
pub use gate::{should_skip_update_gate, GateVerdict};
pub use install_kind::{allows_auto_install, detect_install_kind};
pub use process_stop::stop_hosted_services_for_upgrade;
