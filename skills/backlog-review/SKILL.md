---
name: backlog-review
description: '"Review the backlog", "clean up the issues", "find duplicate or stale issues", or `/backlog-review`. Puts every open issue of a repo or GitHub Project in one class (complete, missing fields, stale, likely duplicate), lists overdue milestones, reports lifecycle states that contradict each other (merged PR with an open issue, quiet claim branch, closed parent with open sub-issues), and applies only the actions the user approves. plan-issues and ship run it report-only.'
user-invocable: true
---

# backlog-review - classify the open issues, then apply what the user approves

You are running the **BACKLOG-REVIEW** step of the workflow. It reads every
open issue in one repo or one GitHub Project, puts each in exactly one class,
proposes one action per flagged issue, and changes GitHub only for the actions
the user approves in this conversation.

This step is **host-neutral**: same contract on Claude and Codex. The work is
done by `backlog_review.py` beside this file (stdlib plus `gh`), which uses
`issue_hygiene.py` for the missing-field check and `reconcile.py` for the
reconciliation section.

## Arguments

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | one of the two | current repo via `gh repo view --json nameWithOwner` | Review a repo's open issues |
| `--project <owner/number>` | one of the two | - | Review the open issues on a GitHub Project |
| `--report-only` | no | false | Print and save the report, propose nothing, change nothing |

## Classes

Each open issue lands in the first class that applies:

| Class | Rule | Proposed action |
|---|---|---|
| likely-duplicate | its normalised title (lowercase words) has a Jaccard similarity of at least 0.6 with an older open issue's in the same repo; identical titles score 1 | close as duplicate of the older issue |
| stale | no activity by a person for 30 days, or open past its milestone's due day | close, or say why it stays open |
| missing-fields | `issue_hygiene.py` reports a missing assignee, priority, milestone, milestone due date, parent or `Acceptance criteria` | fill the named fields |
| complete | none of the above | none |

Activity is creation, a body edit, or a comment, label, assignment, milestone,
rename, reference or sub-issue change by a person. A bot's comment does not
count, so an issue kept "fresh" by a reminder bot still reads as stale. The
report also lists open milestones past their due day.

## Reconciliation

The report ends with a `reconciliation` section from `reconcile.py`: issues,
PRs, branches and milestones whose states contradict each other, one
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

These findings are report-only: `apply` has no action for them. Fix one by
hand once the user approves it (reopen or close the issue, push to or release
the claim, close the milestone). `reconcile.py` alone prints the same section
for a repo or a Project; it makes only GraphQL queries:

```bash
python3 "<skill-dir>/reconcile.py" --repo <owner/name>    # or --project <owner/number>; --json
```

## Report

```bash
python3 "<skill-dir>/backlog_review.py" report --repo <owner/name> \
  --out "<work-unit>/backlog-review-$(date +%Y-%m-%d).md"
```

`<work-unit>` is the active `.workspace/work/` unit; without one, write to
`.workspace/work/backlog-review/`. Use `--project <owner/number>` instead of
`--repo` for a Project. The report states its read time, has one section per
class (always all four, with counts), overdue milestones and the
reconciliation section, and gives each
flagged issue its proposal and, where the script can apply it, an `apply`
string. Show the report to the user.

In `--report-only` mode, which `plan-issues` and `ship` use, stop here.

## Approve and apply

Ask the user which proposals to apply. Apply only the ones they name in this
conversation; silence or "looks fine" approves nothing.

```bash
python3 "<skill-dir>/backlog_review.py" apply --repo <owner/name> duplicate:<N>:<M> close:<K>
```

- `duplicate:N:M` comments "Duplicate of #M" on #N and closes #N as a duplicate.
- `close:N` closes #N as not planned.

`apply` re-reads every named issue first and refuses the whole batch, changing
nothing, when any of them is no longer open. Re-run the report and ask again.

Filling a field is a direct `gh api` call, made only for approved fields:

```bash
gh api -X POST "repos/<owner>/<repo>/issues/<N>/assignees" -f "assignees[]=<login>"
gh api -X POST "repos/<owner>/<repo>/issues/<N>/labels" -f "labels[]=priority:p1"
gh api -X PATCH "repos/<owner>/<repo>/issues/<N>" -F milestone=<milestone-number>
```

A missing parent or `Acceptance criteria` section needs content from the user;
draft it, show it, and write it only once approved. After applying, re-run the
report and show the new class counts.

## Output to the user

The report path, the class counts, the overdue milestones, and each applied
action with its issue. Proposals the user did not approve are listed as left in
place.
