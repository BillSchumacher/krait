use krait_ports::FileSystemPort;
use std::fs;
use std::path::Path;

pub struct OsFileSystem;

impl FileSystemPort for OsFileSystem {
    fn read_to_string(&self, path: &Path) -> Result<String, String> {
        fs::read_to_string(path).map_err(|e| e.to_string())
    }
    fn write_string(&self, path: &Path, contents: &str) -> Result<(), String> {
        if let Some(parent) = path.parent() {
            fs::create_dir_all(parent).map_err(|e| e.to_string())?;
        }
        fs::write(path, contents).map_err(|e| e.to_string())
    }
    fn exists(&self, path: &Path) -> bool {
        path.exists()
    }
}
