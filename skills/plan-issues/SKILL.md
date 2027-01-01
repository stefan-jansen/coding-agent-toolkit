---
name: plan-issues
description: 'After a plan.md exists: "create the issues", "open the GitHub issues from the plan", "materialize issues", or `/plan-issues`. Creates the milestone with its due date and the spec''s objective, one issue per plan entry with assignee and priority, the blocked-by links, and the Project items. Dry-run unless --apply.'
user-invocable: true
---

# plan-issues - project the plan onto GitHub

You are running the **PLAN-ISSUES** step of the workflow. Your job is to turn
the durable `plan.md` (produced by the headless `decompose` step) into the issue
contract on GitHub, so that each later `/next-issue` run traces 1:1 to a closed
issue:

- a **milestone** with the plan's due date, whose description holds the spec's
  objective, reasons, numbered acceptance criteria, exclusions and the paths of the spec and
  the plan, so that `Covers: 1, 3` in an issue can be read on GitHub;
- one **issue** per planned issue, in the milestone, with any explicit assignee,
  its `priority:` label and the `<!-- plan-issues -->` marker;
- a GitHub "blocked by" link for each `Blocked by:` line, which sets the order;
- every issue on the plan's **GitHub Project**, with Status and Target date set.

No parent issue: the milestone shows progress and holds the objective, and the
Project shows status. A milestone belongs to one repository, so one outcome
across repositories is one plan per repository, each with the same milestone
title, `Due:` and `Project:`; each run adds its issues to the one Project.

**Permissions.** The `gh` token needs write access to the repository (issues,
labels, milestones) and, for a plan with a `Project:` line, the `project` scope.
`materialize.py` checks the `project` scope before it writes anything.

This step is **host-neutral**: same contract on Claude and Codex. The work is
done by `materialize.py` beside this file (stdlib plus `gh`); you run it and
report.

Omit `Assignee:` unless a specific human has taken responsibility for all issues.
Keep the purpose of each issue before its deliverable.

## Arguments

Parse these from the user's invocation (any order):

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `--repo <owner/name>` | yes | - | Target GitHub repo |
| `--plan <path>` | no | active work unit's `plan.md` | Plan file to parse |
| `--spec <path>` | no | `spec.md` beside the plan | Source of the objective in the milestone description |
| `--milestone <title>` | no | the milestone heading in `plan.md` | Override the milestone title |
| `--apply` | no | false (dry-run) | Actually create. Without it, only print what would happen |
| `--branch <name>` | no | none | If set, ensure the branch exists locally. Optional. |

If `--plan` is omitted, locate the active work unit:
1. Look at the user's current working directory and walk up to a `.workspace/work/` dir.
2. Inside it, the active unit is the most recently modified subdirectory that contains a `plan.md`.
3. If ambiguous, **ask** the user which work unit, and offer the candidates.

If `--repo` is omitted, **stop and ask**. Never guess the repo.

## What the plan looks like

The `decompose` step produces this shape and validates it with
`../decompose/check_plan.py --strict`:

```
Due: 2026-12-15
Project: <GitHub Project title>

### Milestone: `<version> - <title>`

**Issue 1 - <issue title>**

Key: <slug>
Priority: p1

### Purpose
### Deliverable
### Context
### Scope
### Acceptance criteria and tests
### Decisions requiring approval
### Review evidence

**Issue 2 - <issue title>**
...
```

Parsing rules (shared with `check_plan.py`, which `materialize.py` imports):

- The **milestone** is the `### Milestone: \`X - Y\`` line; the backticked string is its title.
- `Due:`, `Assignee:` and `Project:` are whole lines before the milestone heading.
- An **issue heading** matches `^\*\*Issue\s+(\d+)\s+(?:-|--|—)\s+(.+?)\*\*\s*$`.
- An issue's **body** runs to the next issue heading, the next `## ` heading, or EOF.
- `Priority: p0|p1|p2` is a whole line in the body.
- `Key: <slug>` is a whole line in the body (lowercase letters, digits, single dashes).
  A key that is no slug, or that two issues share, fails the shape check.

A plan written before the issue contract lacks these fields. It still
materialises: the missing fields print as warnings and show up in the hygiene
report at the end, and the run does not stop.

