# Spec: one approval, then the workflow runs to a merged result

Status: approved by Stefan 2026-12-05 ("go"), defaults as listed under Open questions.

## Objective

After Stefan approves a spec and its verification plan, the agent decomposes, opens the
issues, implements every issue in order, verifies each against the agreed checks and
ships the milestone without another prompt from him. Work that stops before the
milestone ships is noticed and resumed by a watcher. Small, clear requests skip the
interview and the milestone entirely.

## Why

- Today every step ends by telling Stefan to run the next one: `align` -> `/decompose`
  (align `SKILL.md` line 207), `decompose` -> `/plan-issues` (line 166), `plan-issues`
  is a dry run until `--apply`, and `next-issue` implements one issue and reports
  (line 310). A five-issue milestone takes nine prompts after the spec is approved.
- Work that stops mid-milestone (session ends, compaction, usage limit, the agent
  reports and waits) stays stopped until Stefan notices. The November evaluation
  (`2026-12-01-agent-workflow-evaluation`) counts "unfinished commitments" as a failure
  class.
- The spec's Acceptance section names checks, but Stefan never sees a verification plan
  as such: which test or command proves each criterion, what evidence it leaves, and
  where. He accepts defaults he cannot fully think through at spec time; the
  verification plan is what lets him check the result instead.
- Every change touching more than one file goes through the interview, and every issue
  needs a milestone and a Project, even a single PR-sized change.

## Acceptance criteria

1. **Intake decides two things and says them in one line.** Before any work the agent
   states (a) whether an interview is needed and (b) the structure: issue, milestone
   or Project. For example: "Clear enough to plan; one milestone; Agent toolkit
   Project." Stefan can overrule it.
   - Interview only when a decision that belongs to Stefan is open: what counts as
     done, a scope boundary, a tradeoff (cost, risk, audience), or two readings that
     would produce different deliverables. Otherwise the agent writes the acceptance
     criteria and verification plan itself and shows them for approval, with no
     questions.
   - Structure:

     | Work | GitHub objects |
     |---|---|
     | One deliverable, one PR, no ordering | One issue (acceptance criteria, verification, assignee, priority). No milestone of its own. On the product's Project if one exists. |
     | Several issues toward one outcome in one repo, a required order, or a date for the whole | Milestone with due date, parent issue, sub-issues; order as GitHub "blocked by" links. |
     | Work across repos or several milestones, or more than one agent or machine at once | One long-lived Project per product (like "Agent toolkit"); never one per milestone. Fields: Status, Priority, Target date. |

   Check: the align skill states both rules; on three recorded requests (a one-line bug
   fix, the music playlist brief, this spec) the intake line classifies them as issue
   without interview, milestone with interview, milestone with interview.

2. **The spec carries a verification plan, approved with it.** A `Verification` section
   lists, for each acceptance criterion: the check (test, command, or inspection), the
   evidence it leaves (test name and run, file, PR section, screenshot), and what
   failure looks like. The approval playback shows it. `decompose` copies each issue's
   checks into that issue's `Tests` / `Verification` section; `check_plan.py` refuses a
   plan in which a spec criterion has no issue whose verification covers it. `ship`
   refuses a PR whose body lacks the evidence each check names.
   Check: `check_plan.py` fails on a fixture plan with one uncovered criterion and
   passes once it is covered; `ship`'s gate test fails on a PR body missing one
   named piece of evidence.

