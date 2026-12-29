# Plan: one approval, then the workflow runs to a merged result

Decomposes `spec.md` (approved by Stefan 2026-12-05) into ten issues in
`stefan-jansen/coding-agent-toolkit`, plus two whose deliverable sits in `~/dotfiles`
(the watcher and the global rules). Gating order: the plan format (Issue 2) comes before
the scripts that read it (Issues 3, 4); claiming (Issue 5) needs the dependency links
(Issue 3); the chain (Issue 7) needs every step it chains; the watcher (Issue 8) needs
claiming; the trial run (Issue 10) needs everything.

## Conventions this plan introduces (defined by Issue 2)

- `Covers: <spec criterion numbers>` on its own line in an issue body names the spec
  acceptance criteria that issue's tests verify.
- `Blocked by: Issue <N>[, Issue <M>]` on its own line names plan issues that must
  land first.

## Where the work lands

Toolkit changes edit all three surfaces (canonical skill, Codex prompt, plugins mirror
via `scripts/sync-from-toolkit.sh`), per the toolkit's AGENTS.md. Issues 8 and 9 commit
to `~/dotfiles` (private) and are tracked here because they belong to this outcome.

Due: 2026-12-12
Assignee: stefan-jansen
Project: Agent toolkit

### Milestone: `workflow 1.9.0 - one approval, then the chain runs to a merged result`

**Issue 1 - align decides at intake; specs carry a verification plan**

Key: align-intake
Priority: p1
Covers: 1, 2
Premises: none - edits skill text and a template; computes over no data.

### What happens today

New work starts with the wrong scope.

### Why change it this way?

Choose the structure before decomposition.

### Deliverable

