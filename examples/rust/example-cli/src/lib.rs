//! Example tool following the platform CLI contract.
//!
//! The binary in `main.rs` only parses arguments and prints; everything that
//! can be tested lives here. See `docs/PLATFORM_CONTRACT.md`.

pub mod cli;
pub mod commands;
pub mod encoding;
pub mod envelope;
pub mod errors;
pub mod logs;
