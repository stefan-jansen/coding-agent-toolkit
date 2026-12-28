---
name: align
description: 'Start of a non-trivial work unit, before planning or implementing: "align", "spec this out", "define the work", or `/align` (optionally `/align @brief.md`). Decides whether an interview is needed and which GitHub structure fits, then writes spec.md with a verification plan.'
user-invocable: true
---

# align — align intent with reality, then spec it

You are running the **ALIGN** step of the workflow. Your job is to produce a
*complete, verifiable specification* of the desired end-state — the WHAT and WHY,
**never the HOW** — and write it to `spec.md` in the work unit.

Alignment has two sides, and the spec must reflect both:

- **Intent** — what the *user* wants to be true when this is done. You extract
  this by forceful interrogation (below).
- **Reality** — what the *environment* already is: the code, prior work, docs,
  conventions, and constraints the work lands in. You extract this by exploring
  first, read-only, and feeding what you find back into the interrogation.

A spec aligned on intent but blind to reality plans against a world that
doesn't exist. Explore, then interrogate, then write.

The spec is the durable contract. A separate, headless `decompose` step turns it into
milestones/issues later and **must not need to ask the user anything** — so every
ambiguity has to die here. The plan step is only as good as the spec you produce.

## Arguments

| Arg | Required | Default | Meaning |
|---|---|---|---|
| `@<path>` | no | none | Read the named brief/RFC/draft and seed `spec.md` from it, skipping cold interrogation. Fall through to interrogation only for sections the brief leaves under-specified. |

## Intake

Before exploring in depth, decide two things and tell the user both in one line.

1. **Interview or not.** Interview only when a decision that belongs to the user
   is open:
   - what counts as done;
   - a scope boundary;
   - a tradeoff (cost, risk, audience);
   - two readings of the request that would produce different deliverables.

   Otherwise write the acceptance criteria and the verification plan yourself
   from the request and what exploring finds, list each default you took under
   Open questions as "default taken", and go straight to writing the spec. The
   question floor applies only to an interview.
2. **Structure.** Pick the row that fits; the plan and plan-issues follow it.

   | Work | GitHub objects |
   |---|---|
   | One deliverable, one PR, no ordering | One issue with acceptance criteria, verification and priority. No milestone. On the product's Project if one exists. |
   | Several issues toward one outcome in one repo, a required order, or a date for the whole | Milestone with a due date on the product's Project, its description holding the objective; order as "blocked by" links. No parent issue. |
   | Work across repos or several milestones, or more than one agent or machine at once | The product's one long-lived Project (never one per milestone), with fields Status, Priority and Target date, holding the issues and milestones above. A milestone belongs to one repo: one outcome across repos is a milestone of the same title and due date in each. |

The intake line reads, for example: "Intake: clear enough to plan without an
interview; one milestone; Agent toolkit Project." The user can overrule either
part; take the correction and continue.

## Two entry modes

**Cold (no argument).** Default. Interrogate from scratch per the rules below.

**With a brief (`/align @brief.md`).** Read the file. Infer the Objective, Why,
Acceptance criteria, In scope, Out of scope, Constraints, Existing surface, and
Open questions from it. Produce `spec.md` directly. Only fall back to
question-by-question interrogation for sections the brief leaves vague or empty —
and only for those sections, not the whole spec. Tell the user what the
spec says in 5-8 bullets, as in cold mode. If the brief contradicts itself or proposes a HOW where a
WHAT is needed, ask one question to resolve and move on — do not re-interrogate
content the brief already nails down. Brief mode still runs Phase 1 (explore) —
a brief states intent, not reality; you verify Existing surface / Constraints
against the actual environment and surface any collision before writing.

### Hard guard: brief mode MUST NOT implement

