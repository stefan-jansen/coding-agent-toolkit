# /next-issue (Codex prompt)

Install to `~/.codex/prompts/next-issue.md` so it's invocable as `/next-issue`
in Codex. This is the Codex binding of the NEXT-ISSUE step - same
contract as the Claude `next-issue` skill
(`skills/next-issue/SKILL.md`).

---

Run the NEXT-ISSUE step. Claim ONE ready issue of the active milestone of the
issue repository by pushing branch `issue-<N>`, implement it in the code repository, and
deliver it as one PR that closes it. Host-neutral: same contract on Claude and
Codex.

## Arguments

Parse from the user's invocation (any order):

- `--code-repo <owner/name>` - code and PR repository, defaults to `--repo`.
- `--repo <owner/name>` - issue repository, defaults to current repo from
  `gh repo view --json nameWithOwner --jq .nameWithOwner`.
- `--milestone <title>` - defaults to the most recently active open milestone.
- `--issue <N>` - work on this one only, then end (see "A session for one issue");
  defaults to the first ready issue. Also how a one-issue plan, which has no
  milestone, is run.
- `--dry-run` - print what would happen; touch nothing.

**Act by default** (no `--apply` flag). `--dry-run` is the preview.

## Resolve milestone

With `--issue`, skip this step. Otherwise use the issue repository.

```bash
gh api "repos/<owner>/<repo>/milestones?state=open" --jq '.[].title'
```

- One open → pick it.
- Multiple → ask, list with open-issue counts.
- Zero → suggest `/plan-issues`, abort. A one-issue plan has no milestone: use
  `--issue <N>`.

## Pick and claim

`select_issue.py` picks and claims; never pick by hand. `<who>` names this
machine and session: `"$(hostname -s) codex <session id>"`.

Run from the code checkout. Configure a GitHub remote for each repository.
Repeat the same arguments and identity when resuming in another checkout.

```bash
python3 <toolkit>/skills/next-issue/select_issue.py --repo <issues> --code-repo <code> --milestone "<title>" --claim --who "<who>"
python3 <toolkit>/skills/next-issue/select_issue.py --repo <issues> --code-repo <code> --issue <N> --claim --who "<who>"
```

