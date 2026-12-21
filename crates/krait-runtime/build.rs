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
            let status = std::process::Command::new("cc")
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
