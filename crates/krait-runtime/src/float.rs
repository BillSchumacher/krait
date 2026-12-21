/// Saved MXCSR (x86-64) or FPCR (aarch64) bits.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct FloatState(pub u64);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Rounding {
    NearestEven,
    Down,
    Up,
    TowardZero,
}

impl Rounding {
    pub fn from_mode_str(mode: &str) -> Option<Self> {
        if mode.contains("toward_zero") || mode.contains("to_zero") {
            Some(Self::TowardZero)
        } else if mode.contains("down") {
            Some(Self::Down)
        } else if mode.contains("up") {
            Some(Self::Up)
        } else if mode.contains("nearest") {
            Some(Self::NearestEven)
        } else {
            None
        }
    }

    #[cfg_attr(not(target_arch = "x86_64"), allow(dead_code))]
    fn x86_rc(self) -> u64 {
        match self {
            Self::NearestEven => 0b00,
            Self::Down => 0b01,
            Self::Up => 0b10,
            Self::TowardZero => 0b11,
        }
    }

    #[cfg_attr(not(target_arch = "aarch64"), allow(dead_code))]
    fn arm_rmode(self) -> u64 {
        match self {
            Self::NearestEven => 0b00,
            Self::Up => 0b01,
            Self::Down => 0b10,
            Self::TowardZero => 0b11,
        }
    }
}

pub fn set_rounding(mode: Rounding) {
    let mut bits = read_fpcr();
    #[cfg(target_arch = "x86_64")]
    {
        bits = (bits & !(0b11 << 13)) | (mode.x86_rc() << 13);
    }
    #[cfg(target_arch = "aarch64")]
    {
        bits = (bits & !(0b11 << 22)) | (mode.arm_rmode() << 22);
    }
    #[cfg(not(any(target_arch = "x86_64", target_arch = "aarch64")))]
    {
        let _ = mode;
    }
    write_fpcr(bits);
}

pub fn save_float_state() -> FloatState {
    FloatState(read_fpcr())
}

pub fn restore_float_state(state: FloatState) {
    write_fpcr(state.0);
}

pub fn set_ftz_daz(enable: bool) {
    let mut bits = read_fpcr();
    #[cfg(target_arch = "x86_64")]
    {
        // MXCSR: FTZ bit 15, DAZ bit 6.
        if enable {
            bits |= (1 << 15) | (1 << 6);
        } else {
            bits &= !((1 << 15) | (1 << 6));
        }
    }
    #[cfg(target_arch = "aarch64")]
    {
        // FPCR FZ bit 24.
        if enable {
            bits |= 1 << 24;
        } else {
            bits &= !(1 << 24);
        }
    }
    write_fpcr(bits);
}

fn read_fpcr() -> u64 {
    #[cfg(target_arch = "x86_64")]
    unsafe {
        let mut v: u32 = 0;
        std::arch::asm!("stmxcsr [{}]", in(reg) &mut v, options(nostack, preserves_flags));
        v as u64
    }
    #[cfg(target_arch = "aarch64")]
    unsafe {
        let v: u64;
        std::arch::asm!("mrs {}, fpcr", out(reg) v, options(nostack, preserves_flags));
        v
    }
    #[cfg(not(any(target_arch = "x86_64", target_arch = "aarch64")))]
    {
        0
    }
}

fn write_fpcr(bits: u64) {
    #[cfg(target_arch = "x86_64")]
    unsafe {
        let v = bits as u32;
        std::arch::asm!("ldmxcsr [{}]", in(reg) &v, options(nostack, preserves_flags));
    }
    #[cfg(target_arch = "aarch64")]
    unsafe {
        std::arch::asm!("msr fpcr, {}", in(reg) bits, options(nostack, preserves_flags));
    }
    #[cfg(not(any(target_arch = "x86_64", target_arch = "aarch64")))]
    {
        let _ = bits;
    }
}

/// Run `f` with saved/restored float state around a foreign call.
pub fn with_foreign_float_mode<T>(ftz_daz: bool, f: impl FnOnce() -> T) -> T {
    let saved = save_float_state();
    set_ftz_daz(ftz_daz);
    let out = f();
    restore_float_state(saved);
    out
}
