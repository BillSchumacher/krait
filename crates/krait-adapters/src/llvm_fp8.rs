//! Native vector FP8 decode. Each lane is unpacked with integer ops, never a scalar loop.

use crate::llvm_types::fresh;
use krait_domain::types::{FloatTy, Type};

pub fn emit_fp8_to_f32_vec(
    s: &mut String,
    tmp: &mut u32,
    src: &str,
    n: u32,
    from: &Type,
    to: &Type,
) -> (String, String) {
    let e4 = matches!(from, Type::Float(FloatTy::Fp8E4M3));
    let z = fresh(tmp);
    s.push_str(&format!("  ; fp8_{} vector decode\n", if e4 { "e4m3" } else { "e5m2" }));
    s.push_str(&format!("  %{z} = zext <{n} x i8> {src} to <{n} x i32>\n"));
    let bits = if e4 {
        decode_e4m3(s, tmp, z, n)
    } else {
        decode_e5m2(s, tmp, z, n)
    };
    let t = fresh(tmp);
    s.push_str(&format!(
        "  %{t} = bitcast <{n} x i32> %{bits} to <{n} x float>\n"
    ));
    let _ = to;
    (format!("%{t}"), format!("<{n} x float>"))
}

fn decode_e4m3(s: &mut String, tmp: &mut u32, z: u32, n: u32) -> u32 {
    let (sign, exp, mant) = split_fields(s, tmp, z, n, 3, 0x0f, 0x07);
    let norm = normal_bits(s, tmp, n, sign, exp, mant, 120, 20);
    let sub = subnormal_bits(s, tmp, n, sign, mant, "0.001953125"); // 2^-9
    let nan = nan_bits(s, tmp, n, sign);
    let is_zero = icmp_eq(s, tmp, n, exp, 0);
    let exp_nan = icmp_eq(s, tmp, n, exp, 15);
    let mant_nan = icmp_eq(s, tmp, n, mant, 7);
    let is_nan = both(s, tmp, n, exp_nan, mant_nan);
    let pick_sub = select_v(s, tmp, n, is_zero, sub, norm);
    select_v(s, tmp, n, is_nan, nan, pick_sub)
}

fn decode_e5m2(s: &mut String, tmp: &mut u32, z: u32, n: u32) -> u32 {
    let (sign, exp, mant) = split_fields(s, tmp, z, n, 2, 0x1f, 0x03);
    let norm = normal_bits(s, tmp, n, sign, exp, mant, 112, 21);
    let sub = subnormal_bits(s, tmp, n, sign, mant, "1.52587890625e-5"); // 2^-16
    let inf = inf_nan_bits(s, tmp, n, sign, mant);
    let is_zero = icmp_eq(s, tmp, n, exp, 0);
    let is_special = icmp_eq(s, tmp, n, exp, 31);
    let pick_sub = select_v(s, tmp, n, is_zero, sub, norm);
    select_v(s, tmp, n, is_special, inf, pick_sub)
}

fn split_fields(
    s: &mut String,
    tmp: &mut u32,
    z: u32,
    n: u32,
    mant_bits: u32,
    exp_mask: u32,
    mant_mask: u32,
) -> (u32, u32, u32) {
    let sign_sh = fresh(tmp);
    let sign = fresh(tmp);
    s.push_str(&format!(
        "  %{sign_sh} = lshr <{n} x i32> %{z}, splat (i32 7)\n"
    ));
    s.push_str(&format!(
        "  %{sign} = shl <{n} x i32> %{sign_sh}, splat (i32 31)\n"
    ));
    let exp_sh = fresh(tmp);
    let exp = fresh(tmp);
    s.push_str(&format!(
        "  %{exp_sh} = lshr <{n} x i32> %{z}, splat (i32 {mant_bits})\n"
    ));
    s.push_str(&format!(
        "  %{exp} = and <{n} x i32> %{exp_sh}, splat (i32 {exp_mask})\n"
    ));
    let mant = fresh(tmp);
    s.push_str(&format!(
        "  %{mant} = and <{n} x i32> %{z}, splat (i32 {mant_mask})\n"
    ));
    (sign, exp, mant)
}

