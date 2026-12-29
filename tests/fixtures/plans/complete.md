# Plan: issue contract, PR evidence and backlog review (workflow skills)

Decomposes the workflow-skill half of `spec.md`: spec acceptance criteria 8-11.
The workflow skills' canonical source is `stefan-jansen/coding-agent-toolkit`
(`skills/<step>/SKILL.md`, with Codex prompts in `codex/prompts/`).
`coding-agent-plugins` holds a byte-identical copy, which `plan-3-plugins.md`
syncs. Both repos are public, so issue bodies name no client project.

Gating:
- **Before issue 1:** toolkit PR #7 (workflow 1.6.3) is merged, because every issue edits the skills it changes.
- **Issue 1** (hygiene check) is the measuring instrument for issues 3-5.
- **Issue 2** (plan format) comes before issue 3 (plan-issues).
- **Issue 6** (Codex prompts and README) comes last.

All GitHub-facing tests run against a private sandbox repo,
`stefan-jansen/workflow-sandbox`, and a sandbox Project. Issue 1 creates both
if they are absent, and the other issues reuse them.

The milestone version is 1.8.0 because the decision-board plan already holds
1.7.0. If that milestone has not shipped when this one does, `/ship` takes the
next free version.

Due: 2026-11-28
Assignee: stefan-jansen
Project: Agent toolkit

### Milestone: `workflow 1.8.0 - issue contract, PR evidence, backlog review`

**Issue 1 - Issue hygiene check**

Key: hygiene-check
Priority: p1

### Purpose

Incomplete issues hide missing decisions.

### Deliverable

`skills/backlog-review/issue_hygiene.py` (stdlib plus `gh`):
`issue_hygiene.py --repo <owner/name> | --project <owner/number> [--json]`.

It reports each open issue missing a required field:
- an assignee;
- exactly one `priority:p0`-`p2` label;
- a milestone, and a due date on that milestone;
- a parent issue, required when the body carries the `<!-- plan-issues -->` marker;
- a non-empty `Acceptance criteria` section.

It exits 1 when any violation exists. `plan-issues`, `ship` and `backlog-review`
call it by relative path, as `plan-issues` already calls
`../decompose/check_plan.py`.

### Context

Report missing fields before work starts.

### Scope

- May change: the files the Deliverable names
- Leave alone: plans and issues that exist

### Acceptance criteria and tests

- The check fails on an issue that lacks each required field in turn and passes on a complete issue (spec criterion 9).
- `--json` output lists one object per violation with the issue number, the field and the repo.
- `tests/test_issue_hygiene.py`: the regressions described here.

`tests/test_issue_hygiene.py`, with an integration test marked `github`, runs against the sandbox repo:
- one issue is created with `gh issue create` for each missing field, the way a hand-filed issue arises, and the check reports exactly that field;
- a complete issue reports nothing.

Unit tests replay API responses recorded from those sandbox issues. Each check
is shown to matter by removing it: its test then fails.

### Decisions requiring approval

None.

### Premises

Input: issue records

The GitHub REST and GraphQL issue objects for one repo or Project.

| Question | Answer | Kind |
|---|---|---|
| record | one open issue with its labels, assignees, milestone, parent and body | definitional |
| absent-record | a closed or transferred issue; it is out of scope for the check | definitional |
| ordering-spacing | not-applicable: issues are checked independently | |
| entity-identity | (repo, issue number); a Project item maps to it through its content | definitional |
| known-at | the API state at the time of the call; the report states that time | definitional |
| institution | GitHub's API decides field semantics, for example that `due_on` lives on the milestone | empirical |

### Claims

| Id | Claim | How it could be false |
|---|---|---|
| T1 | the check reports every missing required field and nothing on a complete issue | the sub-issue API omits the parent for issues in another repo; GraphQL pagination drops issues past 100 |

Closes: T1, issue-records.record, issue-records.absent-record, issue-records.entity-identity, issue-records.known-at, issue-records.institution

### Review evidence

- Inspect: the run of the named tests, failing before the change and passing after
- Risk: a regression in the behaviour the tests cover
- Size: 200

**Issue 2 - Plan format carries due date, assignee and contract**

Key: plan-contract
Priority: p1

### Purpose

A plan loses metadata when converted to issues.

### Deliverable

**`check_plan.py`:**
- reads plan-level `Due:`, `Assignee:` and `Project:` lines before the milestone heading;
- reads, per issue, a `Priority: p0|p1|p2` line and `Deliverable`, `Acceptance criteria` and `Tests` sections;
- prints a warning and exits 0 when any are missing;
- with `--strict`, exits 1 when any are missing.

