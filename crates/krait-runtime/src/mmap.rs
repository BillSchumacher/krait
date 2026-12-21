use crate::MapError;

use std::fs::{File, OpenOptions};
use std::os::unix::io::AsRawFd;
use std::path::Path;

extern "C" {
    fn krait_fault_scope_begin() -> i32;
    fn krait_fault_scope_end();
    fn krait_fault_occurred() -> i32;
    fn mmap(addr: *mut u8, len: usize, prot: i32, flags: i32, fd: i32, off: i64) -> *mut u8;
    fn munmap(addr: *mut u8, len: usize) -> i32;
    fn mlock(addr: *const u8, len: usize) -> i32;
    fn munlock(addr: *const u8, len: usize) -> i32;
    fn madvise(addr: *mut u8, len: usize, advice: i32) -> i32;
    fn mprotect(addr: *mut u8, len: usize, prot: i32) -> i32;
}

const PROT_READ: i32 = 1;
const PROT_WRITE: i32 = 2;
const MAP_PRIVATE: i32 = 2;
#[cfg(target_os = "linux")]
const MAP_ANONYMOUS: i32 = 32;
#[cfg(target_os = "macos")]
const MAP_ANONYMOUS: i32 = 0x1000;
#[cfg(not(any(target_os = "linux", target_os = "macos")))]
const MAP_ANONYMOUS: i32 = 32;

pub struct MappedFile {
    ptr: *mut u8,
    len: usize,
    sealed: bool,
    _file: Option<File>,
}

pub struct MappedSlice<'a, T> {
    file: &'a MappedFile,
    start: usize,
    len: usize,
    _marker: std::marker::PhantomData<T>,
}

impl MappedFile {
    pub fn open_read_only(path: &Path) -> Result<Self, MapError> {
        let file = File::open(path).map_err(|e| MapError::Io(e.to_string()))?;
        Self::map_file(file, false)
    }

    pub fn open_direct(path: &Path) -> Result<Self, MapError> {
        let mut opts = OpenOptions::new();
        opts.read(true);
        #[cfg(target_os = "linux")]
        {
            use std::os::unix::fs::OpenOptionsExt;
            opts.custom_flags(0o40000); // O_DIRECT
        }
        let file = opts
            .open(path)
            .or_else(|_| File::open(path))
            .map_err(|e| MapError::Io(e.to_string()))?;
        Self::map_file(file, true)
    }

    fn map_file(file: File, _direct: bool) -> Result<Self, MapError> {
        let len = file
            .metadata()
            .map_err(|e| MapError::Io(e.to_string()))?
            .len() as usize;
        let map_len = len.max(1);
        let ptr = unsafe {
            mmap(
                std::ptr::null_mut(),
                map_len,
                PROT_READ,
                MAP_PRIVATE,
                file.as_raw_fd(),
                0,
            )
        };
        if ptr.is_null() || ptr as isize == -1 {
            return Err(MapError::Io("mmap failed".into()));
        }
        Ok(Self {
            ptr,
            len,
            sealed: false,
            _file: Some(file),
        })
    }

    pub fn sealed_copy(bytes: &[u8]) -> Result<Self, MapError> {
        #[cfg(target_os = "linux")]
        {
            if let Ok(sealed) = seal_memfd(bytes) {
                return Ok(sealed);
            }
        }
        let len = bytes.len().max(1);
        let ptr = unsafe {
            mmap(
                std::ptr::null_mut(),
                len,
                PROT_READ | PROT_WRITE,
                MAP_PRIVATE | MAP_ANONYMOUS,
                -1,
                0,
            )
        };
        if ptr.is_null() || ptr as isize == -1 {
            return Err(MapError::Io("anon mmap failed".into()));
        }
        unsafe { std::ptr::copy_nonoverlapping(bytes.as_ptr(), ptr, bytes.len()) };
        let _ = unsafe { mprotect(ptr, len, PROT_READ) };
        Ok(Self {
            ptr,
            len: bytes.len(),
            sealed: true,
            _file: None,
        })
    }

    pub fn len(&self) -> usize {
        self.len
    }

    pub fn is_empty(&self) -> bool {
        self.len == 0
    }

