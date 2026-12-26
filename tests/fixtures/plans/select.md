# Plan: sandbox probe for next-issue selection

Three issues: the third waits for the first, the second is free.

Due: 2027-03-31
Assignee: stefan-jansen
Project: Workflow sandbox

### Milestone: `sandbox - selection probe`

**Issue 1 - Selection probe one**

Key: select-one
Priority: p1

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
