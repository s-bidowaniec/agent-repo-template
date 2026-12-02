//! Behaviour of the Rust CLI at its public boundary.
#![allow(clippy::unwrap_used, clippy::panic)] // test helpers: a panic is the failure report

use example_cli::cli::{Outcome, run};
use serde_json::Value;

fn envelope(argv: &[&str]) -> (Value, i32) {
    let mut full = vec!["example-cli"];
    full.extend_from_slice(argv);
    match run(full) {
        Outcome::Envelope { stdout, exit_code } => {
            assert!(stdout.ends_with('\n') && stdout.matches('\n').count() == 1);
            (serde_json::from_str(&stdout).unwrap(), exit_code)
        }
        Outcome::Text(t) => panic!("unexpected text output: {t}"),
    }
}

#[test]
fn hash_success() {
    let (doc, code) = envelope(&["hash", "--text", "abc"]);
    assert_eq!(code, 0);
    assert!(
        doc["data"]["digest"]
            .as_str()
            .unwrap()
            .starts_with("ba7816bf")
    );
}

#[test]
fn refusals_map_to_contract_exit_codes() {
    for (argv, want_code, want_exit) in [
        (vec![], "E_PARAM", 2),
        (vec!["nope"], "E_PARAM", 2),
        (vec!["hash"], "E_PARAM", 2),
        (
            vec!["read-text", "--path", "does-not-exist.txt"],
            "E_NO_DATA",
            3,
        ),
    ] {
        let (doc, code) = envelope(&argv);
        assert_eq!(
            (doc["error"]["code"].as_str().unwrap(), code),
            (want_code, want_exit),
            "{argv:?}"
        );
        assert!(doc["data"].is_null());
    }
}

#[test]
fn help_is_text() {
    assert!(matches!(run(["example-cli", "--help"]), Outcome::Text(_)));
}
