# Branch protection

Branch protection is an explicit administrator action; the template does not change settings. Verify
the state after applying it.

Required status checks (stable names, never matrix labels):

- `standard / conformance`
- `quality / gate`
- `review / gate`

Settings: require pull requests, dismiss stale approvals on new commits, disallow force pushes and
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
