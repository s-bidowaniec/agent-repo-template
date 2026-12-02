# Examples

Demonstration CLIs (Python and Rust) that implement the platform contract envelope, kept out of
generated repositories on purpose: the template never renders example applications into real
projects. They document the reference behavior until `agent-platform` ships the shared runtime.

- `python/example_cli`, `python/tests`: Python CLI and tests
- `rust/example-cli`: Rust CLI
- `contract/test_cli_parity.py`: cross-language parity test
- `pyproject.example.toml`, `Cargo.example.toml`: manifests of the examples

They are not part of the checked tree (no CI job runs them yet). Treat them as reference material.