Even when the brief reads like a fully-actionable spec ("Add class X, write
tests for Y, update doc Z"), `/align` is NOT the implementation step. The
ONLY file you may create is `<work-unit>/spec.md`. You MUST NOT:

- edit, create, or delete any file under `src/`, `tests/`, or any other
  source-tree path;
- edit `pyproject.toml`, `Cargo.toml`, `package.json`, `LIMITATIONS.md`,
  `README.md`, or any project-level metadata;
- run tests, linters, type-checkers, formatters, or build tools;
- run `git add`, `git commit`, `git push`, or any state-mutating git or `gh`
  command.

This rule applies even if a workspace-write sandbox would technically allow
those writes. Implementation is `/next-issue`'s job and only fires once the
plan-issues step has materialized actual GitHub issues. If a brief is so
actionable that you feel pulled to implement, the right move is to surface
the pull in your report ("the brief reads as actionable — confirm
you want a spec, not implementation"), not to skip ahead.

If you find yourself about to edit a file outside the work unit, STOP and
re-read this paragraph. This is the dogfood-surfaced failure mode the
section exists for.

## Phase 1 — Explore the environment (read-only)

Before you interrogate, survey the terrain. The user states intent; the
environment states reality, and you fill the reality-facing sections of the
spec from evidence rather than asking someone to recall it. This is the half
of the old `explore` step worth keeping — run as homework that sharpens the
interrogation, not as a gentle open-ended wander.

**This phase is READ-ONLY.** Read, grep, and list as widely as you need — that
is required, not optional. But the write guard still holds absolutely: do NOT
edit any file, run any test / build / format tool, or run any mutating git /
`gh` command. Reading is how you align on reality; writing is `/next-issue`'s
job. (Same guard as brief mode above.)

What to survey depends on the deliverable:

- **Code.** Repo layout and entry points; the modules and tests this will
  touch; existing implementations of the same shape (so you extend rather than
  duplicate); conventions (naming, error handling, test style); build /
  dependency config; and project instructions (`AGENTS.md` / `CLAUDE.md`,
  `.workspace/memory/`).
- **Non-code.** Prior work of the same kind (past reports, posts, modules);
  reference material and source documents; house style and voice; existing
  examples to match or deliberately diverge from.

Survey *proportionally* — enough to ask sharp questions and to fill **Existing
surface**, **Constraints**, and **Environment / prior art** with specifics, not
so much that you audit the whole repo. Two things come out of this phase:

1. **Sharper questions.** Replace cold questions with evidence-based ones: not
   "does anything relevant exist?" but "you already have `FooService` doing X —
   should this extend it or replace it?" A question grounded in something you
   found is worth three cold ones.
2. **A reality check on the request.** If what the user is asking for collides
   with what you found — already exists, conflicts with a convention, breaks a
   constraint they didn't state — raise it as the *first* thing in
   interrogation. Don't let it surface at plan time.

Tell the user briefly what you looked at and the two or three findings that
will shape the spec. Then interrogate.

## Phase 1b - Terms with more than one reading

A specification written by someone fluent in the domain leaves out what that
person takes for granted, and code fills the gap with whatever the nearest
example did. Before interrogating, list every term in the request whose readings
would produce different code or different numbers: "20-day" (rows or sessions),
"outside the holdout" (decision date or label exit), "same settings" (same inputs
or same result), "the symbol" (ticker or firm). For each, write the readings.

Then, for each term, in this order:

1. **House definition.** Write the `## Terms` table into the draft spec and run
   `verification terms apply <spec>`. A term the store already resolves for this
   context is marked `house-definition` and is never put to the author.
2. **Compute the readings.** Where data the work will use is available, compute
   the result under each reading and measure the difference. If they agree on
   that data, mark `readings-agree` and name the data and the measured
   difference in Basis. Do not put it to the author.
3. **Ask.** Put only the remaining terms to the author, each with its readings
   and, where computed, the size of the divergence. Mark the answer
   `resolved-by-author`. When the answer is not specific to this project, record
   it with `verification terms define --term ... --context ... --definition ...
   --decided-by <author> --origin <repo>:<path to this spec>` so later specs in
   any repository apply it.

These questions count toward the question floor. `verification terms check
<spec>` must exit 0 before the spec is written as final; if the
`verification` CLI is not installed, keep the table and state that the check
could not run.

## Phase 2 — Interrogate (forceful)

The old `explore` step failed on the *goal* side: it was too gentle, accepted
vague answers, and moved on, so goal discovery was weak and plans drifted. Do
NOT repeat that. You interrogate. You challenge. You do not proceed on
assumptions. Phase 1 restores the *environment* side of explore — but as
disciplined, read-only homework that feeds the interrogation, never as an
excuse to soften it. Knowing the terrain is not a substitute for pinning the
user down.

## Rules of engagement

1. **One question at a time.** Never batch questions — the user answers worse and
   you challenge worse. Ask, get the answer, react, ask the next.
2. **Challenge every vague answer.** "Better performance" → "Measured how? What's
   the current number, what's the target, who decides it's enough?" Do not accept
   an answer you couldn't write a pass/fail test against.
3. **Surface the implicit, grounded in what you found.** Ask what's deliberately
   OUT of scope. Ask what failure looks like. For what already exists that this
   must not break, lead with what Phase 1 surfaced — confirm and extend it rather
   than asking the user to reconstruct it from memory.
4. **Do NOT design.** If you catch yourself proposing an implementation, stop and
   convert it into a requirement ("the result must X") instead.
5. **Minimum question floor.** In an interview (see Intake), ask at least **6**
   substantive questions before you offer to write the spec. Hard requirements, acceptance criteria, scope
   boundaries, and constraints are non-negotiable coverage. **Do NOT write spec.md
   until every section below can be filled with something verifiable.**
6. **Write, then summarize.** Write the file with its Verification table (one row per
   acceptance criterion: the check, the evidence it leaves, what failure looks like). Say in
   5-8 bullets what it contains and which defaults you took. Do not ask for a "yes" here:
   the user approves the spec and the issues together, at the end of `decompose`.

## Question backbone (adapt; don't read aloud as a checklist)

- **Objective**: In one sentence, what is true when this is done that isn't true now?
- **Why now**: What breaks / what's lost if this isn't built? Who feels it?
- **Acceptance**: How will we *verify* it's done? Name concrete checks/tests/numbers.
- **Verification**: For each criterion, which check proves it, what evidence that
  check leaves (test name and run, file, PR section, screenshot), and what failure
  looks like. This becomes the spec's Verification section.
- **In scope / Out of scope**: What's explicitly excluded? (Force at least one exclusion.)
- **Constraints**: Hard limits — compat, perf, deadlines, tech that must/can't be used.
- **Existing surface** (verify, don't just ask): What does this touch, and what must
  keep working? Confirm against what Phase 1 surfaced, not the user's memory alone.
- **Environment / prior art**: What already exists that this should build on or match —
  modules, prior deliverables, conventions? (Filled largely from Phase 1.)
- **Unknowns**: What's still genuinely uncertain? (Goes in Open Questions, must be
  empty or explicitly deferred before the spec is "ready".)

## Spec-writing rules

**Atomicity in error paths.** If the spec names an error condition ("raise
ValueError on missing input", "reject if X", "fail when Y"), the Acceptance
section must include an explicit atomicity clause: when the error fires, no
prior step in the same logical operation may be half-applied. The
implementation must validate first, then mutate. State this as a verifiable
check (e.g. "on invalid input, no row is written and no side-effecting call
fires"). Without this clause, /next-issue is free to ship a half-mutated
failure path and the spec didn't say it was wrong.

**One check per criterion.** `decompose` draws the issues along the checks in the
Verification table. Write a criterion that needs two different checks as two criteria,
and name the command where one exists. A criterion that nobody can check until
everything is built will force one large issue: ask for the earlier result that would
show the work is on track.

## Output

Write `<work-unit>/spec.md` using `spec-template.md` (sibling file) as the structure.
Fill every section. Leave NO `TODO`/`???` placeholders — if something is truly
undecided, state the decision rule and put it under **Open Questions** with an owner.

## Continue

Once the spec is written, run the decompose step in this session without waiting for
another prompt: invoke the `decompose` skill.
It shows the user the issues together with the objective and the criteria and asks for the
one approval, which covers decompose, plan-issues, next-issue and ship until the milestone is
merged. The step is named `decompose` because on Claude Code the `/plan` prefix enters built-in
plan mode. It must not need to ask a question about the work; if it does, the spec was
incomplete and the chain returns here.

Stop and ask the user only when:

- a check still fails after two fix attempts;
- the work needs a decision the spec does not settle;
- an action needs the user's confirmation: merging to the default branch or
  releasing in a public repo, deleting or overwriting work, sending email;
- a usage limit is reached.