- `skills/align/SKILL.md` and `codex/prompts/align.md`: an intake section before
  exploration. The agent states in one line whether an interview is needed (only when a
  decision belonging to the user is open: what counts as done, a scope boundary, a
  tradeoff, or two readings that would produce different deliverables) and which
  structure applies (issue, milestone, Project; the spec's table). Without an open
  decision it drafts the spec with defaults and goes straight to the playback.
- `skills/align/spec-template.md`: a `Verification` section, one row per acceptance
  criterion: `| Criterion | Check | Evidence | Failure looks like |`.
- The playback (step 6) shows the verification table; approval covers it.

### Acceptance criteria

- The intake rules and the structure table appear in both the skill and the Codex prompt.
- `spec-template.md` has the Verification section; `check_plan.py --spec` (Issue 2)
  fails on a spec without it.
- The three example requests in the spec's criterion 1 are classified as stated there
  when run through the intake rules by hand (recorded in the PR).

### Tests

- `tests/test_prompt_consistency.py::test_align_intake_rules_in_both_surfaces`: fails if
  the skill and the Codex prompt disagree on the intake rules or the table.
- `uv run pytest -q` passes.

Closes: none

### Review

- Behaviour: align decides interview and structure at intake, and specs carry a verification plan
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 2 - check_plan validates Covers and Blocked by lines**

Key: plan-coverage
Priority: p1
Covers: 2
Premises: none - parses Markdown structure only.

### What happens today

An acceptance criterion can disappear.

### Why change it this way?

Require numbered coverage and valid dependencies.

### Deliverable

- `skills/decompose/check_plan.py`: parse `Covers:` and `Blocked by:` lines per issue
  into `parse()` output. `--spec <spec.md>`: number the spec's acceptance criteria and
  fail when one is covered by no issue, when a `Covers:` number does not exist, when a
  `Blocked by:` names a missing or later-numbered-than-self cycle, or when the spec lacks
  a Verification section.
- `skills/decompose/SKILL.md` and `codex/prompts/decompose.md`: document both lines and
  run `check_plan.py --strict --spec`.

### Acceptance criteria

- A plan that leaves one spec criterion uncovered fails with a message naming it.
- A `Blocked by:` cycle (1 blocks 2, 2 blocks 1) fails.
- Existing fixture plans without the new lines still pass without `--spec`.

### Tests

- `tests/test_check_plan.py::test_uncovered_criterion_fails` and
  `::test_blocked_by_cycle_fails`: fail on the current code, which ignores both lines.
- `tests/test_check_plan.py::test_plan_without_new_lines_still_passes`: guards existing
  plans.

Closes: none

### Review

- Behaviour: check_plan validates Covers and Blocked by lines and spec criterion coverage
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 3 - plan-issues links Blocked by with GitHub numbers**

Key: plan-numbers
Priority: p1
Covers: 3
Blocked by: Issue 2
Premises: none - maps plan numbers to issue numbers it created.

### What happens today

Local numbering differs from GitHub.

### Why change it this way?

Resolve dependencies after creating issues.

### Deliverable

`skills/plan-issues/materialize.py`: after every sub-issue exists, rewrite `Issue <N>`,
`Issues <N>-<M>` and `Issues <N> and <M>` in each sub-issue body to the GitHub numbers
(closes coding-agent-toolkit#18), leaving the `**Plan reference**` footer as plan
numbering; edit a body only when it changed. Create a GitHub "blocked by" dependency for
each `Blocked by:` line, skipping existing ones. Dry run prints the number map and the
rewrite and link counts.

### Acceptance criteria

- On the sandbox, a two-issue fixture plan whose second issue says "Needs Issue 1"
  and `Blocked by: Issue 1` ends with the second issue's body naming the first
  sub-issue's GitHub number, and a blocked-by link between them.
- A second `--apply` prints `found` for every body and link and makes no edit call.

### Tests

- `tests/test_materialize.py::test_cross_references_use_github_numbers` (`-m github`):
  fails on the current code, which leaves "Needs Issue 1".
- `tests/test_materialize.py::test_blocked_by_links_idempotent` (`-m github`): counts
  dependency links through the API after two runs.
- Unit test `tests/test_materialize.py::test_rewrite_refs` on the pure rewrite function,
  including the footer staying untouched.

Closes: none

### Review

- Behaviour: plan-issues rewrites plan numbers to GitHub numbers and links Blocked by
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 4 - a one-issue plan creates an issue only**

Key: one-issue-plan
Priority: p2
Covers: 6
Blocked by: Issue 2
Premises: none - branches on the issue count of a parsed plan.

### What happens today

Small changes create unnecessary project records.

### Why change it this way?

A standalone issue can represent a single change.

### Deliverable

- `check_plan.py`: a plan with exactly one issue may omit the milestone heading.
- `materialize.py`: such a plan creates the issue (labels, assignee, Project item) with
  no milestone and no parent.
- `skills/plan-issues/SKILL.md`, `codex/prompts/plan-issues.md`: document it.

### Acceptance criteria

- On the sandbox, a one-issue plan without a milestone heading creates one issue, no
  milestone and no parent; a re-run creates nothing.

### Tests

- `tests/test_check_plan.py::test_single_issue_plan_without_milestone_passes`: fails on
  the current code, which requires the milestone line.
- `tests/test_materialize.py::test_single_issue_plan_creates_issue_only` (`-m github`).

Closes: none

### Review

- Behaviour: a one-issue plan creates an issue only
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 5 - next-issue claims the first unblocked, unclaimed issue**

Key: claim
Priority: p1
Covers: 4
Blocked by: Issue 3
Premises: none - reads issue state from the GitHub API.

### What happens today

Two hosts can claim the same task.

### Why change it this way?

Reserve each branch atomically.

### Deliverable

- New `skills/next-issue/select_issue.py --repo R --milestone M [--claim --who TEXT]`:
  prints the first open sub-issue in plan order that has no open blocker and whose
  Project Status is not In progress; `--claim` sets Status to In progress and comments
  `claimed by <who>` (machine and session id).
- `skills/next-issue/SKILL.md`, `codex/prompts/next-issue.md`: use the script instead of
  "lowest-numbered open issue".

### Acceptance criteria

- With the first issue claimed, a second selection returns the second issue.
- An issue whose blocker is open is never selected.

### Tests

- `tests/test_select_issue.py::test_skips_claimed` and `::test_skips_blocked`
  (`-m github`, sandbox): fail on the current rule, which takes the lowest number.
- Unit tests on the pure ordering function with recorded API payloads.

Closes: none

### Review

- Behaviour: next-issue picks the first unblocked, unclaimed issue and claims it
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 6 - ship requires the evidence the closed issues name**

Key: ship-evidence
Priority: p1
Covers: 2
Premises: none - compares text of a PR body with text of issue bodies.

### What happens today

Incomplete tests can pass review.

### Why change it this way?

Check the requested evidence before merging.

### Deliverable

`skills/ship/check_pr.py`: each backticked test id or command in a closing issue's
`Tests` section must appear in the PR's `Tests` section; missing ones are listed as a
gate failure. `skills/ship/SKILL.md`, `codex/prompts/ship.md`, and the next-issue PR
template say so.

### Acceptance criteria

- A PR body that omits one test id named by a closing issue fails the gate, naming it.

### Tests

- `tests/test_ship_gate.py::test_missing_named_evidence_fails`: fails on the current
  gate, which checks only that the Tests section exists.

Closes: none

### Review

- Behaviour: ship requires the evidence the closed issues name
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 7 - after spec approval the chain runs without prompts**

Key: unattended-chain
Priority: p0
Covers: 3, 7
Blocked by: Issue 1, Issue 2, Issue 3, Issue 4, Issue 5, Issue 6
Premises: none - edits skill text.

### What happens today

The chain can pause after approval.

### Why change it this way?

State the same continuation rules in both hosts.

### Deliverable

- align ends by running decompose; decompose ends by running `plan-issues --apply`
  (after its dry run passes); plan-issues ends by running next-issue; next-issue repeats
  until no unclaimed open issue remains, then runs ship. Each skill's closing "tell the
  user the next step" becomes "run the next step", with the stop conditions from the
  spec (failing check after two fix attempts, a decision the spec does not settle, an
  action needing confirmation, a usage limit). Codex prompts: "read and follow
  `~/.codex/prompts/<next>.md`".
- Toolkit `AGENTS.md` step-chain section and README updated.

### Acceptance criteria

- No skill or prompt ends by asking the user to run the next step.
- The stop conditions are listed identically in all five skills.

### Tests

- `tests/test_prompt_consistency.py::test_chain_continues` fails on any skill or prompt
  whose closing section tells the user to run the next step; fails on the current text.
- The end-to-end check is Issue 10.

Closes: none

### Review

- Behaviour: after spec approval the chain runs without prompts
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 8 - watcher resumes stalled milestones on each machine**

Key: watcher
Priority: p1
Covers: 5
Blocked by: Issue 5
Premises: none - reads GitHub and local process state; no dataset.

### What happens today

Interrupted work can be forgotten.

### Why change it this way?

Detect stalled milestones on each machine.

### Deliverable

In `~/dotfiles`: `bin/agent-watch` (Python, stdlib plus `gh`), a systemd user timer on
the workstation and a launchd agent on the Mac, every 30 minutes. For each local git
checkout with a GitHub remote and an open milestone holding a `plan-issues` parent:
stalled = open sub-issues, no `hold` label, no commit on the milestone branch and no
issue or PR activity for 2 hours, and no claude or codex process with that checkout as
working directory. Action: resume the claiming session (`claude --resume <id>`) when its
transcript is on this machine, else start `claude "/next-issue"`, in a new tmux window,
at most 2 per machine; after 3 restarts without a new commit, add `hold` and comment why.
Log to `~/.local/state/agent-watch/log`.

### Acceptance criteria

- Spec criterion 5's checks pass on a fixture: one window for a stalled milestone, none
  on an immediate re-run, none with `hold`.

### Tests

- `tests/test_agent_watch.py` in dotfiles: stall classification on recorded payloads
  (fails if activity within 2 hours is ignored or `hold` is ignored); the launch step is
  tested with tmux replaced by a recorder that the test inspects.
- A live run on the workstation against the sandbox repo, logged in the PR.

Closes: none

### Review

- Behaviour: watcher resumes stalled milestones on each machine
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 9 - Global rules describe intake and the unattended chain**

Key: global-rules
Priority: p1
Covers: 1, 3
Blocked by: Issue 7
Premises: none - documentation of rules.

### What happens today

Sessions use inconsistent intake rules.

### Why change it this way?

Publish the same entry conditions.

### Deliverable

`~/dotfiles` AGENTS.md (served as `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`):
"Planned work" and "GitHub work" state the intake decision, the structure table, the
single approval and the stop conditions, replacing "every issue has a milestone" and
"more than one file or commit starts with /align".

### Acceptance criteria

- The sections name the same rules as the align skill, with no contradiction (checked
  by reading both side by side in the PR).

### Tests

- `claude -p` probe on both machines quoting the new rule back (sentinel method from
  memory `reference_system_prompt_probe`), output recorded in the commit.

Closes: none

### Review

- Behaviour: global rules describe intake, structure and the unattended chain
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

**Issue 10 - Trial run: approved spec to merged PR without a prompt**

Key: trial-run
Priority: p0
Covers: 3, 4, 7
Blocked by: Issue 7, Issue 8
Premises: none - an end-to-end run on a sandbox repo.

### What happens today

Individual checks can miss a broken handoff.

### Why change it this way?

Exercise the complete flow in a sandbox.

### Deliverable

On `stefan-jansen/workflow-sandbox`, an approved three-issue spec runs through decompose,
plan-issues, three next-issue passes and ship in one Claude session, then once more with
Codex. Transcript excerpts and the merged PR go in the milestone PR.

### Acceptance criteria

- The Claude transcript holds no user message between the approval and the merge.
- The sandbox milestone is closed and its PR merged.

### Tests

- A script `tests/e2e/count_prompts.py <transcript>` that counts user messages after
  the approval marker; it must report 0. Shown to report 1 on a transcript of the
  current workflow (which stops after align).

Closes: none

### Review

- Behaviour: trial run: approved spec to merged PR with no prompt in between
- Files: those the Deliverable names
- Risk: a regression in the behaviour the Tests cover
- Size: 200

## Plan review

By `gpt-6.3-astra` on 2026-12-29, full text in `review.md`.

1. The last issue names no command that fails without it: changed. It names one now.
2. An option that no request needs: not changed. The user asked for it on 2026-12-28.
