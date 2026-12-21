//! OCP FP8 conversions used by tests and as the reference for SIMD lowering.

pub fn fp8_e4m3_to_f32(bits: u8) -> f32 {
    let sign = (bits >> 7) & 1;
    let exp = (bits >> 3) & 0x0f;
    let mant = bits & 0x07;
    let signed = |v: f32| if sign == 1 { -v } else { v };
    if exp == 0 {
        if mant == 0 {
            return signed(0.0);
        }
        return signed((mant as f32) * 2f32.powi(-9));
    }
    if exp == 0x0f && mant == 0x07 {
        return f32::NAN;
    }
    signed((1.0 + (mant as f32) / 8.0) * 2f32.powi(exp as i32 - 7))
}

pub fn fp8_e5m2_to_f32(bits: u8) -> f32 {
    let sign = (bits >> 7) & 1;
    let exp = (bits >> 2) & 0x1f;
    let mant = bits & 0x03;
    let signed = |v: f32| if sign == 1 { -v } else { v };
    if exp == 0 {
        if mant == 0 {
            return signed(0.0);
        }
        return signed((mant as f32) * 2f32.powi(-16));
    }
    if exp == 0x1f {
        return if mant == 0 {
            signed(f32::INFINITY)
        } else {
            f32::NAN
        };
    }
    signed((1.0 + (mant as f32) / 4.0) * 2f32.powi(exp as i32 - 15))
}
