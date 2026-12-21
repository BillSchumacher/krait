use sha2::{Digest, Sha256};
use std::fs;
use std::path::{Path, PathBuf};

/// Incremental object cache keyed by content hash of function IR + options.
pub struct ObjectCache {
    pub dir: PathBuf,
}

impl ObjectCache {
    pub fn new(dir: impl Into<PathBuf>) -> Self {
        Self { dir: dir.into() }
    }

    pub fn key(parts: &[&str]) -> String {
        let mut h = Sha256::new();
        for p in parts {
            h.update(p.as_bytes());
            h.update([0]);
        }
        format!("{:x}", h.finalize())
    }

    pub fn lookup(&self, key: &str) -> Option<PathBuf> {
        let p = self.dir.join(format!("{key}.o"));
        if p.exists() {
            Some(p)
        } else {
            None
        }
    }

    pub fn store(&self, key: &str, object: &Path) -> std::io::Result<PathBuf> {
        fs::create_dir_all(&self.dir)?;
        let dest = self.dir.join(format!("{key}.o"));
        fs::copy(object, &dest)?;
        Ok(dest)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn cache_key_is_stable() {
        let a = ObjectCache::key(&["fn", "O0", "proved"]);
        let b = ObjectCache::key(&["fn", "O0", "proved"]);
        assert_eq!(a, b);
        assert_ne!(a, ObjectCache::key(&["fn", "O0", "unproved"]));
    }
}
