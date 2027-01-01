---
name: next-issue
description: 'After `/plan-issues`: "implement the next issue", "pick up the next ticket", "do the next one", or `/next-issue`. Claims the first ready issue of the active milestone by pushing branch issue-<N>, implements it, and opens its PR.'
user-invocable: true
---

# next-issue - claim and implement the next ready issue

You are running the **NEXT-ISSUE** step of the workflow. Your job is to claim
ONE ready GitHub issue of the active milestone and deliver it as one branch
in the code repository and one PR that closes the issue.

This step is **host-neutral**: same contract on Claude and Codex. The verbs are
`gh`, `git`, and whatever the project's test runner is (`uv run pytest`, `npm
test`, etc.).

## Arguments

Parse these from the user's invocation (any order):

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | no | current repo via `gh repo view --json nameWithOwner` | Issue repository |
| `--code-repo <owner/name>` | no | `--repo` | Code and PR repository |
| `--milestone <title>` | no | the most recently active milestone with open issues | Restrict picking to this milestone |
| `--issue <N>` | no | the first ready issue (below) | Work on this one only, then end (see "A session for one issue"); also the way to run a one-issue plan, which has no milestone |
| `--dry-run` | no | false (act) | Print what would happen, change nothing |

**Default behavior** is to act, not dry-run - implementing code is the point of
the verb. `--dry-run` is for "show me what's next" without starting work.

Unlike `/plan-issues`, `next-issue` mutates the working tree by design. Use
`--dry-run` to preview the pick without touching code.

## What "active milestone" means

With `--issue`, skip milestone selection. Otherwise resolve a missing milestone in the issue repository.

1. List open milestones in the repo:
   `gh api "repos/<owner>/<repo>/milestones?state=open" --jq '.[].title'`
2. If exactly one is open → pick it.
3. If multiple → ask the user, listing them with their open-issue count from
   `gh issue list --repo <issues> --milestone "<title>" --state open --json number`.
4. If zero → tell the user there's nothing to pick up and stop. Suggest
   `/plan-issues` or a new milestone. A one-issue plan has no milestone: run
   with `--issue <N>`.

## What "next issue" means, and the claim

`select_issue.py` beside this file picks and claims; never pick by hand. Use
`"$(hostname -s) claude $CLAUDE_CODE_SESSION_ID"` or
`"$(hostname -s) codex <session id>"` for `<who>`.

Run from the code checkout. Configure a GitHub remote for each repository.
Repeat the same arguments and identity when resuming in another checkout.

```bash
python3 "<skill-dir>/select_issue.py" --repo <issues> --code-repo <code> --milestone "<title>" --claim --who "<who>"
python3 "<skill-dir>/select_issue.py" --repo <issues> --code-repo <code> --issue <N> --claim --who "<who>"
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

## Implementation contract

You are the agent - the implementation is **what you do, not what the skill
tells you**. The skill's job is to set the boundaries.

1. **Read the issue body** for the contract: files to touch, tests to add,
   acceptance criteria, error semantics. Also read any `plan.md` /
   `spec.md` it references via the "Plan reference" footer.
2. **Stop when the work outgrows its issue**: more than 600 added lines of production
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
3. **Honor fail-loud-means-fail-atomic.** If your implementation has an error
   path that raises, no prior step in the same logical operation should be
   half-applied. Prefer a validation pre-pass before any state mutation.
   (This rule emerged from the 2026-06-15 host-swap probe.)
4. **Run tests before committing.** Use the project's test runner. If the
   suite has a fast subset, run that during iteration and the full suite
   once before commit. If anything fails, fix or abort - never commit red.
5. **Pass the issue gate before the closing commit.** When the issue's section
   in the plan has a `Closes:` line, the plan uses the verification regime, and
   the items it closes must be covered before the commit that closes the issue.
   With the suite green, and before `git commit`, run:

   ```bash
   verification coverage <plan-path> --issue <M>
   ```

   `<M>` is the plan's issue number from the "Plan reference" footer ("Issue M
   in milestone ..."), not the GitHub number. A non-zero exit is a refusal, and
   a refusal changes nothing: no closing commit, no push of one, any existing PR
   stays a draft, no issue or milestone closed, nothing published, no student-facing
   file written. Leave the working tree as it is, report each item the command
   named and why, and stop.

   Covering items is part of the implementation, and two ways are yours. Write
   the item's test, its `verification violate` declaration, and a `test` row in
   `<unit>/evidence.jsonl`. Or, when the test needs something a later issue in
   the plan delivers, record a `deferred` row naming that issue (`to_issue`, its
   plan number) and the missing prerequisite; that issue's gate then requires
   the item, and `verification deferrals <plan-path>` reports a deferral whose
   test could already run. A waiver (reason and date), `test-unreachable`
   (the missing prerequisite) and a `finding` (a test that fails on the current
   code for reasons outside this issue, filed where its owner sees it) are the
   author's decisions, and their rows carry `decided_by` and `date`, which
   coverage requires. A row with `decided_by` is the author's record: commit it
   as it stands. When an item needs one, propose it in your report and stop;
   never write such a row, or a `decided_by`, yourself.

   Once it passes, write the author's table and commit it, `evidence.jsonl` and
   `results/` with the closing commit:

   ```bash
   verification review-table <plan-path> --issue <M>
   ```

   Commits that close nothing, and every push, are never blocked. A plan whose
   issue has no `Closes:` line predates the regime and has no gate.