    pub fn slice(&self, start: usize, len: usize) -> Result<MappedSlice<'_, u8>, MapError> {
        if start.saturating_add(len) > self.len {
            return Err(MapError::Bounds);
        }
        Ok(MappedSlice {
            file: self,
            start,
            len,
            _marker: std::marker::PhantomData,
        })
    }

    pub fn bytes(&self) -> Result<Vec<u8>, MapError> {
        self.copy_range(0, self.len)
    }

    pub fn copy_range(&self, start: usize, len: usize) -> Result<Vec<u8>, MapError> {
        let slice = self.slice(start, len)?;
        let mut dst = vec![0u8; len];
        slice.try_copy_to(&mut dst)?;
        Ok(dst)
    }

    pub fn mlock(&self) -> Result<(), MapError> {
        let rc = unsafe { mlock(self.ptr, self.len.max(1)) };
        if rc == 0 {
            Ok(())
        } else {
            Err(MapError::Io("mlock failed".into()))
        }
    }

    pub fn munlock(&self) -> Result<(), MapError> {
        let rc = unsafe { munlock(self.ptr, self.len.max(1)) };
        if rc == 0 {
            Ok(())
        } else {
            Err(MapError::Io("munlock failed".into()))
        }
    }

    pub fn madvise_prefetch(&self) -> Result<(), MapError> {
        let rc = unsafe { madvise(self.ptr, self.len.max(1), 3) };
        if rc == 0 {
            Ok(())
        } else {
            Err(MapError::Io("madvise failed".into()))
        }
    }

    pub fn mprotect_read(&self) -> Result<(), MapError> {
        let rc = unsafe { mprotect(self.ptr, self.len.max(1), PROT_READ) };
        if rc == 0 {
            Ok(())
        } else {
            Err(MapError::Io("mprotect failed".into()))
        }
    }
}

impl Drop for MappedFile {
    fn drop(&mut self) {
        if !self.ptr.is_null() {
            unsafe {
                munmap(self.ptr, self.len.max(1));
            }
        }
    }
}

impl<'a> MappedSlice<'a, u8> {
    pub fn len(&self) -> usize {
        self.len
    }

    pub fn is_sealed(&self) -> bool {
        self.file.sealed
    }

    pub fn get(&self, i: usize) -> Result<u8, MapError> {
        if !self.file.sealed {
            return Err(MapError::Io(
                "unsealed mapping requires fault-aware access".into(),
            ));
        }
        if i >= self.len {
            return Err(MapError::Bounds);
        }
        Ok(unsafe { *self.file.ptr.add(self.start + i) })
    }

    pub fn try_copy_to(&self, dst: &mut [u8]) -> Result<(), MapError> {
        if dst.len() != self.len {
            return Err(MapError::Bounds);
        }
        unsafe {
            if krait_fault_scope_begin() == 0 {
                std::ptr::copy_nonoverlapping(
                    self.file.ptr.add(self.start),
                    dst.as_mut_ptr(),
                    self.len,
                );
                krait_fault_scope_end();
            } else {
                krait_fault_scope_end();
                return Err(MapError::Fault);
            }
            if krait_fault_occurred() != 0 {
                return Err(MapError::Fault);
            }
        }
        Ok(())
    }
}

#[cfg(target_os = "linux")]
fn seal_memfd(bytes: &[u8]) -> Result<MappedFile, MapError> {
    extern "C" {
        fn memfd_create(name: *const std::os::raw::c_char, flags: u32) -> i32;
        fn ftruncate(fd: i32, len: i64) -> i32;
        fn write(fd: i32, buf: *const u8, count: usize) -> isize;
        fn fcntl(fd: i32, cmd: i32, arg: i32) -> i32;
        fn close(fd: i32) -> i32;
    }
    const MFD_CLOEXEC: u32 = 1;
    const MFD_ALLOW_SEALING: u32 = 2;
    const F_ADD_SEALS: i32 = 1033;
    const F_SEAL_SHRINK: i32 = 0x0002;
    const F_SEAL_WRITE: i32 = 0x0008;
    let name = b"krait-sealed\0";
    let fd = unsafe {
        memfd_create(
            name.as_ptr() as *const std::os::raw::c_char,
            MFD_CLOEXEC | MFD_ALLOW_SEALING,
        )
    };
    if fd < 0 {
        return Err(MapError::Io("memfd_create failed".into()));
    }
    let len = bytes.len().max(1);
    unsafe {
        if ftruncate(fd, len as i64) != 0 {
            close(fd);
            return Err(MapError::Io("ftruncate failed".into()));
        }
        if !bytes.is_empty() && write(fd, bytes.as_ptr(), bytes.len()) < 0 {
            close(fd);
            return Err(MapError::Io("memfd write failed".into()));
        }
        let _ = fcntl(fd, F_ADD_SEALS, F_SEAL_SHRINK | F_SEAL_WRITE);
        let ptr = mmap(std::ptr::null_mut(), len, PROT_READ, MAP_PRIVATE, fd, 0);
        close(fd);
        if ptr.is_null() || ptr as isize == -1 {
            return Err(MapError::Io("sealed mmap failed".into()));
        }
        Ok(MappedFile {
            ptr,
            len: bytes.len(),
            sealed: true,
            _file: None,
        })
    }
}
