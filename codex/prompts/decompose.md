# /decompose (Codex prompt)

Install to `~/.codex/prompts/decompose.md` so it's invocable as `/decompose` in
Codex. This is the Codex binding of the DECOMPOSE step - same contract as the
Claude `decompose` skill (`skills/decompose/SKILL.md`); both produce the same
`plan.md`. The step is not called `plan` because on Claude Code `/plan` is the
built-in plan-mode prefix; the name is kept identical on both hosts.

---

Run the DECOMPOSE step. Input is the `spec.md` written by `/align`; output is
`plan.md` in the same work unit, in the shape `/plan-issues` parses.

**Do not ask the user anything.** The spec is the contract. If it is too
incomplete to decompose, say which section is missing and send the user back to
`/align`. Explore read-only as much as you need, then write the file.

If no spec path was given, take the most recently modified work unit under
`.workspace/work/` (or `work/`) that contains a `spec.md`.

## Required shape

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

- Exactly one `### Milestone:` line, title in backticks.
  A plan with exactly one issue (align's intake chose "one issue") omits it;
  plan-issues then creates the issue alone, with no milestone.
- A plan targets one repository, because a GitHub milestone belongs to one.
  Work across repositories is one plan per repository, each with the same
  milestone title, `Due:` and `Project:` lines.
- `**Issue <N> - <title>**` on its own line, numbered from 1, no gaps, plain dash.
- An issue's body runs to the next `**Issue N`, the next `## ` heading, or EOF.
  Every issue needs a body, and no `## ` section may sit between two issues.
- Free-form sections go before the milestone heading or after all the issues.

Issue contract (`/plan-issues` turns these into GitHub fields):

- Put `Due:` before the milestone heading. Add `Project:` for the product's existing
  Project. Omit `Assignee:` by default. Include it only for an explicitly named
  person responsible for every issue. Record the delivery role separately in the body.
- Each issue must stand alone. Explain the current behavior, who it affects and
  why the change helps before giving implementation instructions.
- Every issue has a `Priority: p0`, `p1` or `p2` line (p0 blocks other work, p1
  belongs in this milestone, p2 can slip) and six `###` sections:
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

- Draw each issue's boundary where its result can be verified. An issue is one
  behaviour change, mergeable on its own without breaking anything, that a command
  shows: the command fails before the work and passes after it. Use your judgement
  on every boundary, and test it with two questions: which command shows that this
  issue alone is done, and can a reviewer judge its diff without an issue that is
  still open? Split an issue whose parts have separate checks, that mixes a refactor
  with a behaviour change, touches two unrelated subsystems, or asks the reviewer to
  judge more than one design decision. Join two that only one command can check
  together. In research, the method and the run that uses it are two issues: the
  method is reviewed before the run spends time on it.
- Estimate the size and split above 600 lines of added production code, unless one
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
- Name the cases, and not only the goal. Reviews find most serious defects in a case
  the issue never mentioned. For each behaviour go through: missing, empty and
  duplicate input; the value at a boundary; a repeated or interrupted run; a step that
  fails halfway; two runs at once. State what must happen in each case that can occur,
  and give it a bullet in `Tests`.
- State verification per issue as a command and an expected result.
- Write `Blocked by: Issue <N>` when an issue is gated on another; numbering does
  not imply it.
- Do not decide what the spec left open. Name the open question and its owner.

## Before you finish

```bash
python3 "<toolkit>/skills/decompose/check_plan.py" --strict --spec <work-unit>/spec.md <work-unit>/plan.md
```

It exits non-zero and names the offending line, and with `--strict` each
missing issue-contract field; with `--spec`, each spec criterion without a
Verification row or a covering issue. Do not hand off a plan that
fails it; `/plan-issues` aborts on the same content.

Report the plan path, milestone title, issue count, and that the check passed.

## Continue

Once `check_plan.py` passes, run plan-issues: read and follow `~/.codex/prompts/plan-issues.md`. Run its
dry run first, then `--apply` when the dry run reports no problem.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.
