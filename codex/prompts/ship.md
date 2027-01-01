# /ship (Codex prompt)

Install to `~/.codex/prompts/ship.md` so it's invocable as `/ship` in Codex.
This is the Codex binding of the SHIP step - same contract as the
Claude `ship` skill (`skills/ship/SKILL.md`).

---

Run the SHIP step. `/next-issue` delivers each
issue as a claim on `issue-<N>` followed by a PR at the first change.
Merge ready PRs that pass the gate and close the milestone once none of
its issues is left open.

This step is **host-neutral**: same contract on Claude and Codex. The verbs are
`gh` and `git`.

## Arguments

Parse these from the user's invocation (any order):

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | no | current repo via `gh repo view --json nameWithOwner --jq .nameWithOwner` | Code and PR repository |
| `--issue-repo <owner/name>` | no | `--repo` | Issue and milestone repository |
| `--milestone <title>` | no | the active milestone (resolved as in `/next-issue`) | Ship the ready PRs of this milestone |
| `--pr <N>` | no | every ready PR of the milestone | Ship this one PR |
| `--no-delete-branch` | no | false (delete) | Keep both the code and claim branches after merge |
| `--dry-run` | no | false (act) | Print what would happen, change nothing |

**Default behavior** is to act, not dry-run - landing the PRs is the point of
the verb. `--dry-run` prints the gate results without merging.

## Which PRs

