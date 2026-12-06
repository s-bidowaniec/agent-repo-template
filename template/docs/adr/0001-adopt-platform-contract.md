---
title: Adopt platform contract v1
summary: Decision to implement the shared platform contract
section: Decisions
status: Accepted
---

# ADR 0001. Adopt platform contract v1

- Date: YYYY-MM-DD
- Decision owner: repository owner

## Context

Tools in several repositories and two languages are called by each other and by LLM agents. Divergent output formats, exit codes and config conventions make failures look like successes and force agents to scrape text.

## Decision

This repository implements [platform-contract/1](../PLATFORM_CONTRACT.md) in full. Deviations: none.

## Consequences

New commands emit the envelope; error codes come from the shared catalog; CI runs the shared `just` recipes. Breaking changes to the public surface require a new ADR.

## Verification

`just check` (includes `tests/contract/` and the error-catalog tests in both languages).
