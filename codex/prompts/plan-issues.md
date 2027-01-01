# /plan-issues (Codex prompt)

Install to `~/.codex/prompts/plan-issues.md` so it's invocable as `/plan-issues`
in Codex. This is the Codex binding of the PLAN-ISSUES step - same contract as
the Claude `plan-issues` skill (`skills/plan-issues/SKILL.md`); both run
`materialize.py` and converge on the same GitHub objects.

---

Run the PLAN-ISSUES step. Turn a `plan.md` written by `/decompose` into the
issue contract on GitHub:

- a milestone with the plan's due date, whose description holds the spec's
  objective, reasons, numbered acceptance criteria, exclusions and the paths of the spec and
  the plan, so that `Covers: 1, 3` in an issue can be read on GitHub;
- one issue per plan issue, in the milestone, marked `<!-- plan-issues -->`,
  with any explicit assignee, its `priority:` label and its `Key:` as a marker line
  (`<!-- plan-issues:key=<slug> -->`);
- plan references in issue bodies (`Issue 2`, `Issues 2-4`, `Issues 2 and
  3`) rewritten to GitHub numbers, the **Plan reference** footer, code spans and
  quoted text left as written;
- a GitHub "blocked by" link for each `Blocked by: Issue <N>` line;
- every issue on the plan's GitHub Project, with Status Todo and `Target date`
  set to the due date.

No parent issue: the milestone shows progress and holds the objective, and the
Project shows status. A milestone belongs to one repository, so one outcome
across repositories is one plan per repository, each with the same milestone
title, `Due:` and `Project:`; each run adds its issues to the one Project.

Permissions: the `gh` token needs write access to the repository (issues,
labels, milestones) and, for a plan with a `Project:` line, the `project` scope.
`materialize.py` checks the `project` scope before it writes anything.

Omit `Assignee:` unless a specific human has taken responsibility for all issues.
Keep the purpose of each issue before its deliverable.

## Arguments

- `--repo <owner/name>` - REQUIRED. If missing, stop and ask. Never guess.
- `--plan <path>` - defaults to the most recently modified subdirectory of
  `.workspace/work/` containing a `plan.md`. If ambiguous, ask.
- `--spec <path>` - defaults to `spec.md` beside the plan.
- `--milestone <title>` - defaults to the plan's milestone heading.
- `--apply` - without it, dry-run.
- `--branch <name>` - optional; create the branch locally, do not push.

## Check the plan

```bash
python3 <toolkit>/skills/decompose/check_plan.py <plan-path>
```

A shape failure aborts with the line; a key that is no slug or that two issues
share is one. A missing `Due:`, `Key:`, `Priority:` or section
(`Purpose`, `Deliverable`, `Context`, `Scope`, `Acceptance criteria and tests`,
`Decisions requiring approval`, `Review evidence`) prints as a warning;
an old plan still materialises and the gaps show in the hygiene report.

## Dry-run (default)

```bash
python3 <toolkit>/skills/plan-issues/materialize.py --repo <owner/name> --plan <plan-path>
```

Prints the milestone, due date, assignee, Project and the issues with labels.
Calls no `gh`. Show it and stop.

## --apply

**Use shell `gh` only, never the GitHub MCP connector.** The
`codex_apps/github.*` tools are gated by per-tool `approval_mode`, which
headless `codex exec` cannot satisfy: the call comes back as "user cancelled
MCP tool call" and nothing is created. `materialize.py` shells `gh`; run it
rather than re-creating its steps with connector tools.

```bash
gh auth status --hostname github.com
python3 <toolkit>/skills/plan-issues/materialize.py --repo <owner/name> --plan <plan-path> --apply
```

**One-issue plan.** A plan with exactly one issue and no `### Milestone:` heading
(align's intake chose "one issue") becomes one issue with any explicit assignee,
priority label and Project item, marked `<!-- plan-issues:single -->`, matched among
the repo's one-issue plans by key. No milestone.

Each object is matched before it is created: labels case-insensitively, the
milestone by title, issues by key in the milestone, blocked-by links and Project
items by presence, the Project by title. An issue whose title differs from the
plan's is retitled. One without a key marker is matched by exact title and given
the marker, once; a plan entry without a `Key:` is matched by title. Other than
that, a body is edited only when the reference rewrite changes it. An ambiguous
key match stops the run before it writes any issue and names the issue numbers. A milestone an earlier version created keeps
its parent issue (`<!-- plan-issues:parent -->`): a re-run leaves it and never
takes it for a plan issue, and `/ship` closes it with the milestone. A
re-run creates nothing and every output line reads `found`. A closed milestone
aborts the run. The script ends with the
`<toolkit>/skills/backlog-review/issue_hygiene.py` report for the
milestone (`0 violations` on a complete plan). Then print the repo's backlog
report, report-only; its last section lists contradictory lifecycle states
(R2-R11):

```bash
python3 <toolkit>/skills/backlog-review/backlog_review.py report --repo <owner/name>
```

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
   python3 <toolkit>/skills/plan-issues/update_issues.py --repo <owner/name> --plan <plan-path> [--apply]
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

## Output

Write a new transition file at
`.workspace/transitions/$(date +%Y-%m-%d)/$(date +%H%M%S).md`, creating the date
directory first (`mkdir -p ".workspace/transitions/$(date +%Y-%m-%d)"`):

```markdown
## HH:MM - plan-issues materialized
- repo: <owner>/<repo>
- milestone: <title> (#<n>), due <date>
- issues: #<a>, #<b>, ...
- project: <title> or none
- hygiene: <k> violations
- branch: <name or none>
```

Report the hygiene result.

## Failure modes

Fail loud. A `gh` error stops the run and names the call; re-running picks up
where it stopped. Never invent content.

A plan with a `Project:` line needs the `project` scope on the `gh` token;
without it `materialize.py` creates nothing and prints
`gh auth refresh -h github.com -s project` for the user to run.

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

After `--apply`, run next-issue on the milestone just created: read and follow `~/.codex/prompts/next-issue.md`
with `--milestone '<title>'` (a one-issue plan: `--issue <N>`), since another
milestone may be open. A dry run the user asked for on its own ends with its report; in the chain, decompose runs the dry
run and then `--apply`.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.
