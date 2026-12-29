# Plan: sandbox probe for plan-issues

Materialises two issues in the sandbox repo, so the integration test can count
what plan-issues creates on a first and a second run.

## Plan review

By `gpt-6.3-astra` on 2026-12-29, full text in `review.md`.

1. The last issue names no command that fails without it: changed. It names one now.
2. An option that no request needs: not changed. The user asked for it on 2026-12-28.

Due: 2027-03-31
Assignee: stefan-jansen
Project: Workflow sandbox

### Milestone: `sandbox - plan-issues probe`

**Issue 1 - Probe issue one**

Key: probe-one
Priority: p1

### What happens today

An approved plan can remain local.

### Why change it this way?

A real issue makes the task visible.

### Deliverable

`probe-one.txt` in the repo root.

### Acceptance criteria

- `probe-one.txt` exists.

### Tests

`test -f probe-one.txt` fails while the file is missing.

### Review

- Behaviour: probe issue one
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 2 - Probe issue two**

Gated on issue 1: needs Issue 1's file, quoted as "Issue 1" and `Issue 1` here.

Key: probe-two
Priority: p2
Blocked by: Issue 1

### What happens today

A second run can duplicate the first issue.

### Why change it this way?

Stable keys identify existing records.

### Deliverable

`probe-two.txt` in the repo root.

### Acceptance criteria

- `probe-two.txt` exists.

### Tests

`test -f probe-two.txt` fails while the file is missing.

### Review

- Behaviour: probe issue two
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200
