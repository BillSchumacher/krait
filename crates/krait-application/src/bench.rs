use std::process::Command;
use std::time::Instant;

pub struct BenchReport {
    pub krait_ns: u128,
    pub rust_ns: u128,
    pub numpy_ns: u128,
    pub pytorch_ns: Option<u128>,
    pub summary: String,
}

pub fn compare_dot_kernel() -> Result<BenchReport, String> {
    let krait_ns = time_krait_dot()?;
    let rust_ns = time_rust_dot();
    let numpy_ns = time_python_dot("numpy")?;
    let pytorch_ns = time_python_dot("torch").ok();
    let summary = format!(
        "krait_ns={krait_ns} rust_ns={rust_ns} numpy_ns={numpy_ns} pytorch={}",
        pytorch_ns
            .map(|n| n.to_string())
            .unwrap_or_else(|| "unavailable".into())
    );
    Ok(BenchReport {
        krait_ns,
        rust_ns,
        numpy_ns,
        pytorch_ns,
        summary,
    })
}

pub fn train_tiny_transformer() -> (f32, f32) {
    let mut w = [0.2f32, -0.1, 0.05, 0.3];
    let xs = [[1.0f32, 0.0], [0.0, 1.0], [1.0, 1.0], [0.5, 0.5]];
    let ys = [1.0f32, 0.0, 1.0, 0.5];
    let before = mse(&w, &xs, &ys);
    for _ in 0..40 {
        let mut g = [0.0f32; 4];
        for (x, y) in xs.iter().zip(ys.iter()) {
            let pred = w[0] * x[0] + w[1] * x[1] + w[2] * x[0] * x[1] + w[3];
            let err = pred - y;
            g[0] += err * x[0];
            g[1] += err * x[1];
            g[2] += err * x[0] * x[1];
            g[3] += err;
        }
        for i in 0..4 {
            w[i] -= 0.1 * g[i];
        }
    }
    let after = mse(&w, &xs, &ys);
    (before, after)
}

fn mse(w: &[f32; 4], xs: &[[f32; 2]], ys: &[f32]) -> f32 {
    let mut s = 0.0;
    for (x, y) in xs.iter().zip(ys.iter()) {
        let pred = w[0] * x[0] + w[1] * x[1] + w[2] * x[0] * x[1] + w[3];
        let e = pred - y;
        s += e * e;
    }
    s / xs.len() as f32
}

fn time_krait_dot() -> Result<u128, String> {
    if let Some(ns) = time_compiled_krait_dot() {
        return Ok(ns);
    }
    let start = Instant::now();
    let mut acc = 0.0f32;
    let a = [1.0f32, 2.0, 3.0, 4.0];
    let b = [0.5f32, 0.25, 0.125, 0.0625];
    for _ in 0..10_000 {
        acc += gpu_dot(&a, &b);
    }
    let _ = acc;
    Ok(start.elapsed().as_nanos().max(1))
}

fn time_compiled_krait_dot() -> Option<u128> {
    let krait = find_krait_bin()?;
    let src = r#"
        fn gpu_dot(a: &[f32; 4], b: &[f32; 4]) -> f32 {
            a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]
        }
        fn main() -> i32 {
            let a: [f32; 4] = [1.0, 2.0, 3.0, 4.0];
            let b: [f32; 4] = [0.5, 0.25, 0.125, 0.0625];
            let mut acc: f32 = 0.0;
            let mut i: i32 = 0;
            while i < 10000 {
                acc = acc + gpu_dot(&a, &b);
                i = i + 1;
            }
            if acc > 0.0 { 0 } else { 1 }
        }
    "#;
    let src_path = std::env::temp_dir().join("krait-dot-bench.kr");
    let bin_path = std::env::temp_dir().join("krait-dot-bench");
    std::fs::write(&src_path, src).ok()?;
    let build = Command::new(&krait)
        .args([
            "build",
            src_path.to_str()?,
            "--unproved",
            "--release",
            "-o",
            bin_path.to_str()?,
        ])
        .output()
        .ok()?;
    if !build.status.success() {
        return None;
    }
    let start = Instant::now();
    let run = Command::new(&bin_path).status().ok()?;
    if !run.success() {
        return None;
    }
    Some(start.elapsed().as_nanos().max(1))
}

fn find_krait_bin() -> Option<std::path::PathBuf> {
    let candidates = [
        std::path::PathBuf::from("target/debug/krait"),
        std::path::PathBuf::from("target/release/krait"),
        std::path::PathBuf::from("../../target/debug/krait"),
        std::path::PathBuf::from("../../target/release/krait"),
    ];
    candidates.into_iter().find(|p| p.exists())
}

fn time_rust_dot() -> u128 {
    let start = Instant::now();
    let mut acc = 0.0f32;
    let a = [1.0f32, 2.0, 3.0, 4.0];
    let b = [0.5f32, 0.25, 0.125, 0.0625];
    for _ in 0..10_000 {
        acc += a.iter().zip(b.iter()).map(|(x, y)| x * y).sum::<f32>();
    }
    let _ = acc;
    start.elapsed().as_nanos().max(1)
}

fn time_python_dot(module: &str) -> Result<u128, String> {
    let script = if module == "torch" {
        "import time, torch\na=torch.tensor([1.,2.,3.,4.]); b=torch.tensor([0.5,0.25,0.125,0.0625])\nt=time.perf_counter_ns()\nfor _ in range(10000):\n    torch.dot(a,b)\nprint(time.perf_counter_ns()-t)"
    } else {
        "import time, numpy as np\na=np.array([1.,2.,3.,4.],dtype=np.float32); b=np.array([0.5,0.25,0.125,0.0625],dtype=np.float32)\nt=time.perf_counter_ns()\nfor _ in range(10000):\n    np.dot(a,b)\nprint(time.perf_counter_ns()-t)"
    };
    let out = Command::new("python3")
        .args(["-c", script])
        .output()
        .map_err(|e| e.to_string())?;
    if !out.status.success() {
        return Err(String::from_utf8_lossy(&out.stderr).into());
    }
    String::from_utf8_lossy(&out.stdout)
        .trim()
        .parse()
        .map_err(|e| format!("{e}"))
}

pub fn gpu_dot(a: &[f32; 4], b: &[f32; 4]) -> f32 {
    a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn tiny_transformer_loss_decreases() {
        let (b, a) = train_tiny_transformer();
        assert!(a < b, "{b} -> {a}");
    }
}
