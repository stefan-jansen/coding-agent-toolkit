# Spec: <one-line objective>

> ALIGN artifact. WHAT/WHY end-state — never HOW. Durable contract; the
> `decompose` step decomposes this into milestones/issues without asking the user
> anything. Every section must be verifiable. No TODO/??? placeholders.

## Objective

<One sentence: what is true when this is done that isn't true now.>

## Requests

<Every request in the messages stored in `prompts/`, by file. A request is never left out: what is
not done says why. `check_plan.py --spec` fails when a stored message has no rows.>

From `prompts/<YYYY-MM-DD-HHMM-topic>.md`:

| Request | Outcome |
|---|---|
| <in the user's terms> | Criterion <n> / Later: <when> / Dropped: <reason> / Not feasible: <reason> / Done: <where> |

## Terms

<Every term in this spec that admits readings which would produce different code or
different numbers. `verification terms check spec.md` must pass before decompose.>

Context: <venue, asset class, data source or kind of material, comma-separated>

| Term | Readings | Status | Basis |
|---|---|---|---|
| ... | (a) ... (b) ... | house-definition / readings-agree / resolved-by-author | definition id / data and measured divergence / chosen reading |

## Why

<What breaks or is lost without this. Who feels the pain. The motivating context.>

## Acceptance criteria

<Numbered, each independently verifiable — a check, test, or measurable number.
A reader must be able to mark each pass/fail without judgment calls.>

1. ...
2. ...

## Verification

<One row per acceptance criterion, by number. Shown with the plan for approval;
`decompose` copies each row into the criteria of the issue that covers the
criterion, and `ship` refuses a PR whose body lacks the evidence named here.>

| Criterion | Check | Evidence | Failure looks like |
|---|---|---|---|
| 1 | test, command or inspection | test name and run, file, PR section, screenshot | what the check shows when the criterion is not met |

## In scope

- ...

## Out of scope

<At least one explicit exclusion. Prevents the plan step from over-reaching.>

- ...

## Constraints

<Hard limits: compatibility, performance budgets, deadlines, required/forbidden
tech, interop requirements.>

- ...

## Environment / prior art

<What already exists that this should build on, extend, or match — surfaced by
the align explore phase. Relevant modules, prior deliverables of the same kind,
conventions, reference material. Cite specifics (paths, names) so the plan step
inherits the context instead of re-discovering it.>

- ...

## Existing surface (must not break)

<What this touches and what must keep working — verified against the actual
environment during the explore phase, not just recalled by the user. Files,
APIs, workflows, contracts.>

- ...

## Open questions

<Genuinely undecided items. Each needs a decision rule and an owner, OR an explicit
"deferred — does not block planning" note. Should be empty or deferred before the
spec is considered ready for `plan`.>

- ...
