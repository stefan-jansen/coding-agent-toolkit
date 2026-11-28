---
name: ship
description: 'After every milestone issue has a commit on the PR branch: "ship the milestone", "merge the PR", "close out the milestone", or `/ship`. Refuses a PR without Reuse, Performance and Tests sections or with an unreferenced milestone issue; squash-merges, closes the milestone, reports backlog hygiene.'
user-invocable: true
---

# ship - close out the active milestone

You are running the **SHIP** step of the workflow. Your job is to take
the milestone's open PR - built up one commit at a time by `/next-issue` - and
land it on the default branch, then verify that all milestone issues auto-closed
and close the milestone.

This step is **host-neutral**: same contract on Claude and Codex. The verbs are
`gh` and `git`.

## Arguments

Parse these from the user's invocation (any order):

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | no | current repo via `gh repo view --json nameWithOwner --jq .nameWithOwner` | Target GitHub repo |
| `--milestone <title>` | no | the active milestone (resolved as in `/next-issue`) | Restrict to this milestone |
| `--pr <N>` | no | the open PR whose milestone matches | Override PR pick |
| `--no-delete-branch` | no | false (delete) | Keep the feature branch after merge |
| `--no-close-milestone` | no | false (close) | Leave the milestone open after merge |
| `--dry-run` | no | false (act) | Print what would happen, change nothing |

**Default behavior** is to act, not dry-run - landing the PR is the point of
the verb. `--dry-run` is for "show me the ship checklist" without merging.

## What "active milestone" means

Same resolution as `/next-issue`:

1. List open milestones: `gh api "repos/<owner>/<repo>/milestones?state=open" --jq '.[].title'`.
2. One open → pick it.
3. Multiple → ask the user, listing them with open-issue counts.
4. Zero → tell the user there's nothing to ship and stop.

## What "the milestone's PR" means

```bash
gh pr list --repo <owner>/<repo> --state open \
  --json number,headRefName,milestone,isDraft,title \
  --jq '.[] | select(.milestone.title == "<title>")'
```

- Exactly one open PR with that milestone → use it.
- More than one → ask the user which to ship.
- Zero → suggest `/next-issue` (no work has landed yet) and abort.

If `--pr <N>` is passed, fetch that PR and verify its milestone matches.

## Readiness checklist (pre-merge)

Ship is the gate. Verify ALL of these before merging:

1. **Evidence and closing references.** Run the gate beside this file:

   ```bash
   python3 "<skill-dir>/check_pr.py" --repo <owner/name> --pr <PR>
   ```

   It refuses (exit 1), naming each missing item, when the PR body lacks a
   non-empty `Reuse`, `Performance` or `Tests` section, when the PR has no
   milestone, or when an open issue in the milestone (the parent issue
   included) is not in the PR's closing references: `close/fix/resolve #N` in
   the PR body or a commit message, or GitHub's linked closing issues. A
   section counts under any heading level, a bold line or a
   `<details><summary>` block. On a refusal, list the items and point at
   `/next-issue`, which writes the sections and the footers.
2. **Mergeable.** `gh pr view <PR> --json mergeable,mergeStateStatus`. If
   `mergeable` is `CONFLICTING` or `mergeStateStatus` is `DIRTY` or `BLOCKED`,
   surface the state and abort (resolution is out of band).
3. **Status checks green** (if any). `gh pr checks <PR>`. If any check is
   failing or pending, surface and abort. If the repo has zero checks
   configured, skip this gate.
4. **PR body checklist consistent.** Optional: read the PR body. If it
   contains a `- [ ] #<N>` for a milestone issue, that's a hint the PR isn't
   ready - surface and ask whether to proceed anyway. `check_pr.py` above is
   the load-bearing gate; the checkboxes are a courtesy.

5. **No item still deferred.** When the milestone's plan uses the
   verification regime (its issues carry `Closes:` lines), run:

   ```bash
   verification milestone-check <plan-path> --closed <plan numbers of closed issues>
   ```

   It exits non-zero while any item in `<unit>/evidence.jsonl` is still
   `deferred`, naming the item and the issue it was deferred to, and says when
   that issue closed without verifying it. This is the only verification check
   at milestone close: every other item was gated by its own issue. A plan
   without `Closes:` lines predates the regime and skips this gate.

If any gate fails and the user has not passed `--force`, abort with a clear
explanation of which gate failed. `--force` does not override gates 1 and 5. A
PR without its evidence or with an unreferenced issue is fixed on the branch,
never merged as it stands. Nor does it override gate 5: an item
still deferred is resolved by verifying it, or by the author recording a
waiver or `test-unreachable` for it, before the milestone ships. A refusal
merges nothing, closes no issue or milestone and deletes no branch.

## Mark ready (if draft)

If `gh pr view <PR> --json isDraft --jq .isDraft` is `true`:

```bash
gh pr ready <PR>
```

If already ready, skip.

## Squash merge

The convention is **one PR per milestone, squashed into one commit on
the default branch**. The squash subject defaults to the PR title (which by
`/next-issue` convention is the milestone title). The squash body should
preserve every `Closes #<N>` footer so GitHub closes all milestone issues.

```bash
gh pr merge <PR> --squash \
  $( [ "<no-delete-branch>" = "false" ] && echo "--delete-branch" )
```

`gh pr merge --squash` opens an editor by default for the squash message. To
keep this non-interactive, build the squash body explicitly:

