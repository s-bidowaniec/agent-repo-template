//! Build and serialize the machine CLI envelope (`cli-envelope/1`).
//!
//! Serialization is canonical (sorted keys, compact, UTF-8, one trailing LF) so
//! Python and Rust tools emit identical bytes for identical results.
//!
//! ```
//! use example_cli::envelope::{render, success};
//! use serde_json::json;
//! let out = render(&success(json!({"answer": 42}), 0));
//! assert_eq!(out, "{\"data\":{\"answer\":42},\"error\":null,\"meta\":{\"duration_ms\":0,\"truncated\":false},\"ok\":true}\n");
//! ```

use crate::errors::ToolError;
use serde_json::{Map, Value, json};

/// Success envelope wrapping `data` (must be a JSON object).
#[must_use]
pub fn success(data: Value, duration_ms: u64) -> Value {
    let mut envelope = Map::new();
    envelope.insert("ok".into(), Value::Bool(true));
    envelope.insert("data".into(), data);
    envelope.insert("error".into(), Value::Null);
    envelope.insert(
        "meta".into(),
        json!({"duration_ms": duration_ms, "truncated": false}),
    );
    Value::Object(envelope)
}

/// Error envelope for a classified [`ToolError`].
#[must_use]
pub fn failure(err: &ToolError, duration_ms: u64) -> Value {
    let mut error = Map::new();
    error.insert("code".into(), Value::from(err.code.as_str()));
    error.insert("message".into(), Value::from(err.message.as_str()));
    error.insert("retryable".into(), Value::from(err.retryable));
    error.insert("hint".into(), Value::from(err.hint.as_str()));
    if let Some(context) = &err.context {
        error.insert("context".into(), Value::Object(context.clone()));
    }
    json!({
        "ok": false,
        "data": null,
        "error": Value::Object(error),
        "meta": {"duration_ms": duration_ms, "truncated": false},
    })
}

/// Serialize canonically. `serde_json::Map` is a `BTreeMap` (the
/// `preserve_order` feature must stay disabled), so keys come out sorted.
#[must_use]
pub fn render(envelope: &Value) -> String {
    let mut out = envelope.to_string();
    out.push('\n');
    out
}
