//! Return a readiness message.

pub(super) fn run(value: &str) -> String {
    if value.is_empty() { "ready" } else { value }.to_owned()
}