```bash
# Collect all Closes footers from the PR commits
FOOTERS=$(gh pr view <PR> --json commits \
  --jq '.commits[].messageBody' | grep -Ei '^(closes|fixes|resolves) #[0-9]+' | sort -u)

# Use the PR title as subject; one short paragraph + all footers as body
gh pr merge <PR> --squash \
  --subject "<PR title>" \
  --body "<one-line summary>

$FOOTERS" \
  $( [ "<no-delete-branch>" = "false" ] && echo "--delete-branch" )
```

Capture the resulting merge commit SHA:

```bash
MERGE_SHA=$(gh pr view <PR> --json mergeCommit --jq .mergeCommit.oid)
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

Codex discovered this fallback unprompted during the 0.3.0 dogfood
ship - documenting it here makes the skill self-contained when the
host can't run `gh pr merge` directly.

## Post-merge verification

1. **All milestone issues now closed.** Re-list:
   `gh issue list --repo <owner>/<repo> --milestone "<title>" --state open --json number`.
   Expect an empty array. If anything is still open, the squash body may have
   lost a footer - surface the open issue list, close manually with
   `gh issue close <N> --reason completed --comment "Shipped in <MERGE_SHA>"`,
   and report the lost footer as a candidate toolkit issue.
2. **Default branch advanced.** Fetch from the remote whose URL is
   `<owner>/<repo>`, not from `origin`, which can be a fork or a local mirror
   and would then confirm the merge against the wrong repository:

   ```bash
   GH_REMOTE=$(git remote -v | awk -v r="<owner>/<repo>" '$2 ~ ("github\\.com[:/]" r "(\\.git)?$") {print $1; exit}')
   git fetch "$GH_REMOTE" && git log -1 "$GH_REMOTE/<default>" --format='%H %s'
   ```

   Verify the most recent commit is the merge.
3. **Local default branch synced.** If the user is on the default branch
   locally, `git pull --ff-only`. If they're on the now-deleted feature
   branch, `git switch <default> && git pull --ff-only && git branch -D <feature>`.

4. **Backlog state.** Run the hygiene check and the backlog-review report on
   the whole repo, and print both to the user:

   ```bash
   python3 "<skill-dir>/../backlog-review/issue_hygiene.py" --repo <owner/name>
   python3 "<skill-dir>/../backlog-review/backlog_review.py" report --repo <owner/name>
   ```

   Both only read. A non-zero exit from `issue_hygiene.py` means open issues
   lack contract fields; report them, it does not undo the ship.

## Close the milestone (unless `--no-close-milestone`)

```bash
gh api -X PATCH "repos/<owner>/<repo>/milestones/<milestone-number>" \
  -f state=closed
```

Where `<milestone-number>` comes from:

```bash
gh api "repos/<owner>/<repo>/milestones?state=open" \
  --jq '.[] | select(.title=="<title>") | .number'
```

GitHub does NOT auto-close milestones when all their issues close - the verb
has to do this explicitly.

## Dry-run

If `--dry-run` is passed, print this and stop:

```
ship - DRY RUN
  repo:           <owner>/<repo>
  milestone:      <title>           (<k> open issues, each in the closing references)
  PR:             #<N> "<title>"    (draft|ready)
  branch:         <head>            (will delete: yes|no)
  close milestone: yes|no

  Readiness:
    check_pr.py:             OK | REFUSE: <each missing item>
    mergeable:               <MERGEABLE | CONFLICTING | UNKNOWN>
    mergeStateStatus:        <CLEAN | DIRTY | BLOCKED | …>
    checks:                  <p passing, f failing, q pending>

Re-run without --dry-run to ship.
```

Do not run `gh pr ready`, `gh pr merge`, or close the milestone in dry-run.

## Idempotency

- Re-running after the PR is already merged → detect via `gh pr view <PR> --json state --jq .state == "MERGED"`,
  skip the merge step, run the post-merge verification + milestone close
  anyway. (Useful when the previous run merged but failed before closing the
  milestone.)
- Re-running with no open PR but the milestone still has open issues → suggest
  `/next-issue`.
- Re-running with everything already done (PR merged, milestone closed) → tell
  the user there is nothing to do; suggest the next milestone or
  `/plan-issues` for new work.

## Failure modes - fail loud

- `gh` not authenticated → print `gh auth login` hint, abort.
- No active milestone → tell user, abort.
- No open PR for the milestone → suggest `/next-issue`, abort.
- `check_pr.py` refuses -> list each missing section or unreferenced issue,
  suggest `/next-issue` to fill them, abort (not overridden by `--force`).
- PR has conflicts / failing checks → surface state, abort.
- `verification milestone-check` refuses → name each deferred item and its
  issue, merge nothing, abort (not overridden by `--force`).
- `gh pr merge` fails → surface stderr, abort. Do NOT retry destructively.
- Post-merge: issues still open → surface, close manually, report the missing
  footer as a candidate toolkit issue.

## Output to the user

After a non-dry-run ship, write a short record to a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md` (one file per
event, the convention the transition plugin and `/handoff` use). Create the
date directory first; it does not exist on the first write of a day:

```bash
mkdir -p ".workspace/transitions/$(date +%Y-%m-%d)"
```

```markdown
## HH:MM - ship - milestone <title> closed
- repo: <owner>/<repo>
- PR: #<N> squash-merged as <merge-sha7>
- issues closed: #<n1>, #<n2>, …
- milestone: closed
- branch: <name> deleted
```

Then tell the user: the merge SHA, the closed issues, and what's next
(`/plan-issues` for the next milestone, or `/align` for a new scope). If
anything fell out of spec (a missing footer caught at post-merge, a milestone
that had to be hand-closed), list it as a candidate issue for the toolkit at
https://github.com/stefan-jansen/coding-agent-toolkit/issues.