`decompose/SKILL.md` adds them to the required shape. A plan written before this
change still passes without `--strict`, which keeps the existing pipeline
working (spec, Existing surface).

### Context

Structured fields preserve the same contract.

### Scope

- May change: the files the Deliverable names
- Leave alone: plans and issues that exist

### Acceptance criteria and tests

- `check_plan.py` on a plan without the new fields exits 0 and prints one warning per missing field.
- `check_plan.py --strict` exits 0 on a complete plan and exits 1 on the same plan with one `Priority:` line removed.
- `tests/test_check_plan.py`: the regressions described here.

`tests/test_check_plan.py` covers three plans written by `decompose`: one in the old shape, one complete, and the complete one with a single field removed. Removing the new field checks makes the `--strict` test fail.

### Decisions requiring approval

None.

Premises: none - parses a markdown file; it computes over no data.

### Claims

| Id | Claim | How it could be false |
|---|---|---|
| T2 | old plans still pass and new plans are checked for every new field | a field regex matches the same word inside an issue body's prose |

Closes: T2

### Review evidence

- Inspect: the run of the named tests, failing before the change and passing after
- Risk: a regression in the behaviour the tests cover
- Size: 200

**Issue 3 - plan-issues creates parent, sub-issues and Project items**

Key: materialize
Priority: p1

Gated on issues 1 and 2.

### Purpose

Tasks lose their ordering on GitHub.

### Deliverable

With `--apply`, `plan-issues`:
- creates or reuses the milestone with its due date;
- creates one parent issue holding the spec's objective and a link to the spec;
- creates one sub-issue per plan issue, with the assignee, the `priority:` label (created in the repo if absent) and the `<!-- plan-issues -->` marker;
- links each sub-issue through the sub-issues API;
- adds every issue to the named Project, creating the Project if absent, with Status and Target date fields.

The dry run prints all of these. Each step matches existing objects by title or
marker before creating anything. After `--apply`, it runs `issue_hygiene.py` on
the milestone and prints the result.

### Context

A shared milestone and dependencies preserve it.

### Scope

- May change: the files the Deliverable names
- Leave alone: plans and issues that exist

### Acceptance criteria and tests

- Spec criterion 8 holds on the sandbox repo: milestone with a due date, one parent, one sub-issue per plan issue with assignee, priority and contract body, all on the Project.
- `issue_hygiene.py` reports 0 violations on the result.
- A second `--apply` creates no issue, sub-issue link, label, Project or Project item. Counts are compared before and after.
- An old-shape plan materialises, and its missing fields appear in the hygiene report without stopping the run.
- `uv run pytest -m github`: the regressions described here.

An integration test marked `github` runs `plan-issues` on a fixture plan against
the sandbox. It asserts the counts after each of two `--apply` runs and the
hygiene result. Breaking the title match, so that a second run duplicates an
issue, makes the test fail.

### Decisions requiring approval

None.

Premises: none - writes issues from a plan file; the issue records it reads back are covered by issue 1's premises.

### Claims

| Id | Claim | How it could be false |
|---|---|---|
| T3 | a re-run creates nothing | Project item lookup misses items added through another repo; a label is created with different case |

Closes: T3

### Review evidence

- Inspect: the run of the named tests, failing before the change and passing after
- Risk: a regression in the behaviour the tests cover
- Size: 200

**Issue 4 - PR evidence sections in next-issue and merge checks in ship**

Key: pr-evidence
Priority: p1

Gated on issue 1.

### Purpose

Merges can omit proof of reproduction.

### Deliverable

**`next-issue`:** the draft PR body carries Reuse, Performance and Tests sections, filled from the work done:
- **Reuse:** what was searched, what was reused, and why anything new duplicates nothing;
- **Performance:** input size and measured runtime for code over data, otherwise "not data-bound";
- **Tests:** the defect each test catches and the run in which it failed on that defect.

**`ship`** refuses to merge, naming the missing item, when the PR body lacks any of
the three sections or when an open issue in the milestone is not in the PR's
closing references. After a merge it runs `issue_hygiene.py` and the
backlog-review report on the repo and prints both.

### Context

Check the tests against the original issue.

### Scope

- May change: the files the Deliverable names
- Leave alone: plans and issues that exist

### Acceptance criteria and tests

Spec criterion 10:
- On the sandbox, `ship` refuses a PR missing each section in turn, and refuses a PR that leaves a milestone issue unreferenced.
- On a complete PR it merges, closes the milestone, and every PR-closed issue shows the merge commit as its closer.
- `uv run pytest -m github`: the regressions described here.

