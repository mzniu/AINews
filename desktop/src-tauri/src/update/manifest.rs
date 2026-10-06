use semver::Version;

use super::dto::UpdateManifestDto;

pub fn effective_force_update(manifest: &UpdateManifestDto, current_version: &str) -> bool {
    if manifest.force_update {
        return true;
    }
    let Some(min_raw) = manifest.min_supported_version.as_deref() else {
        return false;
    };
    let Ok(min_v) = Version::parse(min_raw) else {
        return false;
    };
    let Ok(current) = Version::parse(current_version) else {
        return false;
    };
    current <= min_v
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample_manifest(force: bool, min: Option<&str>) -> UpdateManifestDto {
        UpdateManifestDto {
            version: "2.0.0".to_string(),
            url: "https://cdn.example.com/setup.exe".to_string(),
            signature: "sig".to_string(),
            notes: None,
            pub_date: None,
            force_update: force,
            min_supported_version: min.map(|s| s.to_string()),
        }
    }

    #[test]
    fn force_flag_is_effective() {
        let m = sample_manifest(true, None);
        assert!(effective_force_update(&m, "1.0.0"));
    }

    #[test]
    fn min_supported_version_forces_when_current_is_older() {
        let m = sample_manifest(false, Some("1.0.18"));
        assert!(effective_force_update(&m, "1.0.17"));
    }

    #[test]
    fn min_supported_version_forces_when_current_equals_min() {
        let m = sample_manifest(false, Some("1.0.18"));
        assert!(effective_force_update(&m, "1.0.18"));
    }

    #[test]
    fn min_supported_version_does_not_force_when_current_is_newer() {
        let m = sample_manifest(false, Some("1.0.18"));
        assert!(!effective_force_update(&m, "1.0.19"));
    }
}
