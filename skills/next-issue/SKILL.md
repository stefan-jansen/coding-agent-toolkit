---
name: next-issue
description: 'After `/plan-issues`: "implement the next issue", "pick up the next ticket", "do the next one", or `/next-issue`. Claims the first ready issue of the active milestone by pushing branch issue-<N>, implements it, and opens its PR.'
user-invocable: true
---

# next-issue - claim and implement the next ready issue

You are running the **NEXT-ISSUE** step of the workflow. Your job is to claim
ONE ready GitHub issue of the active milestone and deliver it as one branch
and one PR that closes it. Every issue has its own branch `issue-<N>` and its
own PR, so issues close as their PRs merge, and sessions on different machines
never share a branch.

This step is **host-neutral**: same contract on Claude and Codex. The verbs are
`gh`, `git`, and whatever the project's test runner is (`uv run pytest`, `npm
test`, etc.).

## Arguments

Parse these from the user's invocation (any order):

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | no | current repo via `gh repo view --json nameWithOwner` | Target GitHub repo |
| `--milestone <title>` | no | the most recently active milestone with open issues | Restrict picking to this milestone |
| `--issue <N>` | no | the first ready issue (below) | Explicitly target one; also the way to run a one-issue plan, which has no milestone |
| `--dry-run` | no | false (act) | Print what would happen, change nothing |

**Default behavior** is to act, not dry-run - implementing code is the point of
the verb. `--dry-run` is for "show me what's next" without starting work.

Unlike `/plan-issues`, `next-issue` mutates the working tree by design. Use
`--dry-run` to preview the pick without touching code.

## What "active milestone" means

If `--milestone` is not given, resolve it like this:

1. List open milestones in the repo:
   `gh api "repos/<owner>/<repo>/milestones?state=open" --jq '.[].title'`
2. If exactly one is open → pick it.
3. If multiple → ask the user, listing them with their open-issue count from
   `gh issue list --milestone "<title>" --state open --json number`.
4. If zero → tell the user there's nothing to pick up and stop. Suggest
   `/plan-issues` or a new milestone. A one-issue plan has no milestone: run
   with `--issue <N>`.

## What "next issue" means, and the claim

`select_issue.py` beside this file picks and claims; never pick by hand. Run it
in the checkout, with `<who>` naming this machine and session (Claude:
`"$(hostname -s) claude $CLAUDE_CODE_SESSION_ID"`; Codex: `"$(hostname -s) codex
<session id>"`):

```bash
python3 "<skill-dir>/select_issue.py" --repo <owner>/<repo> --milestone "<title>" --claim --who "<who>"
python3 "<skill-dir>/select_issue.py" --repo <owner>/<repo> --issue <N> --claim --who "<who>"   # one issue
```

An issue is **ready** when it is open, is not a parent issue an earlier version
of plan-issues created (body contains `<!-- plan-issues:parent -->`; ship closes
it with the milestone), every issue it is "blocked by" is closed, and no branch `issue-<N>` exists on the
remote. The pick is the first ready issue in plan order (the `Issue N` of its
Plan reference footer). A claim this session already holds (its PR says
`claimed by <who>`) is resumed before anything new is claimed.

