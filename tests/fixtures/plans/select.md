# Plan: sandbox probe for next-issue selection

Three issues: the third waits for the first, the second is free.

Due: 2027-03-31
Assignee: stefan-jansen
Project: Workflow sandbox

### Milestone: `sandbox - selection probe`

**Issue 1 - Selection probe one**

Key: select-one
Priority: p1

### What happens today

Two sessions can pick the same task.

### Why change it this way?

One branch identifies a unique claim.

### Deliverable

`select-one.txt`.

### Acceptance criteria

- `select-one.txt` exists.

### Tests

`test -f select-one.txt`.

### Review

- Behaviour: selection probe one
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 2 - Selection probe two**

Key: select-two
Priority: p1

### What happens today

A dependent task could start too early.

### Why change it this way?

Check open blockers before selecting work.

### Deliverable

`select-two.txt`.

### Acceptance criteria

- `select-two.txt` exists.

### Tests

`test -f select-two.txt`.

### Review

- Behaviour: selection probe two
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 3 - Selection probe three**

Key: select-three
Priority: p1
Blocked by: Issue 1

### What happens today

The first task may already be taken.

### Why change it this way?

Allow another independent task to proceed.

### Deliverable

`select-three.txt`, built from `select-one.txt`.

### Acceptance criteria

- `select-three.txt` exists.

### Tests

`test -f select-three.txt`.

### Review

- Behaviour: selection probe three
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

## Plan review

By `gpt-6.3-astra` on 2026-12-29, full text in `review.md`.

1. The last issue names no command that fails without it: changed. It names one now.
2. An option that no request needs: not changed. The user asked for it on 2026-12-28.
