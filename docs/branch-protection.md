# Branch protection

An administrator configures and verifies branch protection after the workflows reach the protected
branch. Require PRs and linear history (squash merge), and disallow force pushes and branch
deletions.

Require these status checks on GitHub:

- `standard / conformance`
- `quality / gate`
- `review / gate`

Conformance compares `.standard/baseline.json` with the base branch and fails closed when it
cannot read the base. A base without `.copier-answers.yml` allows the first adoption to
establish its baseline. An adopted repository can initialize its Python ratchet in an
[up-to-date stage A3 PR](standard-ownership.md#stage-a3-baseline-initialization). Require
up-to-date branches before merging so concurrent initialization PRs are checked against the
current protected base. The conformance, quality, and review checks must pass for the PR head.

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
queues a fresh evaluation under the same required check. Review runs are grouped by PR and
an edit lets an active run finish. After a push, get an independent review of the new head
and update the record.
The check validates the recorded models and SHA. The agents are responsible for carrying out
the independent review.

## Owner approval (opt-in)

Set `review_policy=owner-approval` in Copier. Existing repositories can select it with
`just standard-update VERSION -d review_policy=owner-approval`, which also updates
`.repo-standard.toml`. An omitted setting defaults to `model-record`.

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
The [GitHub Actions queue](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)
can hold up to 100 pending review runs per PR, allowing bursts of edits to queue.

## Forgejo profile

Require the following PR commit status contexts, including their event suffixes:

- `standard / conformance (pull_request)`
- `quality / gate (pull_request)`
- `review / gate (pull_request_target)`

Forgejo uses the workflow name, job name and event in the commit status context.
The `edited` event shares the `pull_request_target` context with the other review events.
The conformance and quality runs triggered by a push have separate `(push)` contexts.
The quality gate requires the Linux result and, when the Windows capability is enabled,
the Windows result. Run both on the same PR head to qualify their runner labels, tools and
reported contexts.
To verify the names on your instance, inspect `statuses[].context` from
`GET /api/v1/repos/{owner}/{repo}/commits/{head_sha}/status` for a PR head.
[Forgejo's commit status implementation](https://codeberg.org/forgejo/forgejo/src/tag/v16.0.5/services/actions/commit_status.go).

Apply the required contexts once the workflows reach the protected branch. For the first
adoption PR, run the [local review gate](standard-ownership.md#forgejo-adoption) before merging.
