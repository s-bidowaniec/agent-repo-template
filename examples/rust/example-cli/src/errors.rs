//! Error codes, exit codes and the domain error type.
//!
//! The table mirrors `schemas/error-codes.v1.json`; `tests/catalog.rs` keeps them equal.
//!
//! ```
//! use example_cli::errors::{ErrorCode, ToolError};
//! assert_eq!(ErrorCode::NoData.exit_code(), 3);
//! assert!(!ToolError::new(ErrorCode::Param, "missing --text").retryable);
//! ```

use serde_json::{Map, Value};
use std::fmt;

/// Stable machine-readable error codes shared across all platform tools.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash)]
pub enum ErrorCode {
    /// Bad, missing, repeated or unknown argument.
    Param,
    /// Input does not parse or match its schema, encoding or version.
    Schema,
    /// Configuration file or environment variable invalid.
    Config,
    /// Output target already exists.
    OutputExists,
    /// Path escapes the allowed root.
    PathTraversal,
    /// Requested input does not exist.
    NoData,
    /// Referenced state is outdated.
    Stale,
    /// Concurrent modification or held lock.
    Conflict,
    /// Output failed independent validation.
    QaFail,
    /// Refused by an explicit policy.
    Policy,
    /// Unexpected failure inside the tool.
    Execution,
    /// A configured limit was reached.
    ResourceLimit,
    /// An external call did not finish in time.
    Timeout,
    /// An external program, service or remote is unavailable.
    Dependency,
}

impl ErrorCode {
    /// Every code, in catalog order.
    pub const ALL: [Self; 14] = [
        Self::Param,
        Self::Schema,
        Self::Config,
        Self::OutputExists,
        Self::PathTraversal,
        Self::NoData,
        Self::Stale,
        Self::Conflict,
        Self::QaFail,
        Self::Policy,
        Self::Execution,
        Self::ResourceLimit,
        Self::Timeout,
        Self::Dependency,
    ];

    /// The wire name, e.g. `E_NO_DATA`.
    #[must_use]
    pub const fn as_str(self) -> &'static str {
        match self {
            Self::Param => "E_PARAM",
            Self::Schema => "E_SCHEMA",
            Self::Config => "E_CONFIG",
            Self::OutputExists => "E_OUTPUT_EXISTS",
            Self::PathTraversal => "E_PATH_TRAVERSAL",
            Self::NoData => "E_NO_DATA",
            Self::Stale => "E_STALE",
            Self::Conflict => "E_CONFLICT",
            Self::QaFail => "E_QA_FAIL",
            Self::Policy => "E_POLICY",
            Self::Execution => "E_EXECUTION",
            Self::ResourceLimit => "E_RESOURCE_LIMIT",
            Self::Timeout => "E_TIMEOUT",
            Self::Dependency => "E_DEPENDENCY",
        }
    }

    /// The process exit code assigned by the contract.
    #[must_use]
    pub const fn exit_code(self) -> i32 {
        match self {
            Self::Param
            | Self::Schema
            | Self::Config
            | Self::OutputExists
            | Self::PathTraversal => 2,
            Self::NoData | Self::Stale | Self::Conflict => 3,
            Self::QaFail | Self::Policy => 4,
            Self::Execution | Self::ResourceLimit | Self::Timeout | Self::Dependency => 5,
        }
    }

    /// Whether a caller may retry the same request unchanged by default.
    #[must_use]
    pub const fn retryable_by_default(self) -> bool {
        matches!(self, Self::Timeout | Self::Dependency)
    }
}

impl fmt::Display for ErrorCode {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

/// A classified failure that the process boundary turns into an envelope.
#[derive(Debug, Clone, PartialEq)]
pub struct ToolError {
    /// Stable code; clients decide on this, never on `message`.
    pub code: ErrorCode,
    /// Human-readable, non-empty.
    pub message: String,
    /// Suggested next step for the caller (may be empty).
    pub hint: String,
    /// Whether retrying the identical request may succeed.
    pub retryable: bool,
    /// Optional machine-readable diagnostics.
    pub context: Option<Map<String, Value>>,
}

impl ToolError {
    /// Create an error with the default `retryable` flag of `code`.
    #[must_use]
    pub fn new(code: ErrorCode, message: impl Into<String>) -> Self {
        Self {
            code,
            message: message.into(),
            hint: String::new(),
            retryable: code.retryable_by_default(),
            context: None,
        }
    }

    /// Attach a hint.
    #[must_use]
    pub fn with_hint(mut self, hint: impl Into<String>) -> Self {
        self.hint = hint.into();
        self
    }

    /// Attach one context field.
    #[must_use]
    pub fn with_context(mut self, key: &str, value: impl Into<Value>) -> Self {
        self.context
            .get_or_insert_with(Map::new)
            .insert(key.to_owned(), value.into());
        self
    }
}

impl fmt::Display for ToolError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{}: {}", self.code, self.message)
    }
}

impl std::error::Error for ToolError {}
