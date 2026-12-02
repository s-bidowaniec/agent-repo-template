//! The Rust error enum must match the shared catalog exactly.
#![allow(clippy::unwrap_used, clippy::panic)] // test helpers: a panic is the failure report

use example_cli::errors::ErrorCode;
use serde_json::Value;
use std::collections::BTreeSet;

fn catalog() -> Value {
    let path = concat!(
        env!("CARGO_MANIFEST_DIR"),
        "/../../schemas/error-codes.v1.json"
    );
    serde_json::from_str(&std::fs::read_to_string(path).unwrap()).unwrap()
}

#[test]
fn enum_matches_catalog() {
    let catalog = catalog();
    let codes = catalog["codes"].as_object().unwrap();
    let ours: BTreeSet<&str> = ErrorCode::ALL.iter().map(|c| c.as_str()).collect();
    let theirs: BTreeSet<&str> = codes.keys().map(String::as_str).collect();
    assert_eq!(ours, theirs);
    for code in ErrorCode::ALL {
        let entry = &codes[code.as_str()];
        assert_eq!(
            i64::from(code.exit_code()),
            entry["exit"].as_i64().unwrap(),
            "{code}"
        );
        assert_eq!(
            code.retryable_by_default(),
            entry["retryable"].as_bool().unwrap(),
            "{code}"
        );
    }
}