An integration test marked `github` opens four sandbox PRs through `next-issue`:
one with each section deleted from the body, and one complete. It also opens a
fifth whose milestone holds an extra issue. It asserts which ones `ship` refuses
and the merged state of the complete one. Removing the section check makes the
test fail.

### Decisions requiring approval

None.

Premises: none - reads PR bodies and closing references for presence; it computes over no data.

### Claims

| Id | Claim | How it could be false |
|---|---|---|
| T4 | ship never merges a PR without the three sections or with an unreferenced milestone issue | a section heading at a different level, or in a collapsed details block, is not recognised |

Closes: T4

### Review evidence

- Inspect: the run of the named tests, failing before the change and passing after
- Risk: a regression in the behaviour the tests cover
- Size: 200

**Issue 5 - backlog-review skill**

Key: backlog-review
Priority: p1

Gated on issue 1.

### Purpose

Stale claims can make the backlog misleading.

### Deliverable

`skills/backlog-review/SKILL.md` puts every open issue in a repo or Project into one class:
- **complete;**
- **missing fields:** from `issue_hygiene.py`;
- **stale:** no update in 30 days, or open past its milestone due date (spec Terms);
- **likely duplicate:** same normalised title, or a title token Jaccard similarity of at least 0.6 with another open issue.

It also lists overdue milestones and writes the report to the work unit. It
proposes one action per flagged issue (close, merge into #N, fill field X), and
applies only the actions the user approves in chat. `plan-issues` and `ship` run
it in report-only mode.

### Context

Reconcile issue state against branches and pull requests.

### Scope

- May change: the files the Deliverable names
- Leave alone: plans and issues that exist

### Acceptance criteria and tests

- On sandbox issues seeded with one issue per class, the report puts each in its seeded class.
- After approving only "close #N as duplicate of #M", applying it closes exactly #N, with a comment linking #M.
- `uv run pytest -m github`: the regressions described here.

An integration test marked `github` covers the seeded classification and the
apply step. Staleness is seeded through a milestone whose due date has passed,
since the API cannot backdate an issue. Raising the Jaccard threshold to 1.0
makes the duplicate case fail.

### Decisions requiring approval

None.

### Premises

Input: backlog

The open issues of one repo or Project, with their timelines.

| Question | Answer | Kind |
|---|---|---|
| record | one open issue with title, body, `updated_at`, milestone and its due date | definitional |
| absent-record | no `updated_at` change means no activity; a label change counts as activity | empirical |
| ordering-spacing | not-applicable: classification is per issue and per pair | |
| entity-identity | (repo, issue number) | definitional |
| known-at | API state at report time; the report states that time, and apply re-reads every issue before acting | definitional |
| institution | not-applicable: the classes are defined in the spec's Terms | |

### Claims

| Id | Claim | How it could be false |
|---|---|---|
| T5 | each seeded issue lands in its seeded class and apply changes only approved issues | a bot comment refreshes `updated_at`, so a stale issue reads as active |

Closes: T5, backlog.record, backlog.absent-record, backlog.entity-identity, backlog.known-at

### Review evidence

- Inspect: the run of the named tests, failing before the change and passing after
- Risk: a regression in the behaviour the tests cover
- Size: 200

**Issue 6 - Codex prompts and README for the new contract**

Key: codex-prompts
Priority: p2

Gated on issues 2-5.

### Purpose

The two hosts can give different instructions.

### Deliverable

- `codex/prompts/backlog-review.md`.
- Updated `decompose`, `plan-issues`, `next-issue` and `ship` prompts carrying the same contract.
- The README pipeline section names `backlog-review` and the issue contract.
- `install.sh` links the new prompt.

### Context

Keep one contract across the prompts.

### Scope

- May change: the files the Deliverable names
- Leave alone: plans and issues that exist

### Acceptance criteria and tests

- The project's canonical-vs-prompt consistency check passes.
- `codex exec` running the backlog-review prompt on the sandbox writes a report containing all four classes.
- `uv run pytest -m github`: the regressions described here.

The consistency check is shown failing when a prompt omits a section the canonical skill states, and passing on the committed state.

### Decisions requiring approval

None.

Premises: none - instruction text; it computes over no data.

### Claims

| Id | Claim | How it could be false |
|---|---|---|
| T6 | Codex runs the same steps with the same contract | a Codex prompt paraphrases a check and drops one of the required fields |

Closes: T6

### Review evidence

- Inspect: the run of the named tests, failing before the change and passing after
- Risk: a regression in the behaviour the tests cover
- Size: 200

## Plan review

By `gpt-6.3-astra` on 2026-12-29, full text in `review.md`.

1. The last issue names no command that fails without it: changed. It names one now.
2. An option that no request needs: not changed. The user asked for it on 2026-12-28.
