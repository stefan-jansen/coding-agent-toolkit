# Plan: sandbox probe for next-issue selection

Three issues: the third waits for the first, the second is free.

Due: 2027-03-31
Assignee: stefan-jansen
Project: Workflow sandbox

### Milestone: `sandbox - selection probe`

**Issue 1 - Selection probe one**

Priority: p1

### Deliverable

`select-one.txt`.

### Acceptance criteria

- `select-one.txt` exists.

### Tests

`test -f select-one.txt`.

**Issue 2 - Selection probe two**

Priority: p1

### Deliverable

`select-two.txt`.

### Acceptance criteria

- `select-two.txt` exists.

### Tests

`test -f select-two.txt`.

**Issue 3 - Selection probe three**

Priority: p1
Blocked by: Issue 1

### Deliverable

`select-three.txt`, built from `select-one.txt`.

### Acceptance criteria

- `select-three.txt` exists.

### Tests

`test -f select-three.txt`.
