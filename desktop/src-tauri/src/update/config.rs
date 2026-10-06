pub const DEFAULT_UPDATE_BASE_URL: &str = "https://update.jiamenkou.online";
pub const DEFAULT_UPDATE_APP_ID: &str = "app_ai_news";
pub const DEFAULT_UPDATE_CHANNEL: &str = "stable";

#[derive(Debug, Clone)]
pub struct UpdateConfig {
    pub base_url: String,
    pub app_id: String,
    pub channel: String,
}

impl UpdateConfig {
    pub fn from_env() -> Self {
        let base_url = std::env::var("AINEWS_UPDATE_BASE_URL")
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| DEFAULT_UPDATE_BASE_URL.to_string());
        let app_id = std::env::var("AINEWS_UPDATE_APP_ID")
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| DEFAULT_UPDATE_APP_ID.to_string());
        let channel = std::env::var("AINEWS_UPDATE_CHANNEL")
            .ok()
            .map(|s| s.trim().to_string())
            .filter(|s| !s.is_empty())
            .unwrap_or_else(|| DEFAULT_UPDATE_CHANNEL.to_string());
        Self {
            base_url: base_url.trim_end_matches('/').to_string(),
            app_id,
            channel,
        }
    }

    /// UpdateService path segment (not Tauri `{{target}}`, which defaults to OS name `windows`).
    pub fn check_url(&self, current_version: &str) -> String {
        format!(
            "{}/v1/update/{}/{}/windows-x86_64/{}",
            self.base_url, self.app_id, self.channel, current_version
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn check_url_matches_update_service_path() {
        let cfg = UpdateConfig {
            base_url: "https://update.jiamenkou.online".to_string(),
            app_id: "app_ai_news".to_string(),
            channel: "stable".to_string(),
        };
        assert_eq!(
            cfg.check_url("1.0.19"),
            "https://update.jiamenkou.online/v1/update/app_ai_news/stable/windows-x86_64/1.0.19"
        );
    }
}
