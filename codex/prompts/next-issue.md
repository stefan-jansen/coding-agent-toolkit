# /next-issue (Codex prompt)

Install to `~/.codex/prompts/next-issue.md` so it's invocable as `/next-issue`
in Codex. This is the Codex binding of the NEXT-ISSUE step - same
contract as the Claude `next-issue` skill
(`skills/next-issue/SKILL.md`).

---

Run the NEXT-ISSUE step. Claim ONE ready issue of the active milestone of the
current GitHub repo by pushing branch `issue-<N>`, implement it there, and
deliver it as one PR that closes it. Host-neutral: same contract on Claude and
Codex.

## Arguments

Parse from the user's invocation (any order):

- `--repo <owner/name>` - defaults to current repo from
  `gh repo view --json nameWithOwner --jq .nameWithOwner`.
- `--milestone <title>` - defaults to the most recently active open milestone.
- `--issue <N>` - defaults to the first ready issue; also how a one-issue plan,
  which has no milestone, is run.
- `--dry-run` - print what would happen; touch nothing.

**Act by default** (no `--apply` flag). `--dry-run` is the preview.

## Resolve milestone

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

```bash
python3 <toolkit>/skills/next-issue/select_issue.py --repo <owner>/<repo> --milestone "<title>" --claim --who "<who>"
python3 <toolkit>/skills/next-issue/select_issue.py --repo <owner>/<repo> --issue <N> --claim --who "<who>"   # one issue
```

Ready = open, not a parent issue an earlier plan-issues created
(`<!-- plan-issues:parent -->`; `/ship` closes it with the milestone), every
"blocked by" issue closed, no `issue-<N>` branch
on the remote. The pick is the first ready issue in plan order (the Plan
reference footer's `Issue N`); a claim this session already holds (PR says
`claimed by <who>`) is resumed first. `--claim` pushes `issue-<N>` from the
default branch with one empty commit `claim #<N> by <who>`, without force, and
opens a draft PR (plain where drafts are unavailable) whose body is
`Closes #<N>.` plus the claim marker. Git refuses a second push of the branch,
so of two concurrent claims one wins; the loser moves on by itself. Exit 3 =
nothing ready: report each listed reason and stop. Never take over or delete
another session's branch.

A claim held is work owed. End a turn with a claimed PR open only when the work
cannot go on without a person or an event this session cannot cause (a stop
condition below, an expired credential, a review verdict). Then add one line
`Blocked: <what is needed, from whom>` to the PR body and say the same in the
reply; remove the line when the work resumes. In a Claude session the plugin's
Stop hook (`claim_stop_guard.py`) refuses to end the turn while a PR claimed by
this session has no such line, unless a background task or scheduled wakeup of
the session is pending.

## GitHub remote

`origin` can be a fork or a local mirror. Use the remote whose URL is
`<owner>/<repo>` for every fetch and push; abort if none matches:

```bash
GH_REMOTE=$(git remote -v | grep -E "github\.com[:/]<owner>/<repo>(\.git)?[[:space:]]" | cut -f1 | head -1)
```

## Branch (one branch and one PR per issue)

```bash
git fetch "$GH_REMOTE" issue-<N>
git switch issue-<N> 2>/dev/null || git switch -c issue-<N> --track "$GH_REMOTE/issue-<N>"
```

Never commit to default branch.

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

**Fail-loud means fail-atomic**: when an error path raises (e.g. `ValueError`
on missing input), no prior step in the same logical operation should be
half-applied. Prefer a validation pre-pass before any state mutation.

## Test

Run the project's test runner (`uv run pytest -q`, `npm test`, etc.). Full
suite green before commit. If anything is red, fix or abort - never commit
red.

## Commit

Commit as you go on `issue-<N>`; the PR is squash-merged into one commit with
this message:

```
<type>(<scope>): <imperative summary>

<one or two paragraphs of why>

Closes #<N>.
```

`<type>` follows conventional commits. `Closes #N` fires when the PR merges. Do
NOT `gh issue close` manually - the merge is the trace.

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

## Push + PR

**Use shell `git` and `gh` only.** Do NOT call `codex_apps` / GitHub
connector tools (`github_create_blob`, `github_create_pull_request`,
`github_create_commit`, etc.) - they are gated by per-tool
`approval_mode` and cannot be used in headless / non-interactive runs.
Connector preference is a documented Codex behaviour that the
orchestration prompt must explicitly suppress.

```bash
git push "$GH_REMOTE" issue-<N>
```

The claim opened the PR. Fill its body with the evidence `/ship` checks
(`skills/ship/check_pr.py`), keeping the first line and claim marker:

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

To update the body, use the REST API:

```bash
gh api -X PATCH "/repos/<owner>/<repo>/pulls/<num>" -f body="$NEW_BODY"
gh pr ready <num> --repo <owner>/<repo>   # once the suite is green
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
  branch:      issue-<N>         (yours, resumed / will claim)
  skipped:     #<M> <reason>, ...

  Body of issue (first 30 lines):
  ...

Re-run without --dry-run to implement.
```

No claim, no tests, no file writes, no `gh` writes.

## Output

After a non-dry-run shipment, write a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md`, creating the
date directory first:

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

Report: which issue is ready, its PR, and any frictions in the step itself, as candidate
issues for the toolkit at https://github.com/stefan-jansen/coding-agent-toolkit/issues.

## Continue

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
