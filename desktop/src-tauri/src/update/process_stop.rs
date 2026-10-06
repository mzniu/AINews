//! Stop backend / PG / bundled Python before NSIS overwrites install dir.
use std::path::Path;
use std::process::Command;
use std::time::Duration;

#[cfg(windows)]
use std::os::windows::process::CommandExt;

#[cfg(windows)]
const CREATE_NO_WINDOW: u32 = 0x08000000;

pub fn stop_hosted_services_for_upgrade(install_dir: &Path, data_dir: &Path) {
    crate::embedded_postgres::stop_embedded_cluster(install_dir, data_dir);
    #[cfg(windows)]
    stop_windows_app_processes(install_dir);
}

#[cfg(windows)]
fn stop_windows_app_processes(install_dir: &Path) {
    let script = install_dir.join("bundle-resources").join("stop-ainews.ps1");
    if script.is_file() {
        let _ = Command::new("powershell.exe")
            .creation_flags(CREATE_NO_WINDOW)
            .args([
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
            ])
            .arg(&script)
            .args(["-Quiet", "-Aggressive"])
            .status();
    } else {
        for image in [
            "ainews-desktop.exe",
            "web_server.exe",
            "web_server.bin",
            "postgres.exe",
        ] {
            let _ = Command::new("taskkill")
                .creation_flags(CREATE_NO_WINDOW)
                .args(["/F", "/T", "/IM", image])
                .status();
        }
    }
    std::thread::sleep(Duration::from_secs(3));
}

#[cfg(not(windows))]
fn stop_windows_app_processes(_install_dir: &Path) {}
