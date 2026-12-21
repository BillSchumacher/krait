//! Application layer: compiler pipeline and use cases.

pub mod autodiff;
pub mod axioms;
pub mod bench;
pub mod gpu;
pub mod gpu_lower;
pub mod monomorph;
pub mod translate;
pub mod typeck_phase3;
pub mod borrowck;
pub mod build;
pub mod check;
pub mod lexer;
pub mod linearity;
pub mod mir_lower;
pub mod mir_lower_selfhost;
pub mod mir_lower_struct;
pub mod modules;
pub mod parser_mod;
pub mod parser;
pub mod parser_expr;
pub mod pipeline;
pub mod release;
pub mod resolve;
pub mod shape_solve;
pub mod typeck;
pub mod typeck_phase2;
pub mod typeck_selfhost;
pub mod typeck_struct;
pub mod vcgen;
pub mod verify;

pub use build::{build_source, BuildOptions, BuildReport};
pub use check::{check_source, CheckReport};
pub use pipeline::{compile_to_mir, resolve_req};
pub use release::{archive_name, package_release, release_link_mode, ReleaseOptions, ReleaseReport};
