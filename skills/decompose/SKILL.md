---
name: decompose
description: 'After `/align` wrote spec.md: "plan this", "decompose the spec", "break this into issues", or `/decompose`. Produces the plan.md that `/plan-issues` parses. Claude Code''s built-in `/plan` prefix does NOT reach this step.'
user-invocable: true
---

# decompose - turn the spec into issues

You are running the **PLAN** step of the workflow. Input is a `spec.md` written
by `align`. Output is `plan.md` in the same work unit, in the shape defined
below, which `plan-issues` parses to create a GitHub milestone and one issue per
planned issue.

**This step must not ask the user anything.** The spec is the contract; if it is
too incomplete to decompose, say so and send the user back to `/align` rather
than interrogating them here. That rule is what makes this step runnable
headlessly on either host.

## Arguments

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `<path>` | no | active work unit's `spec.md` | The spec to decompose |

If no path is given, locate the active work unit: walk up from the working
directory to a `.workspace/work/` (or `work/`) directory, then take the most
recently modified subdirectory containing a `spec.md`. If that is ambiguous,
name the candidates and pick the newest rather than asking.

## Mechanism

Explore read-only, decompose, and write `plan.md`, on both hosts. On Claude Code
do not enter plan mode: leaving it asks the user to approve the plan, and the
spec's approval is the only one this chain takes. A plan that stays in the
transcript has not run this step.

This step is named `decompose`, not `plan`, because `/plan` is Claude Code's
built-in prefix for entering plan mode and cannot be claimed by a skill or a
command. Typing `/plan` gets you plan mode and the model's own default
planning, which is the behaviour this step exists to replace.

Both hosts produce the same file. Nothing downstream reads anything else, so no
JSON schema and no structured-output mode is involved.

## Required shape of plan.md

`plan-issues` parses this file. Any deviation makes the next step abort.

```markdown
# Plan: <work unit name>

<one or two paragraphs: what this decomposes, and the gating order>

## <optional free-form sections: context, findings, architecture, verification>

Due: <YYYY-MM-DD>
Project: <GitHub Project title>    (only when the product has one)

### Milestone: `<version> - <title>`

**Issue 1 - <issue title>**

Key: <slug>
Priority: p1
Covers: <spec criterion numbers>
Blocked by: Issue <N>    (only when gated)

### What happens today

<Describe what a user encounters, the evidence and the consequence.>

### Why change it this way?

<Explain why the proposed approach addresses the problem and its main tradeoff.>

### Deliverable

<files touched and the change>

### Acceptance criteria

<what "done" means, each item checkable>

### Tests

<the tests, the command that runs them, and the defect each one catches>

### Review

- Behaviour: <the one behaviour change the reviewer checks>
- Files: <the files the diff touches>
- Risk: <what breaks, and where, if the change is wrong>
- Size: <estimated added lines of production code>

**Issue 2 - <issue title>**

<same shape>
```

Hard rules:

- Exactly one `### Milestone:` line, with the title inside backticks.
  A plan with exactly one issue (align's intake chose "one issue") omits it;
  plan-issues then creates the issue alone, with no milestone.
- A plan targets one repository, because a GitHub milestone belongs to one.
  Work across repositories is one plan per repository, each with the same
  milestone title, `Due:` and `Project:` lines.
- Every issue heading matches `**Issue <N> - <title>**` on a line of its own,
  numbered from 1 with no gaps. The separator is a plain dash; `--` and an em
  dash also parse, but write a plain dash.
- An issue's body is everything up to the next `**Issue N`, the next `## `
  heading, or end of file. Every issue needs a body; an empty one is a defect.
- Free-form sections are fine and encouraged, but they must sit **before** the
  milestone heading or under a later `## ` heading, never between two issues.

Issue contract (`plan-issues` turns these into GitHub fields):

- Put `Due:` before the milestone heading. Add `Project:` for the product's existing
  Project. Omit `Assignee:` by default. Include it only for an explicitly named
  person responsible for every issue. Record the delivery role separately in the body.
- Each issue must stand alone. Explain the current behavior, who it affects and
  why the change helps before giving implementation instructions.
- Every issue carries a `Priority: p0`, `p1` or `p2` line (p0 blocks other work,
  p1 belongs in this milestone, p2 can slip) and six `###` sections:
  `What happens today`, `Why change it this way?`, `Deliverable`, `Acceptance criteria`, `Tests` and `Review`. A section holding
  nothing but blanks, comments or a placeholder line (`TODO`, `TBD`, `-`, `n/a`,
  `...`) counts as missing; `Closes:` and other field lines inside it are not its
  content. `Review` holds a `Behaviour:`, a `Files:` and a `Risk:` line, what the
  reviewer of the issue's PR must check, and a `Size:` line: the estimated added
  lines of production code, without tests, documents and generated files (`0` when
  there are none), as `250` or `200-400`. Above 600 the line also says `one issue because <reason>`.
- An issue title has at most 60 characters and names the thing changed and what is true
  of it afterwards ("A closed borrow window stops new orders"), without the reason or the
  file names; those go in the body. `--strict` refuses a longer one.
- Every issue carries a `Key: <slug>` line (lowercase letters, digits, single dashes),
  unique in the plan. `/plan-issues` finds the issue on GitHub by it, so the title may
  change later and the key may not: never edit or reuse the key of an issue that exists.
- Every issue carries a `Covers: <n>, <m>` line naming the spec's acceptance
  criteria its tests verify, and copies those criteria's Verification rows (check,
  evidence, failure) into its `Tests` section. Every spec criterion is covered by
  at least one issue.