With `--pr <N>`, that PR. Otherwise every open, non-draft PR whose body closes
an open issue of the milestone (`Closes #<N>.`, as `/next-issue` writes it, or
`Closes <owner>/<planning-repo>#<N>.` when the issues are in another repository), in
plan order (the `Issue N` of each issue's Plan reference footer). A draft PR is
still being worked on; leave it. A one-issue plan has no milestone: use `--pr`.

```bash
gh api --paginate "repos/<code>/pulls?state=open&per_page=100" \
  --jq '.[] | {number, title, draft, head: .head.ref, body}'
```

For open issues without a ready PR, report any draft or branch-only owner
from the code checkout. Leave these claims alone.

```bash
python3 <toolkit>/skills/next-issue/select_issue.py --repo <issues> --code-repo <code> --issue <N>
```

## Confirmation in public repos

`gh repo view <owner>/<repo> --json visibility --jq .visibility`. In a private
repo, merge every PR whose gates pass without asking. In a public repo, merging
to the default branch needs the user's OK: run every gate first, then ask once,
listing each PR that passed (number, title, the issue it closes) and each that
failed with its reasons. Merge only the PRs the user approves.
Before asking, add `Blocked: merge approval from the user` to each claimed PR's
body, and remove it before merging.

## Gates (per PR, before merge)

1. **Evidence.** Run the gate beside this file:

   ```bash
   python3 <toolkit>/skills/ship/check_pr.py --repo <owner/name> --pr <PR>
   ```

   It refuses (exit 1), naming each missing item, when the PR body lacks a
   non-empty `Reuse`, `Performance` or `Tests` section, or when its `Tests`
   section leaves out a test or command that an issue it closes names, or when
   a check the base branch requires is failed, cancelled, queued, still running
   or missing from the head commit altogether. A check the branch does not
   require is not gated, so a matrix job GitHub never schedules onto a runner
   does not block a merge the branch itself would accept; where the branch has
   no readable required list, every check is gated (a repo with no checks
   passes). An issue
   names one by starting a bullet with it in backticks, under its criteria or, in
   an older issue, in its `Tests` section;
   for a pytest id the test's name is enough in the PR. A section counts under
   any heading level, a bold line or a `<details><summary>` block. On a
   refusal, list the items and point at `/next-issue`, which writes the
   sections.
2. **Mergeable.** `gh pr view <PR> --json mergeable,mergeStateStatus`. If
   `mergeable` is `CONFLICTING` or `mergeStateStatus` is `DIRTY` or `BLOCKED`,
   surface the state and skip this PR. A `BEHIND` branch is updated first:
   `gh api -X PUT "repos/<owner>/<repo>/pulls/<PR>/update-branch"`, then wait
   for its checks.
3. **Required status checks green.** `check_pr.py` in gate 1 already refuses a
   head commit whose required checks are not all green, naming each one, and
   agrees with `mergeStateStatus` rather than holding a stricter line of its
   own. After an `update-branch` the head changes: run `check_pr.py` again once
   its checks finish.
4. **No item still deferred**, before the PR that closes the milestone's last
   open issue. When the plan uses the verification regime (its issues carry
   `Closes:` lines), run:

   ```bash
   verification milestone-check <plan-path> --closed <closed plan issue numbers and this one, comma-separated: 1,2,3>
   ```

   It exits non-zero while any item in `<unit>/evidence.jsonl` is still
   `deferred`, naming the item and the issue it was deferred to. A plan without
   `Closes:` lines skips this gate.

`--force` overrides gates 2 and 3 only. A PR without its evidence is fixed on
its branch, never merged as it stands; a deferred item is verified, or the
author records a waiver or `test-unreachable` for it. A refusal merges nothing,
closes nothing and deletes no branch.

Claude sessions also run this gate on any `gh pr merge` or merge API call
(the workflow plugin's merge guard). Codex has no such hook, so never merge an
issue PR any way but this step.

## Merge (each PR that passed)

**Use shell `gh` only.** Do NOT call `codex_apps` / GitHub connector tools
(`github_merge_pull_request`, `github_update_pull_request`, etc.) - they
are gated by per-tool `approval_mode` and cannot be used in headless runs.

Mark it ready if it is still a draft, then squash it into one commit whose body
keeps the closing footer:

```bash
gh pr ready <PR>   # only if draft
FOOTERS=$( { gh api "repos/<owner>/<repo>/pulls/<PR>" --jq .body
             gh api "repos/<owner>/<repo>/pulls/<PR>/commits" --jq '.[].commit.message'; } \
  | grep -Ei '^(closes|fixes|resolves) ([[:alnum:]_.-]+/[[:alnum:]_.-]+)?#[0-9]+' | sort -u)
gh pr merge <PR> --repo <owner>/<repo> --squash \
  --subject "<PR title>" \
  --body "<one-line summary>

$FOOTERS" \
  $( [ "<no-delete-branch>" = "false" ] && echo "--delete-branch" )
MERGE_SHA=$(gh api "repos/<owner>/<repo>/pulls/<PR>" --jq .merge_commit_sha)
```

### Sandbox fallback

In some host sandboxes `gh pr merge --delete-branch` is blocked
(typically because the sandbox restricts branch-deletion as a write
operation). When the command above fails with a permission error
rather than a real merge conflict, fall back to the underlying API
call which goes through different sandbox policy:

```bash
gh api -X PUT "repos/<owner>/<repo>/pulls/<PR>/merge" \
  -f merge_method=squash \
  -f commit_title="<PR title>" \
  -f commit_message="<body with all Closes footers>"
# Then delete the branch separately if --delete-branch was wanted:
gh api -X DELETE "repos/<owner>/<repo>/git/refs/heads/<branch>"
```

## After each merge

1. **The issue closed.** For an issue in another repository, use that repository here
   and in step 5. GitHub closes it a few seconds after the merge:
   `gh api "repos/<owner>/<repo>/issues/<N>" --jq .state` until `closed` (up to
   30 s). Still open → close it with
   `gh issue close <N> --repo <owner>/<repo> --reason completed --comment "Shipped in <MERGE_SHA>"`
   and report the lost footer as a candidate toolkit issue.
   After closure, unless `--no-delete-branch` was given, release a separate
   claim from the code checkout with the issue remote configured.

   ```bash
   python3 <toolkit>/skills/ship/release_claim.py --repo <code> --pr <PR>
   ```

   It checks the PR and owner and deletes only the matching claim at the
   checked commit. Repeating it after deletion is safe.
2. **Default branch advanced.** Fetch from the remote whose URL is
   `<owner>/<repo>`, not from `origin`, which can be a fork or a local mirror:

   ```bash
   GH_REMOTE=$(git remote -v | grep -E "github\.com[:/]<owner>/<repo>(\.git)?[[:space:]]" | cut -f1 | head -1)
   git fetch "$GH_REMOTE" && git log -1 "$GH_REMOTE/<default>" --format='%H %s'
   ```

3. **Local checkout.** If the user is on the merged PR head branch,
   `git switch <default> && git pull --ff-only && git branch -D <PR-head>`.
4. **Compare the result with the open issues.** When it changes what a later issue should
   do, or whether it is needed, follow "When the plan changes" in `~/.codex/prompts/plan-issues.md`: record the
   reason under `## Changes`, edit the plan, run `update_issues.py`. Ask the user only when
   the objective, a criterion, the scope or the cost changes. A session for one issue
   reports it instead.
5. **Close the milestone when it is done.** GitHub never closes a milestone by
   itself:

   ```bash
   python3 <toolkit>/skills/ship/close_milestone.py --repo <owner/name> --milestone <milestone-number>
   ```

   While an issue in the milestone is open it prints them and changes nothing.
   Once none is, it closes the milestone. A milestone an earlier plan-issues
   made also holds a parent issue (`<!-- plan-issues:parent -->`); when only
   that parent is left open, it closes the parent as completed, then the
   milestone.

   **Write the result when the milestone closes.** In the work unit (the folder of the
   plan), write `result.md` on about one page: whether the objective is true now; each
   criterion with its evidence (test, file or PR) and met, partly or not met; where the
   result differs from the approved plan and why; each request of the spec that was not
   done; what is left open and what nobody checked. Commit it. A milestone that closes
   with a criterion unmet says so in the first sentence.

When the milestone closed, print the backlog state for the whole repo. Both
commands only read; a hygiene violation or a reconciliation finding (R2-R11,
the report's last section) is reported and undoes nothing:

```bash
python3 <toolkit>/skills/backlog-review/issue_hygiene.py --repo <owner/name>
python3 <toolkit>/skills/backlog-review/backlog_review.py report --repo <owner/name>
```

## Dry-run

If `--dry-run` is passed, print this and stop:

```
ship - DRY RUN
  repo:        <owner>/<repo>   (private: merge on green | public: one question)
  milestone:   <title>          (<k> open issues)
  PR #<N> "<title>" closes #<n>:
    check_pr.py:       OK | REFUSE: <each missing item>
    mergeable:         <MERGEABLE | CONFLICTING | UNKNOWN> / <CLEAN | BEHIND | DIRTY | BLOCKED>
    checks:            <p passing, f failing, q pending>
  closes milestone:  yes | no (<open issues left>)
```

Do not run `gh pr ready`, `gh pr merge` or `close_milestone.py` in dry-run.

## Idempotency

- A PR already merged → skip its merge, run the steps after it anyway (this
  recovers a run that stopped between the merge and the milestone close).
- No ready PR and open issues in the milestone → go on as "Continue" says.
- Milestone already closed → `close_milestone.py` says so; nothing to do.

## Failure modes - fail loud

- `gh` not authenticated → print `gh auth login` hint, abort.
- `check_pr.py` refuses → list each missing item, point at `/next-issue`,
  skip the PR (not overridden by `--force`).
- PR has conflicts / failing checks → surface state, skip the PR.
- `verification milestone-check` refuses → name each deferred item and its
  issue, merge nothing, abort (not overridden by `--force`).
- `gh pr merge` fails → surface stderr, abort. Do NOT retry destructively.
- Issue still open after its merge → close it, report the lost footer.

## Output to the user

After a non-dry-run ship, write a short record to a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md` (one file per
event, the convention the transition plugin and `/handoff` use). Create the
date directory first; it does not exist on the first write of a day:

```bash
mkdir -p ".workspace/transitions/$(date +%Y-%m-%d)"
```

```markdown
## HH:MM - ship - <k> PRs merged in <milestone title>
- repo: <owner>/<repo>
- merged: #<PR> (closes #<n>) as <merge-sha7>, ...
- skipped: #<PR> <reason>, ...
- milestone: closed (with legacy parent #<p>), result in <path> | open (<open issues>)
```

Then report: the merges, anything skipped and why, and whether the milestone
closed. If anything fell out of spec (a lost footer, a milestone that had to be
hand-closed), list it as a candidate issue for the toolkit at
https://github.com/stefan-jansen/coding-agent-toolkit/issues.

## A supervisor starts workers

This section is for a session whose role is to supervise the milestone, on a machine that has a
`workbench` command. Such a session implements nothing and does not run next-issue. It starts one
worker for each ready issue:

```bash
workbench start --role worker --issue <owner>/<repo>#<N>
```

- A ready issue is open, has no open blocker, no branch `issue-<N>` and no line
  `Waits for: <what>`, except one whose date has passed.
- A research issue takes `--role investigator`.
- At most three workers run at once, and two only when their issues change different files.
- A worker ends with its issue. The next issue gets a new worker, never a message to an old one.

End the reply with `Waiting for: <owner>/<repo>#<N> ready - then review it`, with the number of a
running worker's issue. When its PR is ready, compare each criterion with its evidence. To return
the PR, name on it the criterion that fails, make it a draft again (`gh pr ready <PR> --undo`) and
tell its worker with `workbench send`. To accept it, run ship on it (`--pr <PR>`), then start a
worker for each issue that the merge made ready.

## Continue

In a session for one issue (its first message carries `Purpose: implement ...`, or
`next-issue` ran with `--issue <N>`), start no other issue: end with the record that
`next-issue` describes under "A session for one issue". While the milestone is open, a supervisor
follows "A supervisor starts workers". Any other session goes on:

After the merges, while the milestone is open, run next-issue on it: read and follow `~/.codex/prompts/next-issue.md`
with `--repo <issues> --code-repo <code> --milestone '<title>'`, since another milestone may be open.
Issues whose blockers just closed are ready now. Once the milestone closed, the
chain is done: report it.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.
