# /backlog-review (Codex prompt)

Install to `~/.codex/prompts/backlog-review.md` so it's invocable as
`/backlog-review` in Codex. This is the Codex binding of the BACKLOG-REVIEW
step - same contract as the Claude `backlog-review` skill
(`skills/backlog-review/SKILL.md`); both run `backlog_review.py`.

---

Run the BACKLOG-REVIEW step. Read every open issue in one repo or GitHub
Project, put each in exactly one class, list overdue milestones, propose one
action per flagged issue, and change GitHub only for actions the user approves
in this conversation.

## Arguments

- `--repo <owner/name>` - defaults to `gh repo view --json nameWithOwner --jq .nameWithOwner`.
- `--project <owner/number>` - review a GitHub Project's open issues instead.
- `--report-only` - write and print the report; propose and change nothing.

## Classes

First match wins:

| Class | Rule | Proposed action |
|---|---|---|
| likely-duplicate | normalised title (lowercase words) with a Jaccard similarity of at least 0.6 to an older open issue's in the same repo; identical titles score 1 | close as duplicate of the older issue |
| stale | no activity by a person for 30 days, or open past its milestone's due day | close, or say why it stays open |
| missing-fields | `issue_hygiene.py` reports a missing assignee, priority, milestone, milestone due date, parent or `Acceptance criteria` | fill the named fields |
| complete | none of the above | none |

Activity is creation, a body edit, or a comment, label, assignment, milestone,
rename, reference or sub-issue change by a person; a bot's comment does not
count.

## Reconciliation

The report ends with a `reconciliation` section from `reconcile.py`, one
subsection per invariant, each instance with its R-number:

| R-number | Reported when |
|---|---|
| R2 | branch `issue-<N>` has an open draft PR and its head commit's committer date is more than 24 hours old |
| R3 | a merged PR closes an issue that is open |
| R4 | an issue closed as completed is closed by no merged PR |
| R5 | a closed parent issue has an open sub-issue |
| R6 | an open milestone is past its due day with open issues, or has every issue closed |
| R9 | two or more open PRs close the same issue |
| R11 | branch `issue-<N>` exists and issue N is closed |

"Closes" is GitHub's closing reference: a closing keyword in a PR aimed at the
default branch, or a manual link. A Project covers the repos its items live in,
each read whole.

Report-only: `apply` has no action for these; fix one by hand once the user
approves it. Alone, for a repo or a Project (GraphQL queries only):

```bash
python3 <toolkit>/skills/backlog-review/reconcile.py --repo <owner/name>    # or --project <owner/number>; --json
```

## Report

```bash
python3 <toolkit>/skills/backlog-review/backlog_review.py report --repo <owner/name> \
  --out "<work-unit>/backlog-review-$(date +%Y-%m-%d).md"
```

`<work-unit>` is the active `.workspace/work/` unit, else
`.workspace/work/backlog-review/`. Use `--project <owner/number>` for a
Project. The report states its read time and always has all four class
sections with counts, plus overdue milestones and the reconciliation section. Show it. With `--report-only`,
stop here.

## Approve and apply

**Use shell `gh` only, never the GitHub MCP connector.** Ask which proposals
to apply; apply only the ones the user names. Silence approves nothing.

```bash
python3 <toolkit>/skills/backlog-review/backlog_review.py apply --repo <owner/name> duplicate:<N>:<M> close:<K>
```

- `duplicate:N:M` comments "Duplicate of #M" on #N and closes #N as a duplicate.
- `close:N` closes #N as not planned.

`apply` re-reads every named issue and refuses the whole batch, changing
nothing, when one is no longer open. Fill approved fields with `gh api`:

```bash
gh api -X POST "repos/<owner>/<repo>/issues/<N>/assignees" -f "assignees[]=<login>"
gh api -X POST "repos/<owner>/<repo>/issues/<N>/labels" -f "labels[]=priority:p1"
gh api -X PATCH "repos/<owner>/<repo>/issues/<N>" -F milestone=<milestone-number>
```

A missing parent or `Acceptance criteria` needs the user's content: draft it,
show it, write it only once approved. Re-run the report afterwards.

## Output

The report path, class counts, overdue milestones, each applied action, and the
proposals left in place.