A ready issue is open, has no open blockers, waits for nothing else, has no
`issue-<N>` branch in the issue repository and lacks the legacy
parent marker `<!-- plan-issues:parent -->`.
The selector resumes this session's claim first, by commit or by an existing
PR marked `claimed by <who>`. Otherwise it takes the first ready issue in plan
order (the Plan reference footer's `Issue N`).

An issue that waits for a person, an event or a date carries the line `Waits for: <what>`
at the beginning of a line of its text, outside of code and comments, with the last day of the
wait at the end if there is one: `Waits for: the review, 2027-01-08`. The selector skips it
until the day after that date. Without a date, remove the line when the wait is over.

`--claim` creates `issue-<N>` from the issue repository's default branch with
the empty commit `claim #<N> by <who>` and opens no PR. Git allows only one
creator. Other sessions try the next ready issue. Exit 3 means nothing is ready.
Report the listed reasons and stop. Never take over or delete a stale claim.

End a turn holding a claim only when a person or an external event must unblock
it. Add `Blocked: <what is needed, from whom>` to the issue body before a PR
exists or to the PR body afterwards. Say the same in the reply and remove the
line on resumption. Claude's Stop hook (`claim_stop_guard.py`) checks open PRs
and claims on the checkout's GitHub remotes unless a task or wakeup is pending.

## Code branch

Use the printed code branch as `BRANCH`. Set `GH_REMOTE` to the code repository's
remote in `git remote -v` and verify both URLs. `origin` may be a fork or mirror.
Run `git fetch "$GH_REMOTE"` and choose one of the following.

- For the original `issue-<N>` or a resumed code branch, use `git switch "$BRANCH"`
  or `git switch -c "$BRANCH" --track "$GH_REMOTE/$BRANCH"` if absent locally.
- For a new `issue-<N>-from-<owner>/<issue-repo>`, run
  `git switch -c "$BRANCH" "$GH_REMOTE/<default>"`. Keep issue history out of it.

Never commit to the default branch. Across repositories use
`Closes <owner>/<issue-repo>#<N>.` wherever the templates show `Closes #<N>.`
Write commit messages and PR evidence without copying private titles or text.

## Implement

You ARE the implementation. Read the issue body - files, tests, acceptance.
Read any `plan.md` / `spec.md` referenced via the body's "Plan reference"
footer. Then write the code.

**Stop when the work outgrows its issue**: more than 600 added lines of production
code, or more than 300 and twice the `Size:` line, unless that line says
`one issue because`. Count them before each push: fetch, then add up the added lines
of the production files in `git diff --numstat "$GH_REMOTE/<default>...HEAD"`. Then
deliver the part that has its own check, and move the rest to a new issue:

1. In `plan.md`, reduce this issue to that part and append the rest as the last issue,
   with a new `Key:` and `Blocked by:` this one. Give a later issue that needs the rest
   a `Blocked by:` the new one. After a one-issue plan, write the rest as a one-issue
   plan of its own.
2. Run `check_plan.py --strict` and clear every line about an issue you wrote or changed;
   an older plan may still lack fields in the others, or its review. When its issues have `Closes:`
   lines, also run `verification premises check`, `verification claims list` and
   `verification closure check` on the plan.
3. Add the split to `## Changes` at the end of the plan. Then run `update_issues.py
   --overwrite <N> --apply` from the plan-issues skill, with this issue's number, since you
   hold its claim. It creates the new issue with its links and reduces the text of this one.
   After a one-issue plan, run `materialize.py --apply` on the plan of the rest and link the
   two yourself, or the rest can be picked up too early:
   `gh api repos/<owner>/<repo>/issues/<new>/dependencies/blocked_by -F issue_id=<id>`,
   with the `id` field of this issue, not its number.
4. Finish this issue on the claim you hold. Name the split in your report.

**Fail-loud means fail-atomic**: when an error path raises (e.g. `ValueError`
on missing input), no prior step in the same logical operation should be
half-applied. Prefer a validation pre-pass before any state mutation.

## What the issue leaves in the work unit

The unit is the folder of the plan named in the Plan reference footer. Read `spec.md` and the
stored messages in `prompts/` there when the issue leaves a question open. Put what a later agent
needs and the pull request does not hold into `issues/<N>-<slug>/`, with the GitHub number and the
issue's key: measurements, intermediate results, approaches tried and rejected with the reason. For
an issue that delivers a finding and no code, write its `result.md` there: the answer first, the
evidence, how to repeat it, what stays open. Commit the folder. Write nothing when there is nothing
to keep. The file names in the unit are for this work; code for reuse belongs in the repository.

## Test

Run the project's test runner (`uv run pytest -q`, `npm test`, etc.). Full
suite green before commit. If anything is red, fix or abort - never commit
red.

## Commit

Commit as you go on the code branch; the PR is squash-merged into one commit with
this message:

```
<type>(<scope>): <imperative summary>

<one or two paragraphs of why>

Closes #<N>.
```

`<type>` follows conventional commits. `Closes #N` fires when the PR merges. Do
NOT `gh issue close` manually - the merge is the trace.

A code reviewer that reads commits, such as roborev, does not see the issue. So the
message of every commit you want reviewed also says what the change is for, in terms safe
for the code repository:

```
Requirement: <what must be true afterwards, in one or two sentences>
Cases: <the cases the issue names, and what must happen in each>
Check: <the command that shows it>
```

Then it says what was changed, how, and what was left out on purpose with the reason.
A reviewer given the issue and such an account found more real defects than one that
saw only the change.

Do not write a known defect into the message. It belongs in a fix or in your report.

## Push + PR

**Use shell `git` and `gh` only.** Do NOT call `codex_apps` / GitHub
connector tools (`github_create_blob`, `github_create_pull_request`,
`github_create_commit`, etc.) - they are gated by per-tool
`approval_mode` and cannot be used in headless / non-interactive runs.
Connector preference is a documented Codex behaviour that the
orchestration prompt must explicitly suppress.

At the first real change, push the code branch and open its draft immediately.

```bash
git push "$GH_REMOTE" "$BRANCH"
python3 <toolkit>/skills/next-issue/select_issue.py --repo <issues> --code-repo <code> --issue <N> --open-pr --who "<who>"
```

`--open-pr` checks ownership and the pushed diff against the code repository's
default branch. It refuses an unchanged branch and returns an existing PR
on retry. Where drafts are unavailable it opens a plain PR. Across repositories
the generated title uses only the issue reference. Replace it with a public
description of the change.

**PR body template.** Keep the generated closing line and claim marker
when filling in the evidence.

```markdown
Closes #<N>.

<!-- next-issue:claim -->
claimed by <who>

## Reuse

<what was searched (paths, packages), what was reused, and why anything new duplicates nothing>

## Performance

<input size and measured runtime for code over data; otherwise "not data-bound">

## Tests

<each test or command the issue names under its criteria, the defect it catches, and the run in which it failed on that defect>
```

To update the body, use the REST API:

```bash
gh api -X PATCH "/repos/<code>/pulls/<num>" -f body="$NEW_BODY"
gh pr ready <num> --repo <code>   # once the suite is green
```

Do **not** use `gh pr edit --body[-file]`. On repos with classic-projects
history it returns a GraphQL "Projects (classic) is being deprecated"
warning AND silently fails to update the body with no non-zero exit. The
REST PATCH form bypasses GraphQL and works on every repo.

## Dry-run

```
next-issue - DRY RUN
  repo:        <owner>/<repo>
  milestone:   <title>           (<k> open issues)
  picking:     #<N> <title>      (select_issue.py without --claim)
  branch:      <code branch>         (yours, resumed / will claim)
  skipped:     #<M> <reason>, ...

  Body of issue (first 30 lines):
  ...

Re-run without --dry-run to implement.
```

No claim, no tests, no file writes, no `gh` writes.

## Output

After a non-dry-run implementation, write a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md`, creating the
date directory first:

```bash
mkdir -p ".workspace/transitions/$(date +%Y-%m-%d)"
```

```markdown
## HH:MM - next-issue #<N> ready
- repo: <owner>/<repo>
- milestone: <title>
- issue: #<N> <title>
- commit: <sha7>
- branch: <code branch>
- PR: #<n>
- tests: <count> passed
```

Report: which issue is ready, its PR, and any frictions in the step itself, as candidate
issues for the toolkit at https://github.com/stefan-jansen/coding-agent-toolkit/issues.

## A session for one issue

With `--issue <N>`, or when the session's first message carries
`Purpose: implement <owner>/<repo>#<N>`, the session is for the named issue only.
It ends once the issue's PR is merged, or is ready where the merge needs the user's
confirmation. Where a supervisor runs the milestone, leave the PR ready and do not run ship: the
supervisor reviews it, merges it and starts the next worker. Claim no other issue, also when one is
ready: whoever started the session starts the next one. A follow-up you find goes under
`Left open`. So does a result that
changes another issue of the plan, with its key and the evidence; whoever runs the milestone
changes the plan.

End the last reply with this record, one line each, in this order. It stays in
the reply; do not copy it to GitHub. Leave out duration, model and tokens, which
the transcript already holds.

```
Purpose: implement <owner>/<repo>#<N>
Outcome: <what is true now, with the numbers that show it>
Results: <PRs and files a reader opens, separated by commas>
Left open: <what remains, or none>
Not checked: <what nobody tried, or none>
```

A purpose may name several issues, separated by commas; the session ends after the
last of them.

## Continue

A session for one issue ships its PR and stops there; under a supervisor it leaves the PR ready.
Any other session goes on:

Keep the same repository arguments on every next-issue run. For ship, pass
`--repo <code> --issue-repo <issues>` and use the code repository's visibility.

Once the PR is ready, ship it: read and follow `~/.codex/prompts/ship.md`. In a private repo run it on
this PR (`--pr <num>`); it merges the PR when its gates pass and then runs this
step again for the next ready issue. In a public repo, run this step again
(same `--milestone`) first, and run ship once nothing is ready (exit 3), so its one merge question
covers every PR ready at that point. When `select_issue.py` exits 3 and no PR
waits for ship, report whether the milestone is done or what blocks it.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.

## Failure modes

Fail loud. `gh` unauth → abort with `gh auth login` hint. No active milestone →
suggest `/plan-issues`. Nothing ready (exit 3) → report the reasons, stop. Tests
red → leave tree dirty, surface output, no commit. On default branch with no
feature branch resolvable → abort.
