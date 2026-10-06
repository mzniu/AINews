use std::path::Path;

const NSIS_MARKER: &str = ".ainews-nsis-install";

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum InstallKind {
    Nsis,
    Portable,
}

pub fn detect_install_kind(install_dir: &Path) -> InstallKind {
    if install_dir.join(NSIS_MARKER).is_file() {
        InstallKind::Nsis
    } else {
        InstallKind::Portable
    }
}

pub fn allows_auto_install(kind: InstallKind) -> bool {
    matches!(kind, InstallKind::Nsis)
}

pub fn nsis_marker_filename() -> &'static str {
    NSIS_MARKER
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    #[test]
    fn nsis_marker_enables_auto_install() {
        let dir = std::env::temp_dir().join("ainews-install-kind-nsis");
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        fs::write(dir.join(NSIS_MARKER), "nsis\n").unwrap();
        assert_eq!(detect_install_kind(&dir), InstallKind::Nsis);
        assert!(allows_auto_install(InstallKind::Nsis));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn missing_marker_is_portable() {
        let dir = std::env::temp_dir().join("ainews-install-kind-portable");
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        assert_eq!(detect_install_kind(&dir), InstallKind::Portable);
        assert!(!allows_auto_install(InstallKind::Portable));
        let _ = fs::remove_dir_all(&dir);
    }
}