- Each bullet of an issue's `Tests` section starts with the test id or command
  in backticks (`` - `test_gate.py::test_refuses_x`: fails when ... ``). `ship` refuses
  a PR whose own `Tests` section does not name each one.
- An issue that cannot start until others land carries `Blocked by: Issue <N>`
  (comma-separated for several). `plan-issues` turns it into GitHub "blocked by"
  links and `next-issue` never picks a blocked issue. No cycles.

## Content rules

- **Draw each issue's boundary where its result can be verified.** An issue is one
  behaviour change, mergeable on its own without breaking anything, that a command
  shows: the command fails before the work and passes after it. Use your judgement
  on every boundary, and test it with two questions: which command shows that this
  issue alone is done, and can a reviewer judge its diff without an issue that is
  still open? Split an issue whose parts have separate checks, that mixes a refactor
  with a behaviour change, touches two unrelated subsystems, or asks the reviewer to
  judge more than one design decision. Join two that only one command can check
  together. In research, the method and the run that uses it are two issues: the
  method is reviewed before the run spends time on it.
- **Estimate the size and split above 600 lines** of added production code, unless one
  command proves the whole change; then write `one issue because <reason>` on the
  `Size:` line. Estimates tend to be too low, so count the files the change touches
  first. Aim below 300 lines where a wrong result would go unnoticed or reach a live
  system. Elsewhere do not cut further for size alone: every issue has its own cost
  for setup, tests and review. The number of issues follows from these rules; a plan
  of 25 is as good as one of 10. For example:
  - A mechanical rename across 2,000 lines is one issue, because the unchanged test
    suite proves it; a 150-line change to how a trading system routes orders may need
    an issue to itself.
  - Regenerating a client library from an updated API schema is one issue
    however long its diff; changing which requests the server rejects is another.
  - In a data pipeline, moving files to a new directory layout is one issue;
    changing how missing values are filled is another, even at ten lines.
- **Name the cases, and not only the goal.** Reviews find most serious defects in a case
  the issue never mentioned. For each behaviour go through: missing, empty and
  duplicate input; the value at a boundary; a repeated or interrupted run; a step that
  fails halfway; two runs at once. State what must happen in each case that can occur,
  and give it a bullet in `Tests`.
- **State verification per issue**, in a form that can fail. "Add tests" is not
  verification; the command to run and the expected result is.
- **Order by gating.** If issue B cannot start until issue A lands, write
  `Blocked by: Issue A` in B's body. Do not rely on issue numbers to imply it.
- **Do not design what the spec left open.** An open question in the spec stays
  an open question; name it in the plan and say who decides.
- **State premises where the code relies on them.** Every issue whose code
  computes over data carries a `### Premises` section: one `Input: <name>` per
  input, then a table `| Question | Answer | Kind |` answering each question in
  the set (`verification premises check` prints any it is missing): what a record
  means, what an absent record means, ordering and spacing, entity identity, when
  each value was known and actionable, and which institution's rules decide
  these. An issue that simulates trading writes `Simulates trading: yes` and also
  answers when information arrives, when an order can be placed and what price
  was achievable. Kind is `definitional` (settled by the spec's term table) or
  `empirical` (to be tested); `not-applicable: <reason>` needs no kind. An issue
  computing over no data writes `Premises: none - <reason>`.
- **List claims.** A number, comparison or property the issue's output asserts to
  a reader goes in a `### Claims` table `| Id | Claim | How it could be false |`.
  A claim whose value is a measured number (a time, throughput, speedup or memory
  figure) adds a fourth column, `Kind`, set to `measured`, and the issue carries a
  `### Measured: <id>` section answering the checklist that
  `verification claims template` prints: what bounds the number, what else it
  could be measuring, whether the work ran inside the timed region, whether both
  sides ran configured alike, and the arithmetic limit it must respect.
- **Declare closure.** Each issue ends with `Closes: <items>` (or `Closes: none`)
  and, if it only advances some, `Advances: <items>`. A premise item is
  `<input-slug>.<question>`; a claim item is its Id. Every item is closed by
  exactly one issue: the earliest one where its test can run.

## Before you finish

Validate the file. The check is deterministic and lives beside this skill:

```bash
python3 "<skill-dir>/check_plan.py" --strict --spec <work-unit>/spec.md <work-unit>/plan.md
verification premises check <work-unit>/plan.md
verification claims list <work-unit>/plan.md
verification closure check <work-unit>/plan.md
```

The three `verification` checks need the `verification` plugin; if it is not
installed, say so in the report rather than skipping silently.

It exits non-zero and names the offending line on a shape violation, and with
`--strict` also on each missing issue-contract field. With `--spec` it also fails when a spec
criterion has no Verification row or no covering issue. Without `--strict` those
print as warnings only, so a plan written before the contract still passes;
a plan this step writes must pass `--strict`. Fix the file and re-run until it
passes. Do not hand off a plan that fails it, because
`plan-issues` will abort on the same content and the failure will surface later
with less context.

## Output to the user

Report: the plan path, the milestone title, the issue count, and that
`check_plan.py` passed.

## Continue

Once `check_plan.py` passes, run plan-issues: invoke the `plan-issues` skill. Run its
dry run first, then `--apply` when the dry run reports no problem.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.
