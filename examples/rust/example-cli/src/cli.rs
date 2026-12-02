//! Process boundary: parse arguments, run one command, build one envelope.
//!
//! ```
//! use example_cli::cli::{Outcome, run};
//! let Outcome::Envelope { stdout, exit_code } = run(["example-cli", "hash", "--text", "abc"]) else {
//!     panic!("expected an envelope");
//! };
//! assert_eq!(exit_code, 0);
//! assert!(stdout.contains("\"ok\":true"));
//! ```

use crate::commands::{hash_text, read_text};
use crate::encoding::Encoding;
use crate::envelope::{failure, render, success};
use crate::errors::{ErrorCode, ToolError};
use crate::logs::{Level, Logger};
use clap::error::ErrorKind;
use clap::{Parser, Subcommand, ValueEnum};
use serde_json::{Map, Value};
use std::ffi::OsString;
use std::time::Instant;

/// Tool name used in logs and `--version`.
pub const TOOL_NAME: &str = "example-cli";

#[derive(Debug, Parser)]
#[command(name = TOOL_NAME, version, about = "Example tool following the platform contract.")]
struct Args {
    #[command(subcommand)]
    command: Option<Command>,
}

#[derive(Debug, Subcommand)]
enum Command {
    /// SHA-256 of a UTF-8 string.
    Hash {
        #[arg(long)]
        text: String,
    },
    /// Decode a file with an explicit encoding.
    ReadText {
        #[arg(long)]
        path: String,
        #[arg(long, value_enum, default_value = "utf-8")]
        encoding: EncodingArg,
    },
}

#[derive(Debug, Clone, Copy, ValueEnum)]
enum EncodingArg {
    #[value(name = "utf-8")]
    Utf8,
    #[value(name = "cp1252")]
    Cp1252,
}

impl From<EncodingArg> for Encoding {
    fn from(value: EncodingArg) -> Self {
        match value {
            EncodingArg::Utf8 => Self::Utf8,
            EncodingArg::Cp1252 => Self::Cp1252,
        }
    }
}

/// Result of one invocation; `main` does the actual printing.
#[derive(Debug)]
pub enum Outcome {
    /// `--help` / `--version`: plain text, exit 0.
    Text(String),
    /// A machine envelope and its exit code.
    Envelope {
        /// Canonical JSON plus LF.
        stdout: String,
        /// Contract exit code.
        exit_code: i32,
    },
}

fn dispatch(args: Args) -> Result<Value, ToolError> {
    match args.command {
        Some(Command::Hash { text }) => Ok(hash_text(&text)),
        Some(Command::ReadText { path, encoding }) => read_text(&path, encoding.into()),
        None => {
            Err(ToolError::new(ErrorCode::Param, "a command is required")
                .with_hint("run with --help"))
        }
    }
}

/// First line of clap's rendered error without the `error: ` prefix.
fn clap_message(e: &clap::Error) -> String {
    let rendered = e.to_string();
    let first = rendered.lines().next().unwrap_or_default();
    let text = first.strip_prefix("error: ").unwrap_or(first).trim();
    if text.is_empty() {
        e.kind().to_string()
    } else {
        text.to_owned()
    }
}

fn elapsed_ms(started: Instant) -> u64 {
    u64::try_from(started.elapsed().as_millis()).unwrap_or(u64::MAX)
}

/// Run one invocation without touching stdout.
pub fn run<I, T>(argv: I) -> Outcome
where
    I: IntoIterator<Item = T>,
    T: Into<OsString> + Clone,
{
    let log = Logger::from_env(TOOL_NAME);
    let started = Instant::now();
    let result = match Args::try_parse_from(argv) {
        Ok(parsed) => dispatch(parsed),
        Err(e) if matches!(e.kind(), ErrorKind::DisplayHelp | ErrorKind::DisplayVersion) => {
            return Outcome::Text(e.to_string());
        }
        Err(e) => {
            Err(ToolError::new(ErrorCode::Param, clap_message(&e)).with_hint("run with --help"))
        }
    };
    let ms = elapsed_ms(started);
    match result {
        Ok(data) => {
            let mut fields = Map::new();
            fields.insert("duration_ms".into(), Value::from(ms));
            log.log(Level::Info, "command.finish", "command finished", fields);
            Outcome::Envelope {
                stdout: render(&success(data, ms)),
                exit_code: 0,
            }
        }
        Err(err) => {
            let mut fields = Map::new();
            fields.insert("error_code".into(), Value::from(err.code.as_str()));
            log.log(Level::Warning, "command.error", &err.message, fields);
            Outcome::Envelope {
                stdout: render(&failure(&err, ms)),
                exit_code: err.code.exit_code(),
            }
        }
    }
}