Before anything else, run the shape check and the verification checks, and
abort on any failure: an issue body is created only from a plan whose every
premise is answered, every claim says how it could be false, and every item is
closed by exactly one issue. The bodies carry `### Premises`, `### Claims`,
`Closes:` and `Advances:` verbatim.

```bash
python3 "<skill-dir>/../decompose/check_plan.py" <plan-path>
verification premises check <plan-path> && verification claims list <plan-path> \
  && verification closure check <plan-path>
```

## Dry-run (default)

```bash
python3 "<skill-dir>/materialize.py" --repo <owner/name> --plan <plan-path>
```

It prints the milestone and due date, assignee, Project, each issue with its
label and body length, the blocked-by links, the count of
plan references it will rewrite, plus one warning per missing contract field.
It does not call `gh`. Show the output and stop.

## --apply

```bash
gh auth status --hostname github.com >/dev/null 2>&1 \
  || { echo "gh not authenticated for github.com - run \`gh auth login\` first" >&2; exit 1; }
python3 "<skill-dir>/materialize.py" --repo <owner/name> --plan <plan-path> --apply
```

In order, each step matching existing objects before creating anything:

1. `priority:p0`-`p2` labels, matched case-insensitively, created if absent.
2. The milestone, matched by title, created with the due date and a description
   (the spec's objective, the spec and plan paths); an existing one without a
   due date or a description gets it, one with a different date is left alone
   and named.
3. One issue per plan issue, with its key as a marker line
   (`<!-- plan-issues:key=<slug> -->`) and a **Plan reference** footer naming the
   plan and its issue number. An existing issue of the milestone (open or closed) is
   matched by that marker, and gets the plan's title when the two differ. An issue
   without a marker is matched by exact title and given the marker, once. A plan
   entry without a `Key:` is matched by title.
4. Plan references in issue bodies (`Issue 2`, `Issues 2-4`, `Issues 2 and
   3`, any case) rewritten to the GitHub numbers, printed as a number map. The
   **Plan reference** footer, code spans and quoted text keep plan numbering; a
   body is edited only when the rewrite changes it.
5. A GitHub "blocked by" link for each `Blocked by: Issue <N>` line, unless
   present. `next-issue` never picks an issue with an open blocker.
6. The Project, matched by title among the repo owner's Projects, created and
   linked to the repo if absent, with a `Target date` field; each issue added
   as an item unless present, with Target date = the due date and Status = Todo.

A milestone an earlier version of this step created has a parent issue
(`<!-- plan-issues:parent -->`). A re-run leaves it as it is and never takes it
for a plan issue; `ship` closes it with the milestone.

**One-issue plan.** A plan with exactly one issue and no `### Milestone:` heading
(align's intake chose "one issue") becomes one issue with any explicit assignee,
priority label and Project item, marked `<!-- plan-issues:single -->`, matched among
the repo's one-issue plans by key as in step 3. No milestone.

A plan without a `Project:` line skips step 6 and says so. The script ends with
the `../backlog-review/issue_hygiene.py` report for the milestone; on a plan in
the new shape it reads `0 violations`. Show it, then the backlog-review report
for the whole repo, report-only; its last section lists contradictory
lifecycle states (R2-R11):

```bash
python3 "<skill-dir>/../backlog-review/backlog_review.py" report --repo <owner/name>
```

**Codex hosts: use shell `gh` only, never the GitHub MCP connector.** When the
`plugins."github@openai-curated"` connector is enabled, Codex prefers
`codex_apps/github.create_issue` over shell `gh`. That tool is gated by
per-tool `approval_mode`, which headless `codex exec` cannot satisfy: the call
comes back as *"user cancelled MCP tool call"* and nothing is created.
`materialize.py` shells `gh`, so run it rather than re-implementing its steps
with connector tools.

### Optional branch wiring

If `--branch <name>` was given:

```bash
git rev-parse --verify "<name>" >/dev/null 2>&1 || git switch -c "<name>" >/dev/null
```

Do NOT push the branch; that is `/next-issue`'s job.

## Idempotency

Re-running `--apply` on the same plan and repo creates no issue,
blocked-by link, label, Project or Project item and edits no title or body; every line of its output reads `found`. That
makes it safe to re-run after a partial failure: a `gh` error stops the run,
names the failing call, and the next run picks up where it stopped.

## Failure modes - fail loud

- `plan.md` not found: print the search path, ask the user to pass `--plan`.
- `check_plan.py` shape failure: `materialize.py` refuses and names the line.
- A key match is ambiguous: two GitHub issues carry the same key, an issue with the
  plan entry's title carries a key the plan does not have (the plan's key was
  changed), or a one-issue plan's key belongs to another plan file's issue. The run
  stops before it writes any issue and names the issue numbers.
- The plan has a `Project:` line and the `gh` token lacks the `project` scope:
  `materialize.py` stops before step 1, creates nothing, and prints the fix,
  `gh auth refresh -h github.com -s project`, which the user runs (it opens a
  browser). A token that reports no scopes (fine-grained, GitHub App) is not checked.
- The milestone exists and is closed: abort; reopening or renaming is the user's call.
- Any other `gh` error: the run stops and prints it. Re-run after fixing.

## When the plan changes

A plan is approved before the work has shown what is true. After each merged issue, compare its
result with the open issues: does one rest on an assumption that proved wrong, is one no longer
needed, is one missing? When something changes:

1. Record it at the end of `plan.md`, under `## Changes`, and keep the evidence in the issue's
   folder of the work unit:
   `- YYYY-MM-DD: <what was learned>. Evidence: <file, PR or number>. Changed: <keys of the issues>. Approved by: <the user, or within the approved plan>.`
2. **Ask the user only when the objective, a criterion, the scope or the cost changes.** The cost
   changes when the open work grows by more than half or a paid run is added. Ask once, with the
   evidence and your recommendation, and change `spec.md` along with the plan. Every other change
   is yours to make: reword, split, join, reorder, add or drop issues.
3. Edit the issues in `plan.md`. Never change or reuse the key of an issue that exists; a new one
   gets a new key. The numbers give the order of the work. Run `check_plan.py --strict --spec`,
   with every plan of that spec; an older plan, or one the user took without a review, fails on
   the review alone.
4. Run `update_issues.py`, read the changes it shows, then run it with `--apply`:

   ```bash
   python3 "<skill-dir>/update_issues.py" --repo <owner/name> --plan <plan-path> [--apply]
   ```

   It creates the new issues, updates text, title, priority and links of the open ones and the
   milestone, and closes as not planned those that left the plan and that an entry under
   `## Changes` names by key. It writes nothing while a person has edited a text that the plan
   changed too, or an agent works on an issue that would change. Read what the person wrote and
   carry it into the plan where it belongs; then `--overwrite <N>` takes the plan's text and
   `--keep <N>` leaves the issue. A line `Waits for: <what>` stays as it is on GitHub.
   Tell the agent that holds a claimed issue before you change it.

One session changes the plan: the one that runs the milestone. A session for one issue changes
only its own issue, when it splits it, and reports what concerns others in its record.

## Output to the user

At the end, write a short record to a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md` (one file per
event, the convention the transition plugin and `/handoff` use). Create the
date directory first; it does not exist on the first write of a day:

```bash
mkdir -p ".workspace/transitions/$(date +%Y-%m-%d)"
```

```markdown
## HH:MM - plan-issues materialized
- repo: <owner>/<repo>
- milestone: <title> (#<n>), due <date>
- issues: #<a>, #<b>, ...
- project: <title> or none
- hygiene: <k> violations
- branch: <name or none>
```

Then report: issues are open, the milestone and Project are wired, and the
hygiene result. If frictions surfaced
(parse ambiguity, naming clash, anything hand-massaged), list them as candidate
issues for the toolkit at https://github.com/stefan-jansen/coding-agent-toolkit/issues.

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

After `--apply`, a supervisor follows "A supervisor starts workers". Any other session goes on:

After `--apply`, run next-issue on the milestone just created: invoke the `next-issue` skill
with `--milestone '<title>'` (a one-issue plan: `--issue <N>`), since another
milestone may be open. A dry run the user asked for on its own ends with its report; in the chain, decompose runs the dry
run and then `--apply`.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.
