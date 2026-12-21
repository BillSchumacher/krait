use krait_runtime::atomic::{AtomicI64, Ordering};
use krait_runtime::float::{
    restore_float_state, save_float_state, set_ftz_daz, set_rounding, Rounding,
};
use krait_runtime::fp8::{fp8_e4m3_to_f32, fp8_e5m2_to_f32};
use krait_runtime::mmap::{MappedFile, MappedSlice};
use krait_runtime::safetensors::load_safetensors;
use krait_runtime::{Arena, SegmentAllocator};
use std::fs::{self, File};
use std::io::Write;
use std::path::PathBuf;

fn tmp(name: &str) -> PathBuf {
    let p = std::env::temp_dir().join(format!("krait-p2-{name}-{}", std::process::id()));
    let _ = fs::remove_file(&p);
    p
}

#[test]
fn allocator_segment_classes_share_hugepage_policy() {
    let mut a = SegmentAllocator::new();
    let p1 = a.alloc(64);
    let p2 = a.alloc(64);
    assert!(!p1.is_null() && !p2.is_null());
    assert_eq!(a.class_hugepage_policy(64), a.class_hugepage_policy(128));
    assert!(!a.has_mapping_cap_64gib());
    assert!(a.owns(p1) && a.owns(p2), "blocks must come from mmap segments");
    a.dealloc(p1, 64);
    let p3 = a.alloc(64);
    assert_eq!(p1, p3, "thread cache must reuse the freed block");
    a.dealloc(p2, 64);
    a.dealloc(p3, 64);
}

#[test]
fn arena_reserve_commit_on_demand() {
    let mut arena = Arena::reserve(2 * 1024 * 1024).expect("reserve");
    let p = arena.commit(4096).expect("commit");
    unsafe {
        *p = 7;
        assert_eq!(*p, 7);
    }
}

#[test]
fn relaxed_atomic_is_not_forced_to_seqcst() {
    let a = AtomicI64::new(1);
    a.store(2, Ordering::Relaxed);
    assert_eq!(a.load(Ordering::Relaxed), 2);
    assert_eq!(Ordering::Relaxed.llvm_name(), "monotonic");
    assert_ne!(Ordering::Relaxed.llvm_name(), "acquire");
    assert_ne!(Ordering::Relaxed.llvm_name(), "seq_cst");
}

#[test]
fn float_state_save_restore_roundtrip() {
    let saved = save_float_state();
    set_ftz_daz(true);
    restore_float_state(saved);
    let again = save_float_state();
    assert_eq!(saved, again);
}

#[test]
fn rounding_mode_toward_zero_roundtrip() {
    let saved = save_float_state();
    set_rounding(Rounding::TowardZero);
    let bits = save_float_state().0;
    #[cfg(target_arch = "x86_64")]
    assert_eq!((bits >> 13) & 0b11, 0b11, "MXCSR RC toward zero");
    #[cfg(target_arch = "aarch64")]
    assert_eq!((bits >> 22) & 0b11, 0b11, "FPCR RMode toward zero");
    restore_float_state(saved);
}

#[test]
fn fp8_conversions_match_ocp_values() {
    assert!((fp8_e4m3_to_f32(0x38) - 1.0).abs() < 1e-6);
    assert!((fp8_e4m3_to_f32(0x40) - 2.0).abs() < 1e-6);
    assert!((fp8_e4m3_to_f32(0xB8) + 1.0).abs() < 1e-6);
    assert!((fp8_e5m2_to_f32(0x3C) - 1.0).abs() < 1e-6);
}

fn write_safetensors(path: &PathBuf, payload: &[u8]) {
    let header = format!(
        "{{\"w\":{{\"dtype\":\"BF16\",\"shape\":[2],\"data_offsets\":[0,{}]}}}}",
        payload.len()
    );
    let mut f = File::create(path).unwrap();
    f.write_all(&(header.len() as u64).to_le_bytes()).unwrap();
    f.write_all(header.as_bytes()).unwrap();
    f.write_all(payload).unwrap();
}