6. **Commit as you go, push at every checkpoint.** The branch is this issue's
   alone, so intermediate commits are fine; the PR is squash-merged into one
   commit whose message follows the format below.

## What the issue leaves in the work unit

The unit is the folder of the plan named in the Plan reference footer. Read `spec.md` and the
stored messages in `prompts/` there when the issue leaves a question open. Put what a later agent
needs and the pull request does not hold into `issues/<N>-<slug>/`, with the GitHub number and the
issue's key: measurements, intermediate results, approaches tried and rejected with the reason. For
an issue that delivers a finding and no code, write its `result.md` there: the answer first, the
evidence, how to repeat it, what stays open. Commit the folder. Write nothing when there is nothing
to keep. The file names in the unit are for this work; code for reuse belongs in the repository.

## Commit message format

```
<type>(<scope>): <imperative summary>

<one or two paragraphs explaining the change and why it's shaped this way>

Closes #<N>.
```

`<type>` follows conventional commits (`feat`, `fix`, `docs`, `refactor`,
`test`, `chore`). `<scope>` is the area, lowercased.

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

`Closes #N` fires when the PR merges to the default branch. Do NOT close the
issue with `gh issue close`: the merge is the trace.

## Push + PR

At the first real change, push the code branch and open its draft immediately.

```bash
git push "$GH_REMOTE" "$BRANCH"
python3 "<skill-dir>/select_issue.py" --repo <issues> --code-repo <code> --issue <N> --open-pr --who "<who>"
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

Write it with the REST API and mark the PR ready once the suite is green and
the gate passed:

```bash
gh api -X PATCH "/repos/<code>/pulls/<num>" -f body="$NEW_BODY"
gh pr ready <num> --repo <code>
```

Do **not** use `gh pr edit --body[-file]` for the body. On repos with
classic-projects history GitHub returns a GraphQL "Projects (classic) is
being deprecated" warning AND silently fails to update the body, with no
non-zero exit. The REST PATCH form above bypasses GraphQL entirely and
works on every repo.

## Dry-run

If `--dry-run` is passed, print this and stop:

```
next-issue - DRY RUN
  repo:        <owner>/<repo>
  milestone:   <title>           (<k> open issues)
  picking:     #<N> <title>      (select_issue.py without --claim)
  branch:      <code branch>         (yours, resumed / will claim)
  skipped:     #<M> <reason>, ...

  Body of issue (truncated to 30 lines):
  ...

Re-run without --dry-run to implement.
```

Do not claim, run tests or touch files in dry-run.

## Idempotency

- Re-running in the session that holds a claim resumes it: `select_issue.py`
  returns the same issue and opens no second PR.
- A claim held by another session is never picked; its issue is listed as
  `claimed by <who>`.

## Failure modes - fail loud

- `gh` not authenticated → print `gh auth login` hint, abort.
- No active milestone → suggest `/plan-issues`, abort.
- Nothing ready (exit 3) → report each skipped issue and its reason, stop.
- Test suite fails after implementation → leave the working tree untouched,
  do not commit, surface the failing output to the user.
- Branch is on default branch and you would have to commit there → abort.
- Issue gate refuses (`verification coverage` exits non-zero) → no closing
  commit, any existing PR stays a draft, nothing closed or published; name each
  uncovered item.

## Output to the user

At the end (non-dry-run), write a short record to a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md` (one file per
event, the convention the transition plugin and `/handoff` use). Create the
date directory first; it does not exist on the first write of a day:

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

Then report: which issue is ready, its PR, and any frictions in the step itself,
listed as candidate issues for the toolkit at
https://github.com/stefan-jansen/coding-agent-toolkit/issues.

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

Once the PR is ready, ship it: invoke the `ship` skill. In a private repo run it on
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
