//! Run a program with NUL-separated arguments from a `Buf`.

use crate::buf::buf_bytes;
use crate::strings::str_bytes;
use std::os::raw::c_char;

/// `exec(path, args)` for the self-host driver.
///
/// `path` is a Krait `str`. `args` is a byte buffer of extra arguments,
/// separated by NUL. The process image is `path`; these bytes are argv[1..].
#[no_mangle]
pub extern "C" fn krait_exec(path: *const u8, argv_slot: *const *mut u8) -> i32 {
    let Some(program) = krait_text(path) else {
        return 127;
    };
    if program.is_empty() {
        return 127;
    }
    let Ok(args) = split_args(&buf_bytes(argv_slot)) else {
        return 127;
    };
    spawn(&program, &args)
}

fn spawn(program: &str, args: &[String]) -> i32 {
    let mut owned = Vec::with_capacity(args.len() + 1);
    let Ok(argv0) = std::ffi::CString::new(program) else {
        return 127;
    };
    owned.push(argv0);
    for arg in args {
        let Ok(text) = std::ffi::CString::new(arg.as_str()) else {
            return 127;
        };
        owned.push(text);
    }
    let mut argv: Vec<*mut c_char> = owned.iter().map(|s| s.as_ptr() as *mut c_char).collect();
    argv.push(std::ptr::null_mut());
    let mut pid = 0i32;
    let rc = posix_spawnp(
        &mut pid,
        owned[0].as_ptr(),
        std::ptr::null(),
        std::ptr::null(),
        argv.as_ptr(),
        environ,
    );
    if rc != 0 {
        return 127;
    }
    let mut status = 0i32;
    if waitpid(pid, &mut status, 0) < 0 {
        return 127;
    }
    if status & 0x7f == 0 {
        (status >> 8) & 0xff
    } else {
        1
    }
}

unsafe extern "C" {
    safe static environ: *mut *mut c_char;
    safe fn posix_spawnp(
        pid: *mut i32,
        path: *const c_char,
        file_actions: *const u8,
        attrp: *const u8,
        argv: *const *mut c_char,
        envp: *mut *mut c_char,
    ) -> i32;
    safe fn waitpid(pid: i32, status: *mut i32, options: i32) -> i32;
}

fn krait_text(ptr: *const u8) -> Option<String> {
    let bytes = unsafe { str_bytes(ptr) };
    std::str::from_utf8(bytes).ok().map(str::to_string)
}

fn split_args(bytes: &[u8]) -> Result<Vec<String>, ()> {
    let mut out = Vec::new();
    let mut start = 0usize;
    for (i, byte) in bytes.iter().enumerate() {
        if *byte != 0 {
            continue;
        }
        push_arg(&mut out, &bytes[start..i])?;
        start = i + 1;
    }
    if start < bytes.len() {
        push_arg(&mut out, &bytes[start..])?;
    }
    Ok(out)
}

fn push_arg(out: &mut Vec<String>, bytes: &[u8]) -> Result<(), ()> {
    if bytes.is_empty() {
        return Ok(());
    }
    out.push(std::str::from_utf8(bytes).map_err(|_| ())?.to_string());
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::buf::{krait_buf_new, krait_buf_push};
    use crate::strings::pack_str;
    fn pack_args(parts: &[&[u8]]) -> *mut u8 {
        let slot = krait_buf_new();
        let mut ptr = slot;
        for part in parts {
            for byte in *part {
                krait_buf_push(&mut ptr, *byte);
            }
            krait_buf_push(&mut ptr, 0);
        }
        slot
    }

    #[test]
    fn exec_true_returns_zero_and_missing_program_returns_127() {
        let ok = pack_str(b"/bin/true");
        let slot = krait_buf_new();
        assert_eq!(krait_exec(ok, &slot), 0);
        let via_path = pack_str(b"true");
        assert_eq!(krait_exec(via_path, &slot), 0);
        let missing = pack_str(b"/tmp/krait-exec-missing-program");
        assert_eq!(krait_exec(missing, &slot), 127);
        let empty = pack_str(b"");
        assert_eq!(krait_exec(empty, &slot), 127);
    }

    #[test]
    fn exec_passes_nul_separated_arguments() {
        let program = pack_str(b"/bin/sh");
        let script = b"if [ \"$1\" = ok ]; then exit 0; else exit 9; fi";
        let ok_args = pack_args(&[b"-c", script, b"sh", b"ok"]);
        let bad_args = pack_args(&[b"-c", script, b"sh", b"no"]);
        assert_eq!(krait_exec(program, &ok_args), 0);
        assert_eq!(krait_exec(program, &bad_args), 9);
    }
}
