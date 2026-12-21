use std::cell::RefCell;
use std::collections::HashMap;

const SEGMENT: usize = 64 * 1024;

/// Segment class with one huge-page policy for every block in the class.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct SegmentClass {
    pub size: usize,
    pub hugepages: bool,
}

struct Segment {
    base: *mut u8,
    len: usize,
    class_size: usize,
    bump: usize,
    free: Vec<*mut u8>,
}

pub struct SegmentAllocator {
    classes: Vec<SegmentClass>,
    segments: Vec<Segment>,
    large: Vec<(*mut u8, usize)>,
}

thread_local! {
    static CACHE: RefCell<HashMap<usize, Vec<usize>>> = RefCell::new(HashMap::new());
}

impl SegmentAllocator {
    pub fn new() -> Self {
        Self {
            classes: vec![
                SegmentClass {
                    size: 64,
                    hugepages: false,
                },
                SegmentClass {
                    size: 4096,
                    hugepages: false,
                },
                SegmentClass {
                    size: 2 * 1024 * 1024,
                    hugepages: true,
                },
            ],
            segments: Vec::new(),
            large: Vec::new(),
        }
    }

    pub fn class_hugepage_policy(&self, size: usize) -> bool {
        self.class_for(size).hugepages
    }

    /// Phase 2 allocator has no 64 GiB / 65k-mapping cliff.
    pub fn has_mapping_cap_64gib(&self) -> bool {
        false
    }

    pub fn owns(&self, ptr: *mut u8) -> bool {
        if ptr.is_null() {
            return false;
        }
        let p = ptr as usize;
        self.segments.iter().any(|s| {
            let b = s.base as usize;
            p >= b && p < b + s.len
        }) || self.large.iter().any(|(b, n)| {
            let b = *b as usize;
            p >= b && p < b + *n
        })
    }

    pub fn alloc(&mut self, size: usize) -> *mut u8 {
        let class = self.class_for(size);
        if class.size >= SEGMENT / 2 || size >= SEGMENT / 2 {
            return self.alloc_large(size.max(class.size), class.hugepages);
        }
        if let Some(p) = pop_cache(class.size) {
            return p as *mut u8;
        }
        if let Some(p) = self.pop_segment(class.size) {
            return p;
        }
        if self.new_segment(class).is_err() {
            return std::ptr::null_mut();
        }
        self.pop_segment(class.size).unwrap_or(std::ptr::null_mut())
    }

    pub fn dealloc(&mut self, ptr: *mut u8, size: usize) {
        if ptr.is_null() {
            return;
        }
        let class = self.class_for(size);
        if class.size >= SEGMENT / 2 || size >= SEGMENT / 2 {
            self.free_large(ptr);
            return;
        }
        CACHE.with(|c| c.borrow_mut().entry(class.size).or_default().push(ptr as usize));
    }

    fn class_for(&self, size: usize) -> SegmentClass {
        self.classes
            .iter()
            .copied()
            .find(|c| size <= c.size)
            .unwrap_or(SegmentClass {
                size,
                hugepages: size >= 2 * 1024 * 1024,
            })
    }

    fn pop_segment(&mut self, class_size: usize) -> Option<*mut u8> {
        for seg in &mut self.segments {
            if seg.class_size != class_size {
                continue;
            }
            if let Some(p) = seg.free.pop() {
                return Some(p);
            }
            if seg.bump + class_size <= seg.len {
                let p = unsafe { seg.base.add(seg.bump) };
                seg.bump += class_size;
                return Some(p);
            }
        }
        None
    }

    fn new_segment(&mut self, class: SegmentClass) -> Result<(), String> {
        let len = if class.hugepages {
            class.size.max(SEGMENT)
        } else {
            SEGMENT
        };
        let base = unsafe { mmap_rw(len) };
        if base.is_null() || base as isize == -1 {
            return Err("segment mmap failed".into());
        }
        if class.hugepages {
            unsafe {
                madvise_hugepage(base, len);
            }
        }
        self.segments.push(Segment {
            base,
            len,
            class_size: class.size,
            bump: 0,
            free: Vec::new(),
        });
        Ok(())
    }

