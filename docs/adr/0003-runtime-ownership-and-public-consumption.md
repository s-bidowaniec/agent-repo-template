# ADR 0003: Runtime ownership and public consumption

- Status: Proposed
- Date: 2026-12-02

## Context

Shared runtime behavior (envelope, errors, logging, paths, atomic publication) is copied between
products. Two Rust consumers exist already.

## Decision

A dedicated runtime repository owns the runtime libraries (Python package and one small Rust crate) and the wire
schemas; products import them. This template carries only schemas and policy text. Public repositories
may depend on the runtime only after a sanitized, rights-cleared public release exists; until then they
keep their existing runtime behind an explicit, expiring exception and never take a private dependency.

## Alternatives rejected

- Keep copies per product: guaranteed drift.
- Generate runtime code from this template: mixes policy releases with runtime bug fixes.

## Consequences

Public adoption of the runtime is blocked on a provenance and license audit and owner approval.

## Validation

Pending: the runtime repository's own release plan.
