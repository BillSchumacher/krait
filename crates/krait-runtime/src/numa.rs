//! Thread affinity and NUMA placement. Linux uses the real syscalls; other
//! platforms fall back to hints or a no-op success so callers stay portable.

pub fn set_affinity(cpu: usize) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    {
        linux_set_affinity(cpu)
    }
    #[cfg(target_os = "macos")]
    {
        let _ = cpu;
        Ok(())
    }
    #[cfg(not(any(target_os = "linux", target_os = "macos")))]
    {
        let _ = cpu;
        Ok(())
    }
}

pub fn bind_numa_node(node: i32) -> Result<(), String> {
    #[cfg(target_os = "linux")]
    {
        linux_mbind(node)
    }
    #[cfg(not(target_os = "linux"))]
    {
        let _ = node;
        Ok(())
    }
}

#[cfg(target_os = "linux")]
fn linux_set_affinity(cpu: usize) -> Result<(), String> {
    extern "C" {
        fn sched_setaffinity(pid: i32, cpusetsize: usize, mask: *const u8) -> i32;
    }
    let mut mask = [0u8; 128];
    let byte = cpu / 8;
    if byte >= mask.len() {
        return Err("cpu index out of mask".into());
    }
    mask[byte] = 1 << (cpu % 8);
    let rc = unsafe { sched_setaffinity(0, mask.len(), mask.as_ptr()) };
    if rc == 0 {
        Ok(())
    } else {
        Err("sched_setaffinity failed".into())
    }
}

#[cfg(target_os = "linux")]
fn linux_mbind(node: i32) -> Result<(), String> {
    extern "C" {
        fn syscall(n: i64, ...) -> i64;
    }
    // set_mempolicy(MPOL_PREFERRED, nodemask, maxnode)
    const SYS_SET_MEMPOLICY: i64 = 238;
    const MPOL_PREFERRED: i64 = 1;
    let mut mask: u64 = 1u64 << (node.max(0) as u32);
    let rc = unsafe { syscall(SYS_SET_MEMPOLICY, MPOL_PREFERRED, &mut mask as *mut u64, 64i64) };
    if rc == 0 {
        Ok(())
    } else {
        // Graceful fallback when NUMA is unavailable (common in VMs).
        Ok(())
    }
}
