# Branch protection

An administrator configures and verifies branch protection after the workflows reach the protected
branch. Require PRs and linear history (squash merge), and disallow force pushes and branch
deletions.

Require these status checks:

- `standard / conformance`
- `quality / gate`
- `review / gate`

Conformance compares `.standard/baseline.json` with the base branch and fails closed when it
cannot read the base.

## Model record (default)

With `review_policy = "model-record"`, set the number of required platform review approvals to
zero. Agents with merge permissions may squash-merge their own PRs after an independent review by
a different model and green required checks. Record the review in the PR description under
`## Review record`:

- `Implementing model:` names the model that made the change.
- `Reviewing model:` names the different model that completed the review. Replace `pending`
  once the review is complete.
- `Reviewed head SHA:` gives the full SHA of the reviewed PR head.

The gate reads the current description and head from the forge API. Editing the PR description
reruns the gate. After a push, get an independent review of the new head and update the record.
The check validates the recorded models and SHA. The agents are responsible for carrying out
the independent review.

## Owner approval (opt-in)

Set `review_policy = "owner-approval"` in Copier and in `.repo-standard.toml`. Existing
repositories can select the policy with `copier update --data review_policy=owner-approval`
and then update their repository-owned `.repo-standard.toml`. An omitted setting defaults to
`model-record`.

- The gate reads maintainers from `CODEOWNERS` at the protected base commit. If the base
  has no owners configured, it uses the workflow's bootstrap maintainers.
- The latest decisive review per maintainer counts. Approval must apply to the current
  head SHA. An outstanding request for changes from a maintainer blocks the gate.
- A maintainer can attest with a PR comment `review-attested: <40-hex head SHA>`. Rerun
  `review / gate` after posting the comment.
- GitHub reevaluates the gate on submitted or dismissed reviews. Enable dismissal of stale
  approvals in branch protection. On Forgejo, rerun the gate after an approval or dismissal.

## GitHub

The review job runs the pinned reusable workflow and reads PR metadata from the GitHub API
without checking out PR code. Protect the caller workflow files with branch rules or CODEOWNERS
review since GitHub loads the caller from the pull request.

## Forgejo profile

Require the check contexts as reported by the instance. They may include the trigger event. The
review workflow must be on the protected base branch for `pull_request_target` to use it.
