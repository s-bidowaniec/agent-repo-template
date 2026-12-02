//! Pure command implementations. No printing, no argument parsing.
//!
//! ```
//! let data = example_cli::commands::hash_text("abc");
//! assert!(data["digest"].as_str().unwrap().starts_with("ba7816bf"));
//! ```

use crate::encoding::{Encoding, decode_strict};
use crate::errors::{ErrorCode, ToolError};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::fmt::Write as _;
use std::path::Path;

fn sha256_hex(bytes: &[u8]) -> String {
    Sha256::digest(bytes)
        .iter()
        .fold(String::with_capacity(64), |mut acc, b| {
            let _ = write!(acc, "{b:02x}");
            acc
        })
}

/// SHA-256 of `text` encoded as UTF-8.
#[must_use]
pub fn hash_text(text: &str) -> Value {
    json!({"algorithm": "sha256", "digest": sha256_hex(text.as_bytes()), "bytes": text.len()})
}

/// Read a text file with an explicit encoding and summarize it.
///
/// # Errors
/// `E_NO_DATA` if missing, `E_PARAM` if not a regular file, `E_SCHEMA` if
/// undecodable, `E_EXECUTION` on other I/O failures.
pub fn read_text(path: &str, encoding: Encoding) -> Result<Value, ToolError> {
    let p = Path::new(path);
    if !p.exists() {
        return Err(
            ToolError::new(ErrorCode::NoData, "input file does not exist")
                .with_context("path", path),
        );
    }
    if !p.is_file() {
        return Err(
            ToolError::new(ErrorCode::Param, "input is not a regular file")
                .with_context("path", path),
        );
    }
    let raw = std::fs::read(p).map_err(|e| {
        ToolError::new(ErrorCode::Execution, format!("cannot read input: {e}"))
            .with_context("path", path)
    })?;
    let text = decode_strict(&raw, encoding)?;
    Ok(json!({
        "path": path,
        "encoding": encoding.as_str(),
        "bytes": raw.len(),
        "chars": text.chars().count(),
        "sha256_utf8": sha256_hex(text.as_bytes()),
    }))
}
