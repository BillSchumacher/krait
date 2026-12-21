//! C ABI surface linked into Krait binaries and cdylibs.

use crate::float::{
    restore_float_state, save_float_state, set_ftz_daz, set_rounding, FloatState, Rounding,
};

#[no_mangle]
pub extern "C" fn krait_save_float_state() -> u64 {
    save_float_state().0
}

#[no_mangle]
pub extern "C" fn krait_restore_float_state(bits: u64) {
    restore_float_state(FloatState(bits));
}

#[no_mangle]
pub extern "C" fn krait_set_ftz_daz(enable: i32) {
    set_ftz_daz(enable != 0);
}

#[no_mangle]
pub extern "C" fn krait_set_rounding(mode: i32) {
    let rounding = match mode {
        1 => Rounding::Down,
        2 => Rounding::Up,
        3 => Rounding::TowardZero,
        _ => Rounding::NearestEven,
    };
    set_rounding(rounding);
}

#[no_mangle]
pub extern "C" fn krait_get_mxcsr() -> u32 {
    save_float_state().0 as u32
}

#[no_mangle]
pub extern "C" fn krait_set_mxcsr(v: u32) {
    restore_float_state(FloatState(v as u64));
}

#[no_mangle]
pub extern "C" fn krait_get_fpcr() -> u64 {
    save_float_state().0
}

#[no_mangle]
pub extern "C" fn krait_set_fpcr(v: u64) {
    restore_float_state(FloatState(v));
}

#[no_mangle]
pub extern "C" fn krait_boundary_fail(code: i32) -> i32 {
    code
}
