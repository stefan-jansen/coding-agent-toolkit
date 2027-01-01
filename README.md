# coding-agent-toolkit

Take a piece of work from rough idea to merged PR - with the same
workflow on Claude Code and OpenAI Codex, and durable state on disk so
either agent picks up where the other left off.

`coding-agent-toolkit` is eight workflow steps - invoked as slash
commands in Claude Code or prompts in Codex - that handle the structure
*around* building the thing: pinning down what "done" means, breaking it
into chunks, projecting the plan onto GitHub for review and version
control, and carrying context across sessions and hosts. The agent does
the work; the toolkit keeps the state.

## What you get

- **A spec-first workflow, projected onto GitHub.**
  `align → decompose → plan-issues → next-issue → ship` turns a rough request
  into a milestone, issues, branches, and merged PRs - a trail humans can
  review, not an opaque agent transcript.
- **The same workflow on Claude Code and OpenAI Codex.** Every step ships
  as both a Claude skill and a Codex prompt; shared state under
  `.workspace/` is read natively by both, so you can swap hosts
  mid-feature without re-explaining.
- **Session continuity that doesn't go stale.** `handoff` writes a
  snapshot of read-only checks with expected values; `continue` replays
  it and flags what changed - so work survives context limits, restarts,
  `/clear`, and day boundaries.
- **Not just code.** The same chain drives a research report, a course
  module, or a long-form post. `Closes #N` closes an issue about a
  chapter draft as cleanly as one about a bug fix.
