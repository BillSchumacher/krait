//! Checked C callback trampolines: validate, save float state, catch panics.

use crate::float::{restore_float_state, save_float_state};

pub type CCallback = extern "C" fn(i32) -> i32;

pub fn invoke_callback(cb: CCallback, arg: i32, require_nonneg: bool) -> Result<i32, i32> {
    if require_nonneg && arg < 0 {
        return Err(-2);
    }
    let saved = save_float_state();
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| cb(arg)));
    restore_float_state(saved);
    match result {
        Ok(v) => Ok(v),
        Err(_) => Err(-1),
    }
}

#[no_mangle]
pub extern "C" fn krait_invoke_callback(cb: CCallback, arg: i32) -> i32 {
    invoke_callback(cb, arg, true).unwrap_or(-1)
}