fn normal_bits(
    s: &mut String,
    tmp: &mut u32,
    n: u32,
    sign: u32,
    exp: u32,
    mant: u32,
    bias_adj: u32,
    mant_shift: u32,
) -> u32 {
    let exp_b = fresh(tmp);
    let exp_s = fresh(tmp);
    let mant_s = fresh(tmp);
    let a = fresh(tmp);
    let out = fresh(tmp);
    s.push_str(&format!(
        "  %{exp_b} = add <{n} x i32> %{exp}, splat (i32 {bias_adj})\n"
    ));
    s.push_str(&format!(
        "  %{exp_s} = shl <{n} x i32> %{exp_b}, splat (i32 23)\n"
    ));
    s.push_str(&format!(
        "  %{mant_s} = shl <{n} x i32> %{mant}, splat (i32 {mant_shift})\n"
    ));
    s.push_str(&format!("  %{a} = or <{n} x i32> %{sign}, %{exp_s}\n"));
    s.push_str(&format!("  %{out} = or <{n} x i32> %{a}, %{mant_s}\n"));
    out
}

fn subnormal_bits(
    s: &mut String,
    tmp: &mut u32,
    n: u32,
    sign: u32,
    mant: u32,
    scale_bits: &str,
) -> u32 {
    let mf = fresh(tmp);
    let scaled = fresh(tmp);
    let bits = fresh(tmp);
    let out = fresh(tmp);
    s.push_str(&format!(
        "  %{mf} = uitofp <{n} x i32> %{mant} to <{n} x float>\n"
    ));
    s.push_str(&format!(
        "  %{scaled} = fmul <{n} x float> %{mf}, splat (float {scale_bits})\n"
    ));
    s.push_str(&format!(
        "  %{bits} = bitcast <{n} x float> %{scaled} to <{n} x i32>\n"
    ));
    s.push_str(&format!("  %{out} = or <{n} x i32> %{bits}, %{sign}\n"));
    out
}

fn nan_bits(s: &mut String, tmp: &mut u32, n: u32, sign: u32) -> u32 {
    let out = fresh(tmp);
    s.push_str(&format!(
        "  %{out} = or <{n} x i32> %{sign}, splat (i32 2143289344)\n"
    ));
    out
}

fn inf_nan_bits(s: &mut String, tmp: &mut u32, n: u32, sign: u32, mant: u32) -> u32 {
    let is_nan = icmp_ne(s, tmp, n, mant, 0);
    let inf = fresh(tmp);
    let nan = nan_bits(s, tmp, n, sign);
    s.push_str(&format!(
        "  %{inf} = or <{n} x i32> %{sign}, splat (i32 2139095040)\n"
    ));
    select_v(s, tmp, n, is_nan, nan, inf)
}

fn icmp_eq(s: &mut String, tmp: &mut u32, n: u32, v: u32, k: u32) -> u32 {
    let t = fresh(tmp);
    s.push_str(&format!(
        "  %{t} = icmp eq <{n} x i32> %{v}, splat (i32 {k})\n"
    ));
    t
}

fn icmp_ne(s: &mut String, tmp: &mut u32, n: u32, v: u32, k: u32) -> u32 {
    let t = fresh(tmp);
    s.push_str(&format!(
        "  %{t} = icmp ne <{n} x i32> %{v}, splat (i32 {k})\n"
    ));
    t
}

fn both(s: &mut String, tmp: &mut u32, n: u32, a: u32, b: u32) -> u32 {
    let t = fresh(tmp);
    s.push_str(&format!("  %{t} = and <{n} x i1> %{a}, %{b}\n"));
    t
}

fn select_v(s: &mut String, tmp: &mut u32, n: u32, c: u32, tval: u32, fval: u32) -> u32 {
    let t = fresh(tmp);
    s.push_str(&format!(
        "  %{t} = select <{n} x i1> %{c}, <{n} x i32> %{tval}, <{n} x i32> %{fval}\n"
    ));
    t
}