`--claim` pushes `issue-<N>` from the default branch with one empty commit
`claim #<N> by <who>`, without force, and opens a draft PR (a plain one where
the repo's plan has no drafts) whose body is `Closes #<N>.` plus the claim
marker. Git refuses the push when the branch already exists, so of two sessions
claiming at once exactly one wins; the other moves to the next ready issue on
its own. The script prints the branch and the PR number. Exit 3 means nothing
is ready: it lists each open issue with the reason (claimed by whom, blocked by
which issue). Every skipped issue is someone else's or waits on a blocker, so
report that and stop; when no open plan issue is left, the milestone is done.

Never take over a branch another session holds, and never delete one: a stale
claim is reported, and the person decides.

A claim held is work owed. End a turn with a claimed PR open only when the work
cannot go on without a person or an event this session cannot cause (a stop
condition below, an expired credential, a review verdict). Then add one line
`Blocked: <what is needed, from whom>` to the PR body and say the same in the
reply; remove the line when the work resumes. In a Claude session the plugin's
Stop hook (`claim_stop_guard.py`) refuses to end the turn while a PR claimed by
this session has no such line, unless a background task or scheduled wakeup of
the session is pending.

## GitHub remote

Do not assume `origin` is the GitHub repository. It can be a fork, with the
target repository under `upstream`, or a local mirror with GitHub under another
name. Resolve the remote whose URL is `<owner>/<repo>` once, and name it in
every fetch and push below:

```bash
GH_REMOTE=$(git remote -v | grep -E "github\.com[:/]<owner>/<repo>(\.git)?[[:space:]]" | cut -f1 | head -1)
[ -n "$GH_REMOTE" ] || { echo "no remote points at github.com/<owner>/<repo>" >&2; exit 1; }
```

## Branch

Work on the claimed branch, in this checkout or a worktree:

```bash
git fetch "$GH_REMOTE" issue-<N>
git switch issue-<N> 2>/dev/null || git switch -c issue-<N> --track "$GH_REMOTE/issue-<N>"
```

Never commit to the default branch (`main` / `master`).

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
      an older plan may still lack fields in the others. When its issues have `Closes:`
      lines, also run `verification premises check`, `verification claims list` and
      `verification closure check` on the plan.
   3. Run `materialize.py --apply` from the plan-issues skill directly. The skill itself
      would start another next-issue. It creates only the new issue and its links. After a
      one-issue plan, link the two yourself, or the rest can be picked up too early:
      `gh api repos/<owner>/<repo>/issues/<new>/dependencies/blocked_by -F issue_id=<id>`,
      with the `id` field of this issue, not its number.
   4. Once the new issue exists, reduce this issue's body on GitHub to match the plan (REST
      `PATCH`), since nothing later edits the text of an existing issue. Keep its Plan
      reference footer and `<!-- plan-issues` markers, by which later runs recognise it.
      In the text above the footer, name other issues by their GitHub numbers.
   5. Finish this issue on the claim you hold. Name the split in your report.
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
   a refusal changes nothing: no closing commit, no push of one, the PR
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

## Commit message format

```
<type>(<scope>): <imperative summary>

<one or two paragraphs explaining the change and why it's shaped this way>

Closes #<N>.
```

`<type>` follows conventional commits (`feat`, `fix`, `docs`, `refactor`,
`test`, `chore`). `<scope>` is the area, lowercased.

A code reviewer that reads commits, such as roborev, does not see the issue. So the
message of every commit you want reviewed also says what the change is for, copied from
the issue:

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

```bash
git push "$GH_REMOTE" issue-<N>
```

The claim opened the PR. PR body template. Fill it with the evidence `/ship` checks
(`../ship/check_pr.py`) and keep the first line and the claim marker as the
script wrote them:

```markdown
Closes #<N>.

<!-- next-issue:claim -->
claimed by <who>

## Reuse

<what was searched (paths, packages), what was reused, and why anything new duplicates nothing>

## Performance

<input size and measured runtime for code over data; otherwise "not data-bound">

## Tests

<each test or command the issue's Tests section names, the defect it catches, and the run in which it failed on that defect>
```

Write it with the REST API and mark the PR ready once the suite is green and
the gate passed:

```bash
gh api -X PATCH "/repos/<owner>/<repo>/pulls/<num>" -f body="$NEW_BODY"
gh pr ready <num> --repo <owner>/<repo>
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
  branch:      issue-<N>         (yours, resumed / will claim)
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
  commit, the PR stays a draft, nothing closed or published; name each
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
## HH:MM - next-issue #<N> shipped
- repo: <owner>/<repo>
- milestone: <title>
- issue: #<N> <title>
- commit: <sha7>
- branch: issue-<N>
- PR: #<n>
- tests: <count> passed
```

Then report: which issue is ready, its PR, and any frictions in the step itself,
listed as candidate issues for the toolkit at
https://github.com/stefan-jansen/coding-agent-toolkit/issues.

## Continue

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
