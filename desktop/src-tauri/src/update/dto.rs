use serde::{Deserialize, Serialize};

/// UpdateService / Tauri plugin-updater manifest (snake_case).
#[derive(Debug, Clone, Deserialize, Serialize, PartialEq)]
pub struct UpdateManifestDto {
    pub version: String,
    pub url: String,
    pub signature: String,
    #[serde(default)]
    pub notes: Option<String>,
    #[serde(default)]
    pub pub_date: Option<String>,
    #[serde(default)]
    pub force_update: bool,
    #[serde(default)]
    pub min_supported_version: Option<String>,
}

#[derive(Debug, Clone, Serialize, PartialEq)]
#[serde(rename_all = "camelCase")]
pub struct UpdateGateStatusDto {
    pub state: String,
    pub blocked: bool,
    pub can_auto_install: bool,
    pub message: Option<String>,
    pub manifest: Option<UpdateManifestDto>,
    pub current_version: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateAppInfoDto {
    pub version: String,
    pub can_auto_install: bool,
    pub update_channel: String,
}

#[derive(Debug, Clone, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct UpdateProgressDto {
    pub phase: String,
    pub label: String,
    pub percent: u8,
    pub done: bool,
}

impl UpdateGateStatusDto {
    pub fn from_verdict(
        verdict: &super::gate::GateVerdict,
        current_version: &str,
        can_auto_install: bool,
    ) -> Self {
        use super::gate::GateVerdict;
        let (state, blocked, message, manifest) = match verdict {
            GateVerdict::Proceed => ("allow".to_string(), false, None, None),
            GateVerdict::ProceedWithOptional(m) => (
                "optionalUpdate".to_string(),
                false,
                Some(format!("发现新版本 {}", m.version)),
                Some(m.clone()),
            ),
            GateVerdict::BlockForceUpdate(m) => (
                "forceUpdate".to_string(),
                true,
                Some(format!("必须更新至 {} 才能继续使用", m.version)),
                Some(m.clone()),
            ),
            GateVerdict::BlockNetwork(msg) => (
                "blockedNetwork".to_string(),
                true,
                Some(msg.clone()),
                None,
            ),
            GateVerdict::BlockBadRequest(msg) => (
                "blockedBadRequest".to_string(),
                true,
                Some(msg.clone()),
                None,
            ),
        };
        Self {
            state,
            blocked,
            can_auto_install,
            message,
            manifest,
            current_version: current_version.to_string(),
        }
    }
}
