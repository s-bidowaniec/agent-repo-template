//! Binary entry point: print the outcome of [`example_cli::cli::run`].

use example_cli::cli::{Outcome, run};
use std::io::Write;
use std::process::ExitCode;

fn main() -> ExitCode {
    let (text, code) = match run(std::env::args_os()) {
        Outcome::Text(text) => (text, 0),
        Outcome::Envelope { stdout, exit_code } => (stdout, exit_code),
    };
    let mut out = std::io::stdout().lock();
    // A closed pipe must not turn into a panic or a different exit code.
    let _ = out.write_all(text.as_bytes()).and_then(|()| out.flush());
    ExitCode::from(u8::try_from(code).unwrap_or(1))
}