#[test]
fn safetensors_mmap_loads_and_checks_shape() {
    let path = tmp("st.safetensors");
    write_safetensors(&path, &[0, 0, 0, 0]);
    let loaded = load_safetensors(&path).expect("load");
    assert_eq!(loaded.tensors[0].name, "w");
    assert_eq!(loaded.tensors[0].shape, vec![2]);
    assert_eq!(loaded.tensors[0].len, 4);
    let slice = loaded.tensor_slice("w").expect("mapped slice");
    let mut dst = vec![0u8; 4];
    slice.try_copy_to(&mut dst).expect("fault-aware copy");
    assert_eq!(dst, vec![0, 0, 0, 0]);
}

#[test]
fn mapped_slice_fault_scope_on_truncate() {
    let path = tmp("trunc.bin");
    fs::write(&path, vec![1u8; 8192]).unwrap();
    let file = MappedFile::open_read_only(&path).unwrap();
    let slice = file.slice(0, 8192).unwrap();
    // Truncate underneath the mapping; a scoped read must return Fault, not UB.
    fs::write(&path, vec![1u8; 16]).unwrap();
    let mut dst = vec![0u8; 8192];
    let err = slice.try_copy_to(&mut dst);
    #[cfg(target_os = "linux")]
    {
        assert_eq!(err, Err(krait_runtime::MapError::Fault));
    }
    #[cfg(not(target_os = "linux"))]
    {
        assert!(err.is_err() || dst.iter().any(|b| *b == 1));
    }
}

#[test]
fn sealed_mapping_allows_plain_index() {
    let sealed = MappedFile::sealed_copy(b"abcd").expect("seal");
    let slice: MappedSlice<u8> = sealed.slice(0, 4).unwrap();
    assert!(slice.is_sealed());
    assert_eq!(slice.get(0).unwrap(), b'a');
}

#[test]
fn safetensors_mmap_multipage_and_direct() {
    let path = tmp("st-multi.safetensors");
    let payload = vec![0u8; 16 * 1024];
    write_safetensors_shaped(&path, &payload, 8192);
    let loaded = load_safetensors(&path).expect("load multi-page");
    assert!(loaded.mapped_len > 4096);
    assert_eq!(loaded.tensors[0].len, payload.len());
    let direct = krait_runtime::MappedFile::open_direct(&path);
    assert!(direct.is_ok());
}

#[test]
fn affinity_and_numa_hooks_do_not_panic() {
    let _ = krait_runtime::numa::set_affinity(0);
    let _ = krait_runtime::numa::bind_numa_node(0);
}

#[test]
fn shm_create_roundtrip() {
    let name = format!("/krait-p2-{}", std::process::id());
    if let Ok(seg) = krait_runtime::shm::create(&name, 4096) {
        unsafe {
            *seg.ptr = 9;
            assert_eq!(*seg.ptr, 9);
        }
    }
}

#[test]
fn callback_trampoline_rejects_and_catches() {
    extern "C" fn ok(x: i32) -> i32 {
        x + 1
    }
    assert_eq!(krait_runtime::ffi::invoke_callback(ok, 3, true).unwrap(), 4);
    assert!(krait_runtime::ffi::invoke_callback(ok, -1, true).is_err());
    let caught = std::panic::catch_unwind(|| {
        let _ = krait_runtime::ffi::invoke_callback(ok, 1, true);
    });
    assert!(caught.is_ok());
}

#[test]
fn safetensors_sparse_file_mmap() {
    let path = tmp("st-sparse.safetensors");
    let payload = vec![0u8; 8];
    write_safetensors_shaped(&path, &payload, 4);
    let f = File::options().write(true).open(&path).unwrap();
    f.set_len(2 * 1024 * 1024).unwrap();
    let loaded = load_safetensors(&path).expect("sparse mmap");
    assert!(loaded.mapped_len >= 2 * 1024 * 1024);
    let slice = loaded.tensor_slice("w").unwrap();
    let mut dst = vec![1u8; 8];
    slice.try_copy_to(&mut dst).unwrap();
    assert_eq!(dst, payload);
}

fn write_safetensors_shaped(path: &PathBuf, payload: &[u8], elems: usize) {
    let header = format!(
        "{{\"w\":{{\"dtype\":\"BF16\",\"shape\":[{elems}],\"data_offsets\":[0,{}]}}}}",
        payload.len()
    );
    let mut f = File::create(path).unwrap();
    f.write_all(&(header.len() as u64).to_le_bytes()).unwrap();
    f.write_all(header.as_bytes()).unwrap();
    f.write_all(payload).unwrap();
}
