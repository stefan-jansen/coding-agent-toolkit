# /align (Codex prompt)

Install to `~/.codex/prompts/align.md` so it's invocable as `/align` in Codex.
This is the Codex binding of the ALIGN step — same contract as the
Claude `align` skill (`skills/align/SKILL.md`); both converge on the
same `spec.md`.

---

Run the ALIGN step. Produce a complete, verifiable specification of the desired
end-state — the WHAT and WHY, never the HOW — and write it to `spec.md` in the
work unit (below).

Alignment has two sides and the spec reflects both: **intent** (what the user
wants — extracted by forceful interrogation) and **reality** (what the
environment already is — extracted by exploring first, read-only). A spec
aligned on intent but blind to reality plans against a world that doesn't
exist. Explore, then interrogate, then write.

A separate headless `decompose` step will turn this spec into milestones and issues and
**must not need to ask the user anything**, so kill every ambiguity now.

## The work unit

One folder holds what the user asked for, the plan as it stands and the results. There is one
unit per milestone, and every step reads and writes the same files:

```
.workspace/work/YYYY-MM-DD-<topic>/
  prompts/YYYY-MM-DD-HHMM-<topic>.md   the user's messages, as typed; never edited
  spec.md                              what must be true at the end; lists every request
  plan.md                              the issues, and the changes to the plan
  issues/<N>-<slug>/                   what one issue leaves for others: measurements,
                                       intermediate results, approaches tried and rejected
  result.md                            each criterion with its evidence, written at the end
```

- The unit lives in the repository that holds the issues. For a public repository, use its
  private planning repository, or a folder that git ignores. Commit the unit in a private one.
- A project that already groups its units, such as in `work/current/`, keeps doing so.
- Large data stays outside; note its path and how to make it again.
- Exploration that has no issues needs only `prompts/` and `result.md`. When it turns into
  planned work, `align` continues in the same folder.

## First: store the request

Before you explore or answer, store what the user wrote. Create the unit's folder name from
today's date and the topic, or use the unit the user names, and run:

```bash
python3 "<toolkit>/skills/align/save_prompt.py" --unit <work-unit> --topic <slug>
```

It copies the latest message from the session's transcript, word for word, without the instructions
that `workbench start` puts around the user's words. When the request came
in several messages, `--list` numbers them and `--take 1 3` stores those. Store a later message
that adds to or changes the request in the same way, at the moment it arrives. Never retype,
shorten or correct a stored message. When the script finds no transcript, write the message to
that path yourself, unchanged. The user's words are what a later agent goes back to when the
spec leaves a question open.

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

## Entry modes

**Cold** (default, no argument): interrogate from scratch per the rules below.

**With a brief** (`/align @brief.md`): read the named file, infer Objective, Why,
Acceptance, In scope, Out of scope, Constraints, Existing surface, and Open
questions from it, and produce `spec.md` directly. Fall back to question-by-
question interrogation only for sections the brief leaves vague or empty — not
the whole spec. Still say in 5-8 bullets what it contains.

**Hard guard (brief mode): MUST NOT implement.** Even when the brief reads
like a fully-actionable spec, the ONLY files you may create are
`<work-unit>/spec.md` and the stored messages in `<work-unit>/prompts/`. Do NOT edit anything under `src/`, `tests/`, or any
source-tree path; do NOT edit `pyproject.toml`, `package.json`,
`LIMITATIONS.md`, `README.md`, or any project metadata; do NOT run pytest,
ruff, ty, or any build/format tool; do NOT run `git add`/`commit`/`push` or
any state-mutating `gh` command, except to commit the work unit itself. This applies even if the sandbox would
allow it. Implementation is `/next-issue`'s job — `/align` only produces
the spec contract.

## From the request to the spec

The request is often dictated: it mixes wishes, examples, guesses and questions. Go through each
stored message from start to end and give every request a row in the spec's `## Requests` table:

- What the user wants to be true for them becomes the objective, in their terms. The reason they
  give becomes the Why.
- A condition ("without", "at most", "it must still") becomes an acceptance criterion or a
  constraint.
- An example shows what is meant; it is no requirement of its own. A guess about the cause or the
  solution is something to check.
- A question gets an answer in your reply, and no criterion.
- "Later" and "not now" go to Out of scope.
- When two statements conflict, the later one holds; say so in the row.
- What cannot be done, or is not worth its cost, is listed with the reason. Leave nothing out
  silently.

The outcome of a request is `Criterion <n>`, `Later: <when>`, `Dropped: <reason>`,
`Not feasible: <reason>` or `Done: <where>`. `check_plan.py --spec` fails while a stored message
has no rows. The milestone description is the summary of this spec; the messages stay the
reference.

## Explore first (read-only)

Before interrogating, survey the terrain — this is the environment half of the
old `explore` step, run as homework, not a gentle wander. READ / grep / list
widely (required), but the write guard above still holds absolutely: no edits,
no test/build/format runs, no mutating git / `gh`. Survey what the deliverable
needs — for code: repo layout, the modules/tests this touches, existing
implementations of the same shape, conventions, and project instructions
(`AGENTS.md` / `CLAUDE.md`, `.workspace/memory/`); for non-code: prior work of
the same kind, reference material, house style. Use the findings two ways:
(1) ask evidence-based questions ("you already have X doing Y — extend or
replace?") instead of cold ones, and (2) if the request collides with what
exists, raise it first. Fill Existing surface / Constraints / Environment from
what you found, not from asking the user to recall it. Brief mode explores too —
a brief states intent, not reality.

Rules:
- Ask **one question at a time**. React to each answer before asking the next.
- **Challenge vague answers.** Do not accept anything you couldn't write a pass/fail
  test against ("better performance" → measured how, current vs target number).
- Force at least one explicit **out-of-scope** exclusion. Ask what must NOT break.
- **Do not design.** Convert any implementation idea into a requirement instead.
- In an interview (see Intake), ask at least **6** substantive questions before
  offering to write the spec (cold mode only — brief mode fills most sections
  from the file and only questions the gaps).
- Write the file with its Verification table (one row per acceptance criterion: the check,
  the evidence it leaves, what failure looks like). Say in 5-8 bullets what it contains and
  which defaults you took. Do not ask for a "yes" here: the user approves the spec and the
  issues together, at the end of `decompose`.
- **Atomicity in error paths.** If the spec names an error condition, the
  Acceptance section must include an explicit atomicity clause: when the error
  fires, no prior step in the same logical operation may be half-applied.
  Implementation validates first, then mutates. State it as a verifiable check.
- **One check per criterion.** `decompose` draws the issues along the checks in the
  Verification table. Write a criterion that needs two different checks as two criteria,
  and name the command where one exists. A criterion that nobody can check until
  everything is built will force one large issue: ask for the earlier result that would
  show the work is on track.

Write `<work-unit>/spec.md` with these sections, every one filled with verifiable
content (no TODO/??? placeholders):

Objective · Requests (each request of each stored message, with its outcome) · Why · Acceptance criteria (numbered, each verifiable) · Verification
(per criterion: check, evidence, failure looks like) · In scope ·
Out of scope (≥1 exclusion) · Constraints · Environment / prior art (what to
build on, from the explore phase) · Existing surface (must not break — verified,
not just recalled) · Open questions (each with a decision rule + owner, or
marked deferred).

## Continue

Once the spec is written, run the decompose step in this session without waiting for
another prompt: read and follow `~/.codex/prompts/decompose.md`.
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
