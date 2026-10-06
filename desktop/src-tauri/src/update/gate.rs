use super::dto::UpdateManifestDto;
use super::manifest::effective_force_update;

#[derive(Debug, Clone, PartialEq)]
pub enum GateVerdict {
    Proceed,
    ProceedWithOptional(UpdateManifestDto),
    BlockForceUpdate(UpdateManifestDto),
    BlockNetwork(String),
    BlockBadRequest(String),
}

impl GateVerdict {
    pub fn blocks_entry(&self) -> bool {
        matches!(
            self,
            GateVerdict::BlockForceUpdate(_) | GateVerdict::BlockNetwork(_) | GateVerdict::BlockBadRequest(_)
        )
    }

    pub fn allows_backend_start(&self) -> bool {
        !self.blocks_entry()
    }
}

pub fn evaluate_http_response(
    status: u16,
    body: &[u8],
    current_version: &str,
) -> GateVerdict {
    match status {
        204 => GateVerdict::Proceed,
        200 => parse_manifest_body(body, current_version),
        400 => GateVerdict::BlockBadRequest(
            "更新服务拒绝了请求（设备标识无效），请重试或联系支持".to_string(),
        ),
        _ if (500..600).contains(&status) => GateVerdict::BlockNetwork(format!(
            "更新服务暂时不可用（HTTP {status}），请检查网络后重试"
        )),
        _ => GateVerdict::BlockNetwork(format!(
            "无法检查更新（HTTP {status}），请检查网络后重试"
        )),
    }
}

fn parse_manifest_body(body: &[u8], current_version: &str) -> GateVerdict {
    let manifest: UpdateManifestDto = match serde_json::from_slice(body) {
        Ok(m) => m,
        Err(_) => {
            return GateVerdict::BlockNetwork(
                "更新服务返回了无效数据，请稍后重试".to_string(),
            );
        }
    };
    if effective_force_update(&manifest, current_version) {
        GateVerdict::BlockForceUpdate(manifest)
    } else {
        GateVerdict::ProceedWithOptional(manifest)
    }
}

pub fn should_skip_update_gate(dev_mode: bool, debug_build: bool) -> bool {
    if std::env::var("AINEWS_FORCE_UPDATE_GATE")
        .ok()
        .is_some_and(|v| matches!(v.trim(), "1" | "true" | "yes" | "on"))
    {
        return false;
    }
    if dev_mode || debug_build {
        return true;
    }
    std::env::var("AINEWS_SKIP_UPDATE")
        .ok()
        .is_some_and(|v| matches!(v.trim(), "1" | "true" | "yes" | "on"))
}

#[cfg(test)]
mod tests {
    use super::*;

    fn body(json: &str) -> Vec<u8> {
        json.as_bytes().to_vec()
    }

    #[test]
    fn http_204_maps_to_allow() {
        let v = evaluate_http_response(204, b"", "1.0.19");
        assert_eq!(v, GateVerdict::Proceed);
    }

    #[test]
    fn http_200_optional_update() {
        let json = r#"{"version":"1.0.20","url":"https://cdn/x.exe","signature":"sig","force_update":false}"#;
        let v = evaluate_http_response(200, &body(json), "1.0.19");
        assert!(matches!(v, GateVerdict::ProceedWithOptional(_)));
    }

    #[test]
    fn http_200_force_update_flag() {
        let json = r#"{"version":"1.0.20","url":"https://cdn/x.exe","signature":"sig","force_update":true}"#;
        let v = evaluate_http_response(200, &body(json), "1.0.19");
        assert!(matches!(v, GateVerdict::BlockForceUpdate(_)));
    }

    #[test]
    fn http_200_min_supported_forces_update() {
        let json = r#"{"version":"2.0.0","url":"https://cdn/x.exe","signature":"sig","min_supported_version":"1.0.18"}"#;
        let v = evaluate_http_response(200, &body(json), "1.0.17");
        assert!(matches!(v, GateVerdict::BlockForceUpdate(_)));
    }

    #[test]
    fn http_400_maps_to_bad_request_block() {
        let v = evaluate_http_response(400, b"", "1.0.0");
        assert!(matches!(v, GateVerdict::BlockBadRequest(_)));
    }

    #[test]
    fn skip_gate_in_dev_mode() {
        assert!(should_skip_update_gate(true, false));
        assert!(!should_skip_update_gate(false, false));
    }
}
