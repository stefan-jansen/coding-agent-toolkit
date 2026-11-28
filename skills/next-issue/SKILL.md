---
name: next-issue
description: 'After `/plan-issues`: "implement the next issue", "pick up the next ticket", "do the next one", or `/next-issue`. Implements the lowest-numbered open issue in the active milestone and commits with a closing footer.'
user-invocable: true
---

# next-issue - implement the next open issue in the milestone

You are running the **NEXT-ISSUE** step of the workflow. Your job is to
take ONE open GitHub issue (the next in line for the active milestone) and ship
the implementation as commits on a feature branch, so that the PR for the
milestone moves forward by exactly one issue.

This step is **host-neutral**: same contract on Claude and Codex. The verbs are
`gh`, `git`, and whatever the project's test runner is (`uv run pytest`, `npm
test`, etc.).

## Arguments

Parse these from the user's invocation (any order):

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | no | current repo via `gh repo view --json nameWithOwner` | Target GitHub repo |
| `--milestone <title>` | no | the most recently active milestone with open issues | Restrict picking to this milestone |
| `--issue <N>` | no | lowest-numbered open issue in milestone | Explicitly target one |
| `--branch <name>` | no | reuse current branch if it matches the milestone's PR; otherwise `feat/<milestone-slug>` | Feature branch name |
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
   `/plan-issues` or a new milestone.

## What "next issue" means

Lowest-numbered open issue in the chosen milestone that the milestone branch
has not already shipped, skipping the parent issue (body contains
`<!-- plan-issues:parent -->`), which closes with the PR:

```bash
gh issue list --repo <owner>/<repo> --milestone "<title>" --state open \
  --json number,title,body,labels --jq 'sort_by(.number)'
```

An issue stays open until the milestone's PR merges (see the `Closes #N` caveat
below), so after the first `next-issue` run the lowest open issue may already be
committed on the branch. Once the branch is resolved (see "Branch resolution"),
skip every candidate whose closing footer is in the branch's commits:

```bash
git log --format=%B "<default>..<branch>" | grep -qE '^Closes #<N>\.?$'   # match: already shipped
```

If every open issue is already on the branch, say so and point at `/ship`.

If `--issue <N>` is passed, fetch that specific one and verify it is still open
and in the chosen milestone. If not, abort with the reason. If it is already
shipped on the branch, say so and ask before implementing it again.

## GitHub remote

Do not assume `origin` is the GitHub repository. It can be a fork, with the
target repository under `upstream`, or a local mirror with GitHub under another
name. Resolve the remote whose URL is `<owner>/<repo>` once, and name it in
every fetch and push below:

```bash
GH_REMOTE=$(git remote -v | awk -v r="<owner>/<repo>" '$2 ~ ("github\\.com[:/]" r "(\\.git)?$") {print $1; exit}')
[ -n "$GH_REMOTE" ] || { echo "no remote points at github.com/<owner>/<repo>" >&2; exit 1; }
```

## Branch resolution (idempotent)

The convention is **one PR per milestone**, with one commit per issue.
So the branch is the same across all `next-issue` runs within a milestone.

1. Look for an existing open PR whose head matches the milestone slug - e.g.
   `dogfood/dividend-modeling`. Search:
   `gh pr list --repo <owner>/<repo> --state open --json number,headRefName,milestone --jq '.[] | select(.milestone.title == "<title>")'`
2. If found and the local branch matches, **stay on it**. If found and the
   local branch differs, `git fetch "$GH_REMOTE" <head>` then `git switch <head>`.
3. If no PR yet, derive the branch name:
   - If the user passed `--branch`, use it.
   - Else `feat/<milestone-slug>` where the slug is the milestone title
     lowercased, non-alphanumerics replaced with `-`, collapsed runs of `-`,
     trimmed.
   - Create the branch if missing: `git switch -c <branch>` from the default
     branch.

Never commit to the default branch (`main` / `master`). If you can't resolve a
feature branch, abort.

## Implementation contract

You are the agent - the implementation is **what you do, not what the skill
tells you**. The skill's job is to set the boundaries.

1. **Read the issue body** for the contract: files to touch, tests to add,
   acceptance criteria, error semantics. Also read any `plan.md` /
   `spec.md` it references via the "Plan reference" footer.
2. **Honor fail-loud-means-fail-atomic.** If your implementation has an error
   path that raises, no prior step in the same logical operation should be
   half-applied. Prefer a validation pre-pass before any state mutation.
   (This rule emerged from the 2026-06-15 host-swap probe.)
3. **Run tests before committing.** Use the project's test runner. If the
   suite has a fast subset, run that during iteration and the full suite
   once before commit. If anything fails, fix or abort - never commit red.
