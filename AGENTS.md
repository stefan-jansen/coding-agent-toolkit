# coding-agent-toolkit

Contributor / maintainer notes. For the project introduction, see
[`README.md`](README.md).

## Purpose

Provide a small set of host-neutral workflow steps - `align`, `decompose`,
`plan-issues`, `next-issue`, `ship`, `backlog-review`, `handoff`, `continue` - that take
a piece of work from rough idea to done, identically on Claude Code
and OpenAI Codex. The chain owns the structural work around producing
the thing: clarifying what "done" means, breaking it into chunks,
accumulating references and constraints as they surface, tracking
progress, carrying memory across sessions and host swaps, and
projecting state onto GitHub for review and version control. Local
state for each piece of work lives in `.workspace/work/YYYY-MM-DD-<topic>/`
(`prompts/`, `spec.md`, `plan.md`, `issues/`, `result.md`; the layout is defined in
`skills/align/SKILL.md`); GitHub is the public projection
(milestone / issues / branches / PRs / `Closes #N`). The dominant
deliverable is a merged PR; the chain drives non-code work too (a
research report, a course module, a long-form post) since the
projection doesn't care what the deliverable is. The actor is the
agent; this repository supplies the step definitions and the
file-shaped contract they share.

## Cross-host primitive

The contract that makes the toolkit host-neutral is **shared durable
state under `.workspace/`**, read natively by both Claude Code and
Codex. There is no orchestrator. Either host runs a step; the step
writes files; the other host picks the state up by reading the same
files.

| Path | Role |
|---|---|
| `AGENTS.md` (this file) | Canonical project instructions, read natively by Codex and by Claude Code. There is no `CLAUDE.md`: Claude Code reads `AGENTS.md` only when none exists. |
| `.workspace/memory/` | Persistent project memory; load on demand. |
| `.workspace/transitions/YYYY-MM-DD/HHMMSS.md` | `/handoff` output; `/continue` resumes from any of these on either host. |
| `.workspace/work/` | Work units, one per milestone. This repository is public: units with the user's own messages stay out of it. |

Keep this contract tight. Never seed `.claude/transitions/` or
`.codex/state/` for new work; never invent a `run-as-other-host`
shortcut.

## Step chain

```
align           →  prompts/*.md (the user's messages, save_prompt.py), then
                   spec.md with Requests and Verification tables
decompose       →  plan.md             (issue contract; check_plan.py --strict --spec);
                   the user approves spec and plan together, once
plan-issues     →  milestone + due date, parent, sub-issues, blocked-by links,
                   Project items (dry run, then --apply; materialize.py, idempotent)
                   a changed plan: entry in ## Changes, then update_issues.py
next-issue      →  claim issue-<N> in the issue repo (select_issue.py --claim);
                   first pushed change in the code repo -> --open-pr;
                   PR with Reuse / Performance / Tests sections
ship            →  check_pr.py gate per issue PR, squash-merge; close milestone
                   when no issue is open (close_milestone.py) and write result.md
backlog-review  →  classify open issues; apply only approved actions
handoff         →  .workspace/transitions/YYYY-MM-DD/HHMMSS.md
continue        →  read latest transition, verify, surface next steps
                   (no auto-execute)
```

Each of align, decompose, plan-issues, next-issue and ship runs the next step
itself (Codex: reads and follows the next prompt file); decompose waits for the
user's one approval first. next-issue and ship alternate until the milestone closes.
Every one of the five ends with the same four stop conditions, which
`tests/test_prompt_consistency.py::test_chain_continues` holds identical. In a
Claude session `merge_guard.py` (registered by the plugin's `hooks.json`) runs
ship's gate on any other `gh pr merge` or merge API call.
`claim_stop_guard.py` (a Stop hook there) keeps a session working while it
holds a claim with no `Blocked:` line on the issue or its subsequent PR.
When the repositories differ, ship also releases the separate claim after merge.

Each step lives under `skills/<step>/`. `decompose` is not called `plan`
because `/plan` is Claude Code's built-in plan-mode prefix.

## Three surfaces, one source

| Surface | Location | Contents |
|---|---|---|
| Canonical | `skills/<step>/SKILL.md` here | Source of truth. |
| Claude plugin mirror | `workflow/skills/<step>/SKILL.md` in the [coding-agent-plugins](https://github.com/stefan-jansen/coding-agent-plugins) marketplace | Byte-identical mirror; how Claude users install. |
| Codex prompt | `codex/prompts/<step>.md` here | Codex-shape mirror; `codex exec` invokes by name. |

When you edit a step, edit all three. Verify byte-identity between
canonical and the plugin mirror (`diff -q`). The Codex prompt may
shape the same contract differently in the markdown body, but its YAML
frontmatter must stay strictly parseable - Codex uses strict YAML and
will silently skip an invalid prompt.

## agent-widget

`agent-widget/` is a desktop program, not a step: the hard constraints below do
not apply to it, and it has no plugin or Codex mirror. It runs from the checkout
with the system Python (PyGObject, GTK 3) on Linux and through uv (PyObjC) on macOS;
what both windows list and do belongs in `board.py`. `agent_widget/sessions.py` is piped to
`python3` on other machines, so it stays one stdlib-only file that runs on 3.9.
Tests: `cd agent-widget && python3 -m pytest`.

## Hard constraints

1. **Host-neutral state.** Durable state lives in `.workspace/`. Never
   seed `.claude/transitions/` or `.codex/state/` for new work.
2. **Statelessness.** Each step invocation starts fresh. All carry-over
   is files on disk.
3. **Self-containment.** Judgement lives inline in the SKILL or prompt.
   Deterministic checks live in stdlib-plus-`gh` Python scripts beside the
   skill that owns them (`skills/<step>/*.py`), run by relative path, so
   they are tested (`uv run pytest`; `-m github` for the sandbox
   integration tests). Nothing outside this repo is sourced.
4. **Idempotency.** Steps are safe to re-run. `/continue` re-verifies
   on each call; `/ship` is a no-op when already shipped.
5. **MCP optional.** Steps use `gh`, `git`, and the filesystem. No MCP
   is required for a step to do its job.
6. **Verify durable files only.** `/handoff` verification snapshots
   list commit SHAs, milestone states, branch tips, skill / prompt
   inventories - never session-relative rotating files (e.g. `HH.md`).

## Session progress tracking

Write hourly progress under `.workspace/transitions/YYYY-MM-DD/HH.md`
(the project hook auto-creates the file). Append every 15–20 minutes
or at milestones. Run `/handoff` at end-of-session or when approaching
a context-budget cliff to produce the durable `HHMMSS.md` snapshot that
`/continue` resumes from.

## References (read on demand)

- [`README.md`](README.md) - project introduction.
- [`docs/planmode-probe.md`](docs/planmode-probe.md) - host plan-mode
  empirical findings.
- [`docs/api-drift-detection.md`](docs/api-drift-detection.md) -
  design note on what is deliberately not built yet.
- [`docs/relay-lessons.md`](docs/relay-lessons.md) - what the
  predecessor experiment taught.
- `.workspace/memory/` - persistent project memory (indexed below).
- `.workspace/work/` - active work units.

@.workspace/memory/MEMORY_INDEX.md
