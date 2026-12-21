//! Process arguments captured at startup for self-host compiler drivers.

use crate::strings::pack_str;
use std::sync::Mutex;

static ARGS: Mutex<Vec<Vec<u8>>> = Mutex::new(Vec::new());

#[no_mangle]
pub extern "C" fn krait_args_init(argc: i32, argv: *const *const u8) {
    let mut args = Vec::new();
    if !argv.is_null() && argc > 0 {
        for i in 0..argc as usize {
            let ptr = unsafe { *argv.add(i) };
            if ptr.is_null() {
                args.push(Vec::new());
            } else {
                let cstr = unsafe { std::ffi::CStr::from_ptr(ptr as *const std::os::raw::c_char) };
                args.push(cstr.to_bytes().to_vec());
            }
        }
    }
    *ARGS.lock().unwrap_or_else(|e| e.into_inner()) = args;
}

#[no_mangle]
pub extern "C" fn krait_arg_count() -> u64 {
    ARGS.lock().unwrap_or_else(|e| e.into_inner()).len() as u64
}

#[no_mangle]
pub extern "C" fn krait_arg(index: u64) -> *mut u8 {
    let args = ARGS.lock().unwrap_or_else(|e| e.into_inner());
    match args.get(index as usize) {
        Some(bytes) => pack_str(bytes),
        None => pack_str(&[]),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::strings::str_bytes;

    #[test]
    fn args_init_count_and_index() {
        let a0 = std::ffi::CString::new("kraitc").unwrap();
        let a1 = std::ffi::CString::new("hello").unwrap();
        let argv = [a0.as_ptr() as *const u8, a1.as_ptr() as *const u8];
        krait_args_init(2, argv.as_ptr());
        assert_eq!(krait_arg_count(), 2);
        unsafe {
            assert_eq!(str_bytes(krait_arg(1)), b"hello");
            assert_eq!(str_bytes(krait_arg(9)), b"");
        }
    }
}
