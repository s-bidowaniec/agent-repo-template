//! Explicit, strict text decoding.
//!
//! cp1252 is decoded with the same table as the `CPython` `cp1252` codec: the five
//! bytes undefined in Windows-1252 are refused instead of being mapped to C1
//! controls (which is what WHATWG/`encoding_rs` would do). Python and Rust
//! tools must agree byte-for-byte on legacy formats.
//!
//! ```
//! use example_cli::encoding::{Encoding, decode_strict};
//! assert_eq!(decode_strict(&[0x80, b'5'], Encoding::Cp1252).unwrap(), "€5");
//! assert!(decode_strict(&[0x81], Encoding::Cp1252).is_err());
//! ```

use crate::errors::{ErrorCode, ToolError};

/// Supported input encodings.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Encoding {
    /// UTF-8 (the default for everything the platform writes).
    Utf8,
    /// Windows-1252, for external legacy formats that require it.
    Cp1252,
}

impl Encoding {
    /// The CLI and wire name.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Utf8 => "utf-8",
            Self::Cp1252 => "cp1252",
        }
    }
}

/// Code points for bytes 0x80..=0x9F; `None` marks an undefined byte.
#[rustfmt::skip]
const CP1252_HIGH: [Option<char>; 32] = [
    Some('€'), None,      Some('‚'), Some('ƒ'), Some('„'), Some('…'), Some('†'), Some('‡'),
    Some('ˆ'), Some('‰'), Some('Š'), Some('‹'), Some('Œ'), None,      Some('Ž'), None,
    None,      Some('‘'), Some('’'), Some('“'), Some('”'), Some('•'), Some('–'), Some('—'),
    Some('˜'), Some('™'), Some('š'), Some('›'), Some('œ'), None,      Some('ž'), Some('Ÿ'),
];

fn undecodable(encoding: Encoding, offset: usize) -> ToolError {
    ToolError::new(
        ErrorCode::Schema,
        format!("input is not valid {}", encoding.as_str()),
    )
    .with_hint("pass the encoding the producer used, e.g. --encoding cp1252")
    .with_context("encoding", encoding.as_str())
    .with_context("offset", offset)
}

fn decode_cp1252(raw: &[u8]) -> Result<String, ToolError> {
    raw.iter()
        .enumerate()
        .map(|(offset, &byte)| match byte {
            0x80..=0x9F => CP1252_HIGH[usize::from(byte - 0x80)]
                .ok_or_else(|| undecodable(Encoding::Cp1252, offset)),
            _ => Ok(char::from(byte)),
        })
        .collect()
}

/// Decode `raw` strictly.
///
/// # Errors
/// `E_SCHEMA` with `context.offset` = index of the first invalid byte.
pub fn decode_strict(raw: &[u8], encoding: Encoding) -> Result<String, ToolError> {
    match encoding {
        Encoding::Utf8 => std::str::from_utf8(raw)
            .map(str::to_owned)
            .map_err(|e| undecodable(encoding, e.valid_up_to())),
        Encoding::Cp1252 => decode_cp1252(raw),
    }
}
