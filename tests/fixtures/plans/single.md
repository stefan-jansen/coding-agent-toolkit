# Plan: sandbox probe for a one-issue plan

One deliverable in one PR, so the plan has no milestone heading and
plan-issues creates the issue alone.

Due: 2027-03-31
Assignee: stefan-jansen
Project: Workflow sandbox

**Issue 1 - Single probe issue**

Key: probe-single
Priority: p2

### What happens today

A single task creates an unnecessary milestone.

### Why change it this way?

One issue can track the entire change.

### Deliverable

`probe-single.txt` in the repo root.

### Acceptance criteria

- `probe-single.txt` exists.

### Tests

`test -f probe-single.txt` fails while the file is missing.

### Review

- Behaviour: single probe issue
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

## Plan review

By `gpt-6.3-astra` on 2026-12-29, full text in `review.md`.

1. The last issue names no command that fails without it: changed. It names one now.
2. An option that no request needs: not changed. The user asked for it on 2026-12-28.
