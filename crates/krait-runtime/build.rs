fn main() {
    println!("cargo:rerun-if-changed=src/fault.c");
    let build = cc_compile();
    build.compile("krait_fault");
}

fn cc_compile() -> cc_builder::Build {
    cc_builder::Build::new()
}

mod cc_builder {
    pub struct Build {
        file: String,
    }
    impl Build {
        pub fn new() -> Self {
            Self {
                file: "src/fault.c".into(),
            }
        }
        pub fn compile(self, lib: &str) {
            let out = std::env::var("OUT_DIR").unwrap();
            let obj = format!("{out}/fault.o");
            let compiler = std::env::var("CC").unwrap_or_else(|_| {
                let target = std::env::var("TARGET").unwrap_or_default();
                if target.contains("musl") && std::path::Path::new("/usr/bin/musl-gcc").exists() {
                    "musl-gcc".into()
                } else if target.starts_with("aarch64")
                    && std::path::Path::new("/usr/bin/aarch64-linux-gnu-gcc").exists()
                {
                    "aarch64-linux-gnu-gcc".into()
                } else {
                    "cc".into()
                }
            });
            let status = std::process::Command::new(compiler)
                .args(["-c", "-fPIC", &self.file, "-o", &obj])
                .status()
                .expect("cc");
            if !status.success() {
                panic!("failed to compile {}", self.file);
            }
            let archive = format!("{out}/lib{lib}.a");
            let status = std::process::Command::new("ar")
                .args(["crs", &archive, &obj])
                .status()
                .expect("ar");
            if !status.success() {
                panic!("failed to archive {lib}");
            }
            println!("cargo:rustc-link-search=native={out}");
            println!("cargo:rustc-link-lib=static={lib}");
        }
    }
}