4. **Pass the issue gate before the closing commit.** When the issue's section
   in the plan has a `Closes:` line, the plan uses the verification regime, and
   the items it closes must be covered before the commit that closes the issue.
   With the suite green, and before `git commit`, run:

   ```bash
   verification coverage <plan-path> --issue <M>
   ```

   `<M>` is the plan's issue number from the "Plan reference" footer ("Issue M
   in milestone ..."), not the GitHub number. A non-zero exit is a refusal, and
   a refusal changes nothing: no closing commit, no push of one, no PR checkbox
   ticked, no issue or milestone closed, nothing published, no student-facing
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
5. **One issue = one commit.** Squash any incremental commits into a single
   commit before push, with the message format below.

## Commit message format

```
<type>(<scope>): <imperative summary>

<one or two paragraphs explaining the change and why it's shaped this way>

Closes #<N>.
```

`<type>` follows conventional commits (`feat`, `fix`, `docs`, `refactor`,
`test`, `chore`). `<scope>` is the area, lowercased.

**Important caveat about `Closes #N`**: GitHub only fires keyword closing when
the commit lands on the **default branch**. On a feature branch with an open
PR, the issue stays open until the PR merges (then all `Closes #N` footers in
the squashed/merged commits fire at once). This is the convention -
the closing footer is the trace, not the trigger. Do NOT manually close the
issue with `gh issue close` - that breaks the merge-time trace.

## Push + PR

```bash
git push -u "$GH_REMOTE" <branch>   # first push
git push                            # subsequent pushes (PR auto-updates)
```

If no PR exists yet for this branch, open one as **draft** targeting the
default branch:

```bash
gh pr create --draft \
  --title "<milestone title>" \
  --milestone "<milestone title>" \
  --body "<body listing all milestone issues as a checklist>"
```

PR body template. The three evidence sections are what `/ship` checks before it
merges (`../ship/check_pr.py`); fill them from the work done, and extend them
on every later run:

```markdown
Milestone: `<title>`

- [<x or space>] #<n1> <issue 1 title>
- [<x or space>] #<n2> <issue 2 title>

Closes #<parent>

Each box is ticked when its commit lands on this branch; the `Closes #N`
footers fire when this PR merges to <default branch>.

## Reuse

<what was searched (paths, packages), what was reused, and why anything new duplicates nothing>

## Performance

<input size and measured runtime for code over data; otherwise "not data-bound">

## Tests

<for each test: the defect it catches, and the run in which it failed on that defect>
```

`#<parent>` is the milestone's parent issue, the one whose body carries
`<!-- plan-issues:parent -->`. It has no commit of its own, so this line is its
closing reference; drop it when the milestone has no parent. List only the
sub-issues in the checklist.

If a PR exists, **update its body**: tick the box for the just-implemented
issue (replace `- [ ] #<N>` with `- [x] #<N>`), add this issue's entries to
Reuse, Performance and Tests, and write it back via the REST API:

```bash
gh api -X PATCH "/repos/<owner>/<repo>/pulls/<num>" -f body="$NEW_BODY"
```

Do **not** use `gh pr edit --body[-file]` for this step. On repos with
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
  picking:     #<N> <title>
  branch:      <name>            (exists / will create)
  PR:          #<n> (draft) | will create

  Body of issue (truncated to 30 lines):
  ...

Re-run without --dry-run to implement.
```

Do not run tests or touch files in dry-run.

## Idempotency

- Re-running with the same issue still open → re-implement (the user
  presumably wants to). If you suspect they meant "next *next*", ask.
- Re-running after a commit landed (issue still open because PR not merged) →
  detect that the most recent commit on the branch has the closing footer
  for the chosen issue and ask whether to skip to the next-next issue or
  amend.

## Failure modes - fail loud

- `gh` not authenticated → print `gh auth login` hint, abort.
- No active milestone → suggest `/plan-issues`, abort.
- All issues in milestone closed → tell user, suggest `/ship`.
- Test suite fails after implementation → leave the working tree untouched,
  do not commit, surface the failing output to the user.
- Branch is on default branch and you would have to commit there → abort.
- Issue gate refuses (`verification coverage` exits non-zero) → no closing
  commit, no checkbox, nothing closed or published; name each uncovered item.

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
- branch: <name>
- PR: #<n> (draft)
- tests: <count> passed
```

Then tell the user: which issue shipped, what's next (the next open issue, or
`/ship` if the milestone is empty), and any frictions in the step itself,
listed as candidate issues for the toolkit at
https://github.com/stefan-jansen/coding-agent-toolkit/issues.