- **Optional code-review surfacing.** If you use
  [roborev](https://github.com/kenn-io/roborev), open reviews on the
  current branch show up when a session starts.
- **A list of the sessions that wait for you.** [agent-widget](agent-widget/README.md)
  is an optional floating window for Linux and macOS: it shows which Claude Code
  and Codex sessions ask something, on this machine and others, and a click opens
  the session. It needs your sessions to run in tmux; the steps do not.

## The eight steps

```
align ──▶ decompose ──▶ plan-issues ──▶ next-issue ◀──▶ ship
spec.md   plan.md       milestone,      claim issue-<N>, gate, squash-merge
          checked,      issues,         impl, tests, PR  each issue PR; close
          approved once Project items   with evidence    milestone when done

backlog-review - on request, and report-only at plan-issues and ship
handoff / continue - at any session, host, or day boundary
```

| Step | Does |
|---|---|
| `align` | Surveys the codebase / prior work read-only, then interrogates you into `spec.md` - a verifiable end-state aligned to both your intent and what already exists. Seed it from a brief and it asks only what the brief left open. |
| `decompose` | Breaks the spec into issues a reviewer can check in one sitting (`plan.md`), each carrying the issue contract below; `check_plan.py --strict` validates it. Named `decompose` because `/plan` is Claude Code's built-in plan mode. |
| `plan-issues` | Creates the milestone with its due date and the spec's objective, one issue per chunk with priority and an optional human assignee, the blocked-by links that order them, and the GitHub Project items with Status and Target date. Dry-run by default; `--apply` to write; a re-run creates nothing. |
| `next-issue` | Claims the first ready issue (open, blockers closed, no line `Waits for: <what>` in force, no branch yet, in plan order) by pushing `issue-<N>` in the issue repository. The first pushed change opens a draft PR in the code repository (`--code-repo`, defaults to the issue repository) with Reuse, Performance and Tests sections added before review. |
| `ship` | Merges each ready issue PR whose gate passes: the three sections, and every test or command its issue names. Closes the milestone once none of its issues is open. In a Claude session the plugin's merge guard runs the same gate on any other merge. |
| `backlog-review` | Puts every open issue of a repo or Project in one class (complete, missing fields, stale, likely duplicate), lists overdue milestones, and applies only the closures you approve. |
| `handoff` | Writes a transition file: prose summary plus a bash snapshot of read-only checks with inline `# expect:` values. |
| `continue` | Replays a transition's snapshot, flags any drift, and surfaces next steps and open code reviews. Never auto-executes. |
| `delegate` | Coordinate your other Claude Code sessions over `ListAgents` / `SendMessage`: discover peers, address the right one, send an actionable message, monitor the reply. Claude-only (Codex has no cross-session messaging), so it ships no `codex/prompts/` mirror. |

A session can also be for one issue: `next-issue --issue <N>` ends after that issue
and closes with a short record (outcome, results, what is left open, what was not
checked). `delegate` starts other sessions in the same form.

`Closes #N` in each issue PR's body closes that issue when the PR merges;
`ship` then closes the milestone once none of its issues is open. A milestone
belongs to one repository; one outcome across repositories is a milestone of
the same title and due date in each, all on the product's one Project. GitHub is the state machine; the
file each step writes on disk is the contract the next step (or the next
agent) reads instead of re-deriving state.

### The issue contract

Every open issue has one `priority:p0`-`p2` label, a milestone with a due date
when it belongs to a multi-issue plan, and non-empty acceptance criteria.
`skills/backlog-review/issue_hygiene.py --repo <owner/name>` (or
`--project <owner/number>`) lists each issue that lacks one and exits 1. The
plan carries these fields (`Due:`, optional `Assignee:` and `Project:`, and per issue
`Priority:` with the sections `Purpose`, `Deliverable`, `Context`, `Scope`, `Acceptance criteria and tests`,
`Decisions requiring approval` and `Review evidence`; a research issue opens with `Question` and `Decision`), so they reach GitHub without hand-editing. Each plan issue also has a
`Key: <slug>` line, by which `plan-issues` finds its GitHub issue after a title change.

The scripts beside the skills (`save_prompt.py`, `check_plan.py`, `materialize.py`, `update_issues.py`,
`check_pr.py`, `issue_hygiene.py`, `backlog_review.py`) are stdlib Python plus
the `gh` CLI. The `gh` token needs write access to the repository (issues,
labels, milestones) and the `project` scope (`gh auth refresh -h github.com -s
project`). Their tests run with `uv run pytest`; `uv run pytest -m github` runs
the integration tests against a sandbox repo and Project.

## How this relates to coding-agent-plugins

Two repos, one system - this trips people up, so plainly:

- **coding-agent-toolkit** (this repo) is the **workflow** - the eight steps,
  their documentation, the canonical Claude skill sources, and the Codex prompt
  mirror. It is host-neutral: the same steps on Claude Code and Codex.
- **[coding-agent-plugins](https://github.com/stefan-jansen/coding-agent-plugins)**
  is **how Claude Code installs it** - a plugin marketplace where these steps
  ship as the `workflow` plugin, alongside optional plugins you'll want
  (`setup` to bootstrap projects, `memory`, `transition`, `roborev`, and more).

You don't choose between them. On Claude Code you install the toolkit *through*
the marketplace; on Codex you use the prompt mirror directly. The installer
below wires both up for you.

## Quick start

**One command, once per machine:**

```bash
git clone https://github.com/stefan-jansen/coding-agent-toolkit.git
cd coding-agent-toolkit && ./install.sh
```

`install.sh` finds or clones the plugins marketplace, registers it in your
**user-level** `~/.claude/settings.json`, and enables the core plugins
(`setup`, `workflow`, `transition`, `memory`) globally. Because they're enabled
at user level, the steps are available in **every** project - including a
brand-new empty folder - with nothing to copy in per project. (It merges
non-destructively and backs up your settings first; re-run any time. Needs
`git` and `jq`. If `~/.codex/` exists it also links the Codex prompts.)

**Then, in any project:**

```bash
/setup:project  # bootstrap this folder: .workspace/ + AGENTS.md (interview-driven)
/align      # start a piece of work; once you approve the plan, the rest runs to a merged result
/handoff    # at a session/host/day boundary; resume with /continue
```

**Without the installer (manual / Claude-only):** copy or symlink `skills/`
into a project's `.claude/skills/`, or enable the `workflow` plugin from the
marketplace yourself. **Codex:** point your prompts directory at
`codex/prompts/`. The `SKILL.md` in each `skills/<step>/` directory is that
step's authoritative documentation - there is no separate runtime to install.

## Cross-agent state

Swapping between Claude Code and Codex works because there is no
orchestrator - the shared state is the filesystem, and both hosts read it
natively. The next session, whichever host it runs on, picks up by
reading what the previous one wrote.

| Path | Contents |
|---|---|
| `AGENTS.md` | Canonical project instructions, read natively by Codex and by Claude Code. Do not add a `CLAUDE.md`: Claude Code reads `AGENTS.md` only when none exists. |
| `.workspace/memory/` | Persistent project memory - facts that survive a `/clear`. |
| `.workspace/transitions/` | Session handoffs (`handoff` / `continue`). |
| `.workspace/work/YYYY-MM-DD-<topic>/` | One work unit per milestone: `prompts/` (the user's messages, as typed), `spec.md`, `plan.md`, `issues/<N>-<slug>/`, `result.md`. |

There is deliberately no "execute as the other host" command - wrapping
`claude -p` or `codex exec` in a subprocess just to pass file paths
through loses context on every call. That was the lesson from the
[relay experiment](docs/relay-lessons.md) this toolkit replaces.

## Session continuity

A prose handoff goes stale silently: the next session can't tell whether
what it describes is still true. `handoff` fixes that by pairing the
prose with a fenced bash block of read-only commands, each carrying an
inline `# expect: <value>`. The next session - same agent or different,
same host or different - runs:

```
continue from .workspace/transitions/YYYY-MM-DD/HHMMSS.md
```

`continue` executes each command, compares the output to the expected
value, and flags every divergence. Drift is information, not failure - a
repo one commit ahead is fine; a milestone that has since closed may
matter. It surfaces suggested next steps but does not act on them.

## Code review (optional)

If you use [roborev](https://github.com/kenn-io/roborev), `continue` and
an optional Claude Code `SessionStart` hook surface any open reviews on
the current branch - silent when roborev isn't installed, when the branch
is clean, or when the daemon doesn't answer within half a second.

Turning it on takes two steps, and the first is enough on its own:

1. **Install roborev** (its own instructions). A `roborev` binary on
   `PATH` is all `continue` needs, on either host.
2. **For the session-start summary in Claude Code**, enable the `roborev`
   plugin from the
   [coding-agent-plugins](https://github.com/stefan-jansen/coding-agent-plugins)
   marketplace in your project's `.claude/settings.json`:

   ```json
   { "enabledPlugins": { "roborev@local": true } }
   ```

## Repository layout

```
skills/                  Canonical Claude skill source (one dir per step,
                         with the step's scripts beside its SKILL.md)
  align/  backlog-review/  continue/  decompose/  delegate/  handoff/
  next-issue/  plan-issues/  ship/
codex/prompts/           Codex prompt mirror (one file per step)
agent-widget/            Floating list of waiting sessions (own README and tests)
tests/                   pytest suite for the scripts and the prompt mirror
docs/
  planmode-probe.md      Empirical findings on host plan-mode behaviour
  api-drift-detection.md A design note on what is deliberately not built yet
  relay-lessons.md       What the predecessor experiment taught
pyproject.toml           Version (1.8.0) and dev tools: pytest, ruff
install.sh               One-time system installer (registers the marketplace,
                         enables core plugins at user level)
AGENTS.md                Canonical project instructions
LICENSE                  MIT
```

## Background

- **[relay](docs/relay-lessons.md)** was a Python CLI that tried to
  orchestrate Claude Code and Codex as subprocess backends from the
  outside. Its step chain and the GitHub-as-projection convention
  survived; the orchestrator-from-outside premise did not.
- **[claude-code-toolkit](https://github.com/stefan-jansen/claude-code-toolkit)**
  is a broader, Claude-only collection of patterns and plugins, now
  superseded by this. This toolkit is narrower - eight steps, two hosts,
  one job.
- It is a sibling, not a competitor, to
  [roborev](https://github.com/kenn-io/roborev): roborev reviews code,
  this toolkit drives work. The two compose.

## Status and contributing

Pre-1.0. The step contracts are stable enough to use daily, but their
shape may still shift in response to friction surfaced in real work.
Issues and PRs welcome - the [planmode-probe](docs/planmode-probe.md) and
[api-drift-detection](docs/api-drift-detection.md) notes are the best
starting point for understanding the design choices.

## License

MIT - see [`LICENSE`](LICENSE).
