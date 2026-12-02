# Branch protection

Branch protection is an explicit administrator action; the template does not change settings. Verify
the state after applying it.

Required status checks (stable names, never matrix labels):

- `standard / conformance`
- `quality / gate`
- `review / gate`

Settings: require pull requests, dismiss stale approvals on new commits, disallow force pushes and
deletions, require linear history (squash merge). The owner remains the merge authority.

## Review gate limit

`review / gate` accepts a maintainer approval of the current head SHA, or a maintainer comment
`review-attested: <40-hex head SHA>`. A pull request author cannot satisfy it by editing a checkbox
in the PR body. When agents and the owner share one GitHub account, automation cannot prove that the
reviewing model differs from the implementing model; the owner's attestation of the SHA is the
control, and the PR records the actual models.