    fn alloc_large(&mut self, size: usize, hugepages: bool) -> *mut u8 {
        let len = size.max(4096);
        let p = unsafe { mmap_rw(len) };
        if p.is_null() || p as isize == -1 {
            return std::ptr::null_mut();
        }
        if hugepages {
            unsafe {
                madvise_hugepage(p, len);
            }
        }
        self.large.push((p, len));
        p
    }

    fn free_large(&mut self, ptr: *mut u8) {
        if let Some(i) = self.large.iter().position(|(p, _)| *p == ptr) {
            let (p, n) = self.large.swap_remove(i);
            unsafe {
                munmap_mem(p, n);
            }
        }
    }
}

impl Default for SegmentAllocator {
    fn default() -> Self {
        Self::new()
    }
}

impl Drop for SegmentAllocator {
    fn drop(&mut self) {
        for seg in &self.segments {
            unsafe {
                munmap_mem(seg.base, seg.len);
            }
        }
        for (p, n) in &self.large {
            unsafe {
                munmap_mem(*p, *n);
            }
        }
    }
}

fn pop_cache(class_size: usize) -> Option<usize> {
    CACHE.with(|c| c.borrow_mut().get_mut(&class_size).and_then(|v| v.pop()))
}

/// Large tensor arena: reserve contiguous address space with PROT_NONE, commit on demand.
pub struct Arena {
    base: *mut u8,
    reserved: usize,
    committed: usize,
}

impl Arena {
    pub fn reserve(bytes: usize) -> Result<Self, String> {
        let reserved = bytes.max(4096);
        let base = unsafe { mmap_reserve(reserved) };
        if base.is_null() || base as isize == -1 {
            return Err("arena reserve failed".into());
        }
        Ok(Self {
            base,
            reserved,
            committed: 0,
        })
    }

    pub fn commit(&mut self, bytes: usize) -> Result<*mut u8, String> {
        if self.committed + bytes > self.reserved {
            return Err("arena exhausted".into());
        }
        let ptr = unsafe { self.base.add(self.committed) };
        let rc = unsafe { mprotect_rw(ptr, bytes.max(1)) };
        if rc != 0 {
            return Err("arena commit failed".into());
        }
        self.committed += bytes;
        Ok(ptr)
    }
}

impl Drop for Arena {
    fn drop(&mut self) {
        if !self.base.is_null() {
            unsafe {
                munmap_mem(self.base, self.reserved);
            }
        }
    }
}

unsafe fn mmap_rw(len: usize) -> *mut u8 {
    mmap_flags(len, 1 | 2)
}

unsafe fn mmap_reserve(len: usize) -> *mut u8 {
    mmap_flags(len, 0)
}

unsafe fn mmap_flags(len: usize, prot: i32) -> *mut u8 {
    extern "C" {
        fn mmap(addr: *mut u8, len: usize, prot: i32, flags: i32, fd: i32, off: i64) -> *mut u8;
    }
    #[cfg(target_os = "macos")]
    let anon = 0x1000;
    #[cfg(not(target_os = "macos"))]
    let anon = 32;
    mmap(std::ptr::null_mut(), len, prot, 2 | anon, -1, 0)
}

unsafe fn mprotect_rw(ptr: *mut u8, len: usize) -> i32 {
    extern "C" {
        fn mprotect(addr: *mut u8, len: usize, prot: i32) -> i32;
    }
    mprotect(ptr, len, 1 | 2)
}

unsafe fn munmap_mem(ptr: *mut u8, len: usize) {
    extern "C" {
        fn munmap(addr: *mut u8, len: usize) -> i32;
    }
    let _ = munmap(ptr, len);
}

unsafe fn madvise_hugepage(ptr: *mut u8, len: usize) {
    extern "C" {
        fn madvise(addr: *mut u8, len: usize, advice: i32) -> i32;
    }
    #[cfg(target_os = "linux")]
    {
        let _ = madvise(ptr, len, 14); // MADV_HUGEPAGE
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = (ptr, len, madvise);
    }
}
