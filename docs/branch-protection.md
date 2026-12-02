# Branch protection

Branch protection is an explicit administrator action; the template does not change settings. Verify
the state after applying it.

Required status checks (stable names, never matrix labels):

- `standard / conformance`
- `quality / gate`
- `review / gate`

GitHub settings: require pull requests, dismiss stale approvals on new commits, disallow force pushes and
deletions, require linear history (squash merge). The owner remains the merge authority.

## Review gate rules (rc8)

- Maintainers are read from `CODEOWNERS` at the protected **base** commit, never from the proposed change. If the base has no CODEOWNERS yet (first adoption), the logins in the caller's `bootstrap-maintainers` input are used.
- A reviewer's latest decisive review counts: a later `CHANGES_REQUESTED` cancels an earlier approval; an approval counts only for the current head SHA.
- `.github/workflows/review.yml` runs on `pull_request` and `pull_request_review` (submitted, dismissed), so a new approval re-evaluates the gate. A comment attestation does not trigger a run: re-run the `review / gate` job after posting it.
- Conformance compares `.standard/baseline.json` with the base branch and fails closed when the base cannot be read.
- Because the workflow files of a pull request come from the pull request itself, protect the workflow files with branch rules or CODEOWNERS review as well.

## Review gate limit

`review / gate` accepts a maintainer approval of the current head SHA, or a maintainer comment
`review-attested: <40-hex head SHA>`. A pull request author cannot satisfy it by editing a checkbox
in the PR body. When agents and the owner share one GitHub account, automation cannot prove that the
reviewing model differs from the implementing model; the owner's attestation of the SHA is the
control, and the PR records the actual models.

## Forgejo profile

Require the Forgejo check contexts corresponding to `standard / conformance`, `quality / gate`
and `review / gate`. Use the context strings reported by the instance, which may include the
trigger event. The review workflow must already be on the protected base branch for
`pull_request_target` to use it.

Agents squash-merge their own PRs after an independent review by a different model and green checks.
The review gate reads the current PR description through the Forgejo API. Under `## Review record`,
fill in `Implementing model:`, `Reviewing model:` and `Reviewed head SHA:`. The reviewer must
differ from the implementing model and must have completed the review. The SHA must match the
current PR head. Editing the description reruns the gate. After a new push, get an independent
review of the new head and update the record.
