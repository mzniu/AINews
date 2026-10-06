use std::fs;
use std::path::Path;
use uuid::Uuid;

const DEVICE_ID_FILE: &str = "device_id";

pub fn read_or_create_device_id(user_data: &Path) -> Result<String, String> {
    fs::create_dir_all(user_data).map_err(|e| format!("无法创建数据目录: {e}"))?;
    let path = user_data.join(DEVICE_ID_FILE);
    if path.is_file() {
        let text = fs::read_to_string(&path).map_err(|e| format!("无法读取 device_id: {e}"))?;
        let id = text.trim();
        if Uuid::parse_str(id).is_ok() {
            return Ok(id.to_string());
        }
    }
    let id = Uuid::new_v4().to_string();
    fs::write(&path, format!("{id}\n")).map_err(|e| format!("无法写入 device_id: {e}"))?;
    Ok(id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn temp_user_data() -> std::path::PathBuf {
        let n = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos();
        std::env::temp_dir().join(format!("ainews-device-id-test-{n}"))
    }

    #[test]
    fn creates_and_reuses_device_id() {
        let dir = temp_user_data();
        let _ = fs::remove_dir_all(&dir);
        let a = read_or_create_device_id(&dir).expect("create");
        let b = read_or_create_device_id(&dir).expect("reuse");
        assert_eq!(a, b);
        assert!(Uuid::parse_str(&a).is_ok());
        let _ = fs::remove_dir_all(&dir);
    }
}
