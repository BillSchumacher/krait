//! Growable byte buffer used by self-host compiler stages.

struct KraitBuf {
    data: Vec<u8>,
}

#[no_mangle]
pub extern "C" fn krait_buf_new() -> *mut u8 {
    Box::into_raw(Box::new(KraitBuf { data: Vec::new() })) as *mut u8
}

unsafe fn slot_buf<'a>(slot: *mut *mut u8) -> Option<&'a mut KraitBuf> {
    if slot.is_null() {
        return None;
    }
    let ptr = unsafe { *slot } as *mut KraitBuf;
    if ptr.is_null() {
        None
    } else {
        Some(unsafe { &mut *ptr })
    }
}

#[no_mangle]
pub extern "C" fn krait_buf_push(slot: *mut *mut u8, byte: u8) {
    if let Some(buf) = unsafe { slot_buf(slot) } {
        buf.data.push(byte);
    }
}

#[no_mangle]
pub extern "C" fn krait_buf_len(slot: *const *mut u8) -> u64 {
    unsafe { slot_buf(slot as *mut *mut u8) }
        .map(|b| b.data.len() as u64)
        .unwrap_or(0)
}

#[no_mangle]
pub extern "C" fn krait_buf_str(slot: *const *mut u8) -> *mut u8 {
    let bytes = unsafe { slot_buf(slot as *mut *mut u8) }
        .map(|b| b.data.clone())
        .unwrap_or_default();
    crate::strings::pack_str(&bytes)
}

pub fn buf_bytes(slot: *const *mut u8) -> Vec<u8> {
    unsafe { slot_buf(slot as *mut *mut u8) }
        .map(|b| b.data.clone())
        .unwrap_or_default()
}

#[no_mangle]
pub extern "C" fn krait_buf_byte(slot: *const *mut u8, index: u64) -> u8 {
    unsafe { slot_buf(slot as *mut *mut u8) }
        .and_then(|b| b.data.get(index as usize).copied())
        .unwrap_or(0)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn buf_push_len_and_byte() {
        let ptr = krait_buf_new();
        let mut slot = ptr;
        krait_buf_push(&mut slot, 7);
        krait_buf_push(&mut slot, 9);
        assert_eq!(krait_buf_len(&slot), 2);
        assert_eq!(krait_buf_byte(&slot, 0), 7);
        assert_eq!(krait_buf_byte(&slot, 1), 9);
        assert_eq!(krait_buf_byte(&slot, 4), 0);
        let packed = krait_buf_str(&slot);
        unsafe {
            assert_eq!(crate::strings::str_bytes(packed), b"\x07\x09");
        }
        unsafe {
            drop(Box::from_raw(ptr as *mut KraitBuf));
        }
    }
}
