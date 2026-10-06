use std::path::Path;
use std::time::Duration;

use super::config::UpdateConfig;
use super::device_id::read_or_create_device_id;
use super::gate::{evaluate_http_response, should_skip_update_gate, GateVerdict};
use super::install_kind::{allows_auto_install, detect_install_kind};

const CHECK_TIMEOUT: Duration = Duration::from_secs(30);

pub async fn run_update_gate(
    user_data: &Path,
    _install_dir: &Path,
    current_version: &str,
    dev_mode: bool,
) -> Result<GateVerdict, String> {
    if should_skip_update_gate(dev_mode, cfg!(debug_assertions)) {
        return Ok(GateVerdict::Proceed);
    }
    let device_id = read_or_create_device_id(user_data)?;
    let config = UpdateConfig::from_env();
    let url = config.check_url(current_version);
    let client = reqwest::Client::builder()
        .timeout(CHECK_TIMEOUT)
        .build()
        .map_err(|e| format!("HTTP 客户端初始化失败: {e}"))?;
    let response = match client
        .get(&url)
        .header("X-Device-Id", &device_id)
        .send()
        .await
    {
        Ok(r) => r,
        Err(e) => {
            return Ok(GateVerdict::BlockNetwork(format!(
                "无法连接更新服务，请检查网络后重试（{e}）"
            )));
        }
    };
    let status = response.status().as_u16();
    let body = response
        .bytes()
        .await
        .map_err(|e| format!("读取更新响应失败: {e}"))?;
    Ok(evaluate_http_response(status, &body, current_version))
}

pub fn gate_status_dto(
    verdict: &GateVerdict,
    install_dir: &Path,
    current_version: &str,
) -> super::dto::UpdateGateStatusDto {
    let kind = detect_install_kind(install_dir);
    super::dto::UpdateGateStatusDto::from_verdict(
        verdict,
        current_version,
        allows_auto_install(kind),
    )
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[tokio::test]
    async fn http_204_from_mock_server_maps_to_proceed() {
        let mut server = mockito::Server::new_async().await;
        let path = "/v1/update/app_ai_news/stable/windows-x86_64/1.0.19";
        server
            .mock("GET", path)
            .match_header("X-Device-Id", mockito::Matcher::Any)
            .with_status(204)
            .create_async()
            .await;

        let user_data = std::env::temp_dir().join("ainews-update-check-204");
        let install_dir = user_data.join("install");
        let _ = fs::remove_dir_all(&user_data);
        fs::create_dir_all(&install_dir).unwrap();
        fs::write(install_dir.join(super::super::install_kind::nsis_marker_filename()), "nsis").unwrap();

        std::env::set_var("AINEWS_UPDATE_BASE_URL", server.url());
        std::env::set_var("AINEWS_FORCE_UPDATE_GATE", "1");

        let verdict = run_update_gate(&user_data, &install_dir, "1.0.19", false)
            .await
            .expect("check");
        assert_eq!(verdict, GateVerdict::Proceed);

        std::env::remove_var("AINEWS_UPDATE_BASE_URL");
        std::env::remove_var("AINEWS_FORCE_UPDATE_GATE");
        let _ = fs::remove_dir_all(&user_data);
    }
}