3. **One approval, then the chain runs.** After Stefan approves the spec (the playback
   in align's step 6), the same session runs decompose, `plan-issues --apply`, then
   `next-issue` for each open issue in "blocked by" order, then `ship`, with no prompt
   in between. It stops and asks only when:
   - a check fails and two fix attempts have not made it pass;
   - the work needs a decision the spec does not settle;
   - an action needs confirmation under the global rules (merging to main or releasing
     in a public repo, deleting or overwriting work, outbound email);
   - a usage limit is reached.
   Check: a trial run on a sandbox repo from an approved three-issue spec ends with a
   merged PR and a closed milestone, and the transcript holds no user prompt between
   the approval and the merge.

4. **Each issue is claimed before work starts.** `next-issue` picks the first open issue
   that is not blocked and not In progress, sets its Project Status to In progress and
   comments the machine and session name. Two sessions on one milestone (workstation and
   Mac) take different issues.
   Check: running `next-issue`'s selection twice against a fixture milestone with the
   first issue claimed returns the second.

5. **A watcher resumes stalled work.** A timer on each machine (systemd on the
   workstation, launchd on the Mac) runs every 30 minutes. A milestone is stalled when
   it was created by `plan-issues`, has open sub-issues, carries no `hold` label, has
   had no commit on its branch and no issue or PR activity for 2 hours, and no Claude
   or Codex session is running in that repo's checkout on that machine. For a stalled
   milestone the watcher opens a tmux window in that checkout running an interactive
   `claude` with `/next-issue` (visible, interruptible), at most 2 such windows per
   machine, and logs what it started. A milestone the watcher has restarted three times
   without a new commit gets the `hold` label and a comment saying why; it is not
   restarted again.
   Check: on a fixture repo with a stalled milestone, one watcher run starts exactly
   one window; a second run 1 minute later starts none; with `hold` set it starts none.

6. **Small requests stay small.** A single-issue request produces an issue and a PR, no
   milestone, no parent issue. Check: `plan-issues` on a one-issue plan creates no
   milestone and no parent.

7. **Claude and Codex both follow it.** Codex prompts carry the same chain (Codex reads
   the next prompt file instead of invoking a skill). The watcher starts Claude only.

## Verification

| Criterion | Check | Evidence | Failure looks like |
|---|---|---|---|
| 1 | Intake rules and structure table in the align skill and Codex prompt; three recorded requests classified by hand | `test_align_intake_rules_in_both_surfaces` run; classification table in the PR | the surfaces disagree, or a request lands in the wrong row |
| 2 | `check_plan.py --spec` on a plan with one uncovered criterion; ship gate on a PR body missing one named test | `test_uncovered_criterion_fails`, `test_missing_named_evidence_fails` runs | the uncovered plan or the incomplete PR passes |
| 3 | Trial run on the sandbox from an approved three-issue spec | merged sandbox PR, closed milestone, `count_prompts.py` output of 0 | the transcript holds a user message between approval and merge |
| 4 | Selection run twice against a sandbox milestone with the first issue claimed | `test_skips_claimed`, `test_skips_blocked` runs | the claimed or blocked issue is selected |
| 5 | Watcher run on a fixture stalled milestone, again 1 minute later, again with `hold` | `test_agent_watch.py` run; watcher log from a live run | a second window starts, or one starts despite `hold` |
| 6 | `plan-issues --apply` on a one-issue plan | `test_single_issue_plan_creates_issue_only` run | a milestone or parent issue is created |
| 7 | Chain text in all Codex prompts; Codex leg of the trial run | `test_chain_continues` run; Codex transcript excerpt in the PR | a prompt tells the user to run the next step |

## In scope

- Toolkit skills and Codex prompts: align, decompose, plan-issues, next-issue, ship,
  and `check_plan.py`, `materialize.py`; the vendored copies in the plugins repo.
- The watcher script and its systemd and launchd units, in dotfiles.
- The global `CLAUDE.md` / `AGENTS.md` sections "Planned work" and "GitHub work".

## Out of scope

- Merging to main or releasing in public repos without confirmation: unchanged.
- Headless `claude -p` runs for implementation. Relay removed its headless implement
  step in 0.4.0; the watcher starts interactive sessions Stefan can watch.
- Cloud scheduled agents.
- Re-planning: the watcher resumes the existing plan and never edits the spec or plan.

## Constraints

- Approval of the spec is the only required stop for private repos.
- The watcher never starts a session in a checkout with uncommitted changes from
  someone else, and never on a branch another session holds (claim comment).
- Memory: each started session counts against the 96G shared budget; 2 per machine.
- The `project` scope on the gh token: the workstation has it (GH_TOKEN); the Mac's
  token lacks it, so the Project steps there wait for `gh auth refresh -s project`.

## Existing surface

- `coding-agent-toolkit` is the source for the workflow skills; plugins vendors them
  (`scripts/sync-from-toolkit.sh`, pre-commit check).
- `plan-issues` already creates milestone, parent, sub-issues and Project items; the
  sub-issue and "blocked by" APIs answer on these repos (checked 2026-12-05).
- The November evaluation can measure the effect on unfinished commitments later; this
  work does not wait for it.

## Open questions

None blocking. Defaults taken, each changeable at approval:
- Stall threshold 2 hours; watcher interval 30 minutes; 2 windows per machine; 3
  restarts before `hold`.
- Private repos: `ship` merges without asking once its gates pass (as today).
