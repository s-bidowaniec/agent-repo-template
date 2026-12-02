//! Structured JSON-lines logging to stderr (`log-record/1`).
//!
//! Hand-written to keep the example dependency-free; larger tools should use
//! `tracing` + `tracing-subscriber` with a JSON formatter that emits the same
//! fields (`ts`, `level`, `logger`, `event`, `run_id`, `msg`).

use serde_json::{Map, Value};
use std::io::Write;
use std::time::{SystemTime, UNIX_EPOCH};

/// Environment variable prefix of this tool.
pub const ENV_PREFIX: &str = "EXAMPLE_CLI_";

/// Severity, ordered from most to least verbose.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord)]
pub enum Level {
    /// Diagnostic detail.
    Debug,
    /// Normal progress.
    Info,
    /// Recoverable problem or refusal.
    Warning,
    /// Failure.
    Error,
}

impl Level {
    const fn as_str(self) -> &'static str {
        match self {
            Self::Debug => "debug",
            Self::Info => "info",
            Self::Warning => "warning",
            Self::Error => "error",
        }
    }

    fn parse(raw: &str) -> Option<Self> {
        match raw.to_ascii_lowercase().as_str() {
            "debug" => Some(Self::Debug),
            "info" => Some(Self::Info),
            "warning" => Some(Self::Warning),
            "error" => Some(Self::Error),
            _ => None,
        }
    }
}

/// A logger bound to one tool invocation.
#[derive(Debug, Clone)]
pub struct Logger {
    name: &'static str,
    run_id: String,
    min_level: Level,
}

impl Logger {
    /// Build from `<PREFIX>LOG_LEVEL` (default warning) and `<PREFIX>RUN_ID`.
    #[must_use]
    pub fn from_env(name: &'static str) -> Self {
        let min_level = std::env::var(format!("{ENV_PREFIX}LOG_LEVEL"))
            .ok()
            .and_then(|v| Level::parse(&v))
            .unwrap_or(Level::Warning);
        let run_id = std::env::var(format!("{ENV_PREFIX}RUN_ID"))
            .ok()
            .filter(|v| !v.is_empty())
            .unwrap_or_else(fresh_run_id);
        Self {
            name,
            run_id,
            min_level,
        }
    }

    /// Emit one record if `level` passes the threshold. Write errors are ignored
    /// on purpose: diagnostics must never change the command result.
    pub fn log(&self, level: Level, event: &str, msg: &str, fields: Map<String, Value>) {
        if level < self.min_level {
            return;
        }
        let mut record = fields;
        record.insert("ts".into(), Value::from(utc_timestamp(SystemTime::now())));
        record.insert("level".into(), Value::from(level.as_str()));
        record.insert("logger".into(), Value::from(self.name));
        record.insert("event".into(), Value::from(event));
        record.insert("run_id".into(), Value::from(self.run_id.as_str()));
        record.insert("msg".into(), Value::from(msg));
        let _ = writeln!(std::io::stderr().lock(), "{}", Value::Object(record));
    }
}

fn fresh_run_id() -> String {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos());
    format!("{:x}{:08x}", nanos, std::process::id())
}

/// Format as RFC 3339 UTC with milliseconds, e.g. `2026-01-02T03:04:05.006Z`.
#[must_use]
pub fn utc_timestamp(t: SystemTime) -> String {
    let d = t.duration_since(UNIX_EPOCH).unwrap_or_default();
    let secs = d.as_secs();
    let (days, rem) = (secs / 86_400, secs % 86_400);
    let (y, m, day) = civil_from_days(days);
    format!(
        "{y:04}-{m:02}-{day:02}T{:02}:{:02}:{:02}.{:03}Z",
        rem / 3600,
        rem % 3600 / 60,
        rem % 60,
        d.subsec_millis()
    )
}

/// Days since 1970-01-01 to (year, month, day); H. Hinnant's algorithm.
const fn civil_from_days(days: u64) -> (u64, u64, u64) {
    let z = days + 719_468;
    let era = z / 146_097;
    let doe = z - era * 146_097;
    let yoe = (doe - doe / 1460 + doe / 36_524 - doe / 146_096) / 365;
    let doy = doe - (365 * yoe + yoe / 4 - yoe / 100);
    let mp = (5 * doy + 2) / 153;
    let day = doy - (153 * mp + 2) / 5 + 1;
    let month = if mp < 10 { mp + 3 } else { mp - 9 };
    let year = yoe + era * 400 + if month <= 2 { 1 } else { 0 };
    (year, month, day)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;

    #[test]
    fn timestamp_is_rfc3339_utc() {
        let t = UNIX_EPOCH + Duration::from_millis(1_767_323_045_006);
        assert_eq!(utc_timestamp(t), "2026-01-02T03:04:05.006Z");
    }
}
