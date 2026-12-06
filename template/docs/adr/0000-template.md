---
title: Decision template
summary: Decision record structure and evidence
section: Decisions
status: Proposed
---

# ADR NNNN. Decision title

- Date: YYYY-MM-DD
- Decision owner: role (and reviewer)
- Evidence: issue, PR, affected contracts and consumers

## Context

Copy this file to a uniquely numbered decision file. Change `title` and `summary` in the
front matter and update `status` after review.

The problem, the invariants that must hold, and constraints already accepted.

## Alternatives

Feasible options compared on observable criteria (behavior, cost, risk, compatibility), with the evidence available for each.

## Decision

The choice, the affected versions and the public surface it changes (commands, tools, schemas, error codes, config).

## Consequences

Compatibility and migration, rollout order, failure behavior, follow-up work items.

## Verification

Tests or checks that prove the decision is implemented (ids, commands, environments).
