//! Krait Phase 2 systems runtime.

pub mod alloc;
pub mod args;
pub mod atomic;
pub mod buf;
pub mod c_api;
pub mod exec;
pub mod ffi;
pub mod float;
pub mod fp8;
pub mod mmap;
pub mod numa;
pub mod safetensors;
pub mod shm;
pub mod strings;

pub use alloc::{Arena, SegmentAllocator};
pub use atomic::{AtomicI64, Ordering};
pub use mmap::{MappedFile, MappedSlice};
pub use safetensors::{load_safetensors, SafeTensorFile};

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum MapError {
    Io(String),
    Fault,
    Bounds,
}
