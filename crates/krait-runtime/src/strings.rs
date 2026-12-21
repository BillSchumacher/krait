//! Packed Krait `str` values: little-endian u64 length, bytes, trailing NUL.

use std::fs;

pub fn pack_str(bytes: &[u8]) -> *mut u8 {
    let mut buf = Vec::with_capacity(8 + bytes.len() + 1);
    buf.extend_from_slice(&(bytes.len() as u64).to_le_bytes());
    buf.extend_from_slice(bytes);
    buf.push(0);
    let ptr = buf.as_mut_ptr();
    std::mem::forget(buf);
    ptr
}

pub unsafe fn str_bytes<'a>(ptr: *const u8) -> &'a [u8] {
    if ptr.is_null() {
        return &[];
    }
    let mut len_bytes = [0u8; 8];
    std::ptr::copy_nonoverlapping(ptr, len_bytes.as_mut_ptr(), 8);
    let len = u64::from_le_bytes(len_bytes) as usize;
    std::slice::from_raw_parts(ptr.add(8), len)
}

pub unsafe fn str_len_of(ptr: *const u8) -> u64 {
    str_bytes(ptr).len() as u64
}

pub unsafe fn str_byte_at(ptr: *const u8, index: u64) -> u8 {
    let bytes = str_bytes(ptr);
    bytes.get(index as usize).copied().unwrap_or(0)
}

#[no_mangle]
pub extern "C" fn krait_str_len(ptr: *const u8) -> u64 {
    unsafe { str_len_of(ptr) }
}

#[no_mangle]
pub extern "C" fn krait_str_byte(ptr: *const u8, index: u64) -> u8 {
    unsafe { str_byte_at(ptr, index) }
}

#[no_mangle]
pub extern "C" fn krait_read_file(path: *const u8) -> *mut u8 {
    let name = unsafe { std::str::from_utf8(str_bytes(path)).unwrap_or("") };
    match fs::read(name) {
        Ok(bytes) => pack_str(&bytes),
        Err(_) => pack_str(&[]),
    }
}

#[no_mangle]
pub extern "C" fn krait_write_file(path: *const u8, contents: *const u8) -> i32 {
    let name = unsafe { std::str::from_utf8(str_bytes(path)).unwrap_or("") };
    let bytes = unsafe { str_bytes(contents) };
    match fs::write(name, bytes) {
        Ok(()) => 0,
        Err(_) => 1,
    }
}

#[no_mangle]
pub extern "C" fn krait_print_i32(n: i32) {
    println!("{n}");
}

#[no_mangle]
pub extern "C" fn krait_print_str(ptr: *const u8) {
    write_stdio(ptr, true);
}

#[no_mangle]
pub extern "C" fn krait_eprint_str(ptr: *const u8) {
    write_stdio(ptr, false);
}

fn write_stdio(ptr: *const u8, stdout: bool) {
    let bytes = unsafe { str_bytes(ptr) };
    // C `main` does not flush Rust stdio, and these builtins do not add a newline.
    if stdout {
        let mut out = std::io::stdout();
        let _ = std::io::Write::write_all(&mut out, bytes);
        let _ = std::io::Write::flush(&mut out);
    } else {
        let mut out = std::io::stderr();
        let _ = std::io::Write::write_all(&mut out, bytes);
        let _ = std::io::Write::flush(&mut out);
    }
}

#[no_mangle]
pub extern "C" fn krait_file_ok(path: *const u8) -> i32 {
    let name = unsafe { std::str::from_utf8(str_bytes(path)).unwrap_or("") };
    if std::fs::File::open(name).is_ok() {
        1
    } else {
        0
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn pack_and_read_round_trip() {
        let p = pack_str(b"krait");
        unsafe {
            assert_eq!(str_len_of(p), 5);
            assert_eq!(str_byte_at(p, 0), b'k');
            assert_eq!(str_byte_at(p, 9), 0);
            assert_eq!(str_bytes(p), b"krait");
        }
    }

    #[test]
    fn read_and_write_file_round_trip() {
        let path = std::env::temp_dir().join(format!("krait-str-{}.txt", std::process::id()));
        let path_s = pack_str(path.to_string_lossy().as_bytes());
        let body = pack_str(b"hello");
        assert_eq!(krait_write_file(path_s, body), 0);
        let got = krait_read_file(path_s);
        unsafe {
            assert_eq!(str_bytes(got), b"hello");
        }
        let _ = std::fs::remove_file(path);
    }

    #[test]
    fn file_ok_accepts_a_readable_path_and_rejects_a_missing_one() {
        let path = std::env::temp_dir().join(format!("krait-file-ok-{}.txt", std::process::id()));
        std::fs::write(&path, b"x").unwrap();
        let yes = pack_str(path.to_string_lossy().as_bytes());
        let no = pack_str(b"/tmp/krait-no-such-file-ok");
        assert_eq!(krait_file_ok(yes), 1);
        assert_eq!(krait_file_ok(no), 0);
        let _ = std::fs::remove_file(path);
    }
}
