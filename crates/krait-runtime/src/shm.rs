//! POSIX shared-memory segments for inter-process tensor exchange.

use crate::MapError;
use std::os::raw::c_char;

pub struct ShmSegment {
    pub name: String,
    pub ptr: *mut u8,
    pub len: usize,
    pub owner: bool,
}

/// Ownership contract: the creator owns unlink; mappers only unmap.
pub fn create(name: &str, len: usize) -> Result<ShmSegment, MapError> {
    map_shm(name, len, true)
}

pub fn open(name: &str, len: usize) -> Result<ShmSegment, MapError> {
    map_shm(name, len, false)
}

fn map_shm(name: &str, len: usize, owner: bool) -> Result<ShmSegment, MapError> {
    extern "C" {
        fn shm_open(name: *const c_char, oflag: i32, mode: u32) -> i32;
        fn ftruncate(fd: i32, len: i64) -> i32;
        fn mmap(addr: *mut u8, len: usize, prot: i32, flags: i32, fd: i32, off: i64) -> *mut u8;
        fn close(fd: i32) -> i32;
        fn shm_unlink(name: *const c_char) -> i32;
    }
    let cname = std::ffi::CString::new(name).map_err(|e| MapError::Io(e.to_string()))?;
    let flags = if owner { 0o102 } else { 0o2 }; // O_CREAT|O_RDWR or O_RDWR
    let fd = unsafe { shm_open(cname.as_ptr(), flags, 0o600) };
    if fd < 0 {
        return Err(MapError::Io("shm_open failed".into()));
    }
    if owner {
        unsafe {
            ftruncate(fd, len as i64);
        }
    }
    let ptr = unsafe { mmap(std::ptr::null_mut(), len, 1 | 2, 1, fd, 0) }; // MAP_SHARED=1
    unsafe {
        close(fd);
    }
    if ptr.is_null() || ptr as isize == -1 {
        if owner {
            unsafe {
                shm_unlink(cname.as_ptr());
            }
        }
        return Err(MapError::Io("shm mmap failed".into()));
    }
    Ok(ShmSegment {
        name: name.into(),
        ptr,
        len,
        owner,
    })
}

impl Drop for ShmSegment {
    fn drop(&mut self) {
        extern "C" {
            fn munmap(addr: *mut u8, len: usize) -> i32;
            fn shm_unlink(name: *const c_char) -> i32;
        }
        unsafe {
            munmap(self.ptr, self.len);
            if self.owner {
                if let Ok(c) = std::ffi::CString::new(self.name.as_str()) {
                    shm_unlink(c.as_ptr());
                }
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn shm_name_pointer_is_c_char() {
        let name = std::ffi::CString::new("krait-shm").unwrap();
        let ptr: *const c_char = name.as_ptr();
        assert!(!ptr.is_null());
        assert_eq!(
            unsafe { std::ffi::CStr::from_ptr(ptr) }.to_bytes(),
            b"krait-shm"
        );
    }
}
