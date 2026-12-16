# Spec: one command sets up a new project's agent infrastructure and hands off to an agent that proposes the rest

Status: draft, awaiting Stefan's approval (2026-12-16).

## Objective

Running `agent-init` in a new or existing project directory brings it to the
canonical Claude + Codex layout and starts an agent (Claude Code by default,
Codex with `--codex`) that gathers the project's purpose, objectives,
requirements and existing documents, then proposes `AGENTS.md`, any further
instructions, configuration and documentation, and the project and agent
structure, as a page Stefan reviews in the browser, and writes them only after he
approves.

## Terms

Context: coding-agent toolkit, project bootstrap, Claude Code and Codex hosts

| Term | Readings | Status | Basis |
|---|---|---|---|
| latest standardized setup | (a) the plugin marketplace and toolkit checkouts as they are on disk (b) those checkouts fast-forwarded to `origin/main` first | resolved-by-author | (b) when the checkout is clean and fast-forwardable; otherwise (a), and `agent-init` names the checkout it left alone and why |
| approve | (a) a reply in the agent's chat (b) an action on the review page | resolved-by-author | (a). The page is for reading and comments; the decision is a chat reply, the same on both hosts |
| proposal | (a) text in the chat (b) files under `.workspace/work/project-setup/proposal/` rendered as one page | resolved-by-author | (b). Every proposed file exists on disk before approval, so what is approved is what is written |

## Why

Each new project today starts with a manual sequence: run the toolkit installer
if this machine lacks it, open Claude, invoke `/setup:project`, answer its
interview, read an `AGENTS.md` in the terminal, fix it by hand. Codex has no
`/setup:project` at all. The result differs per project and per host, and the
generated `AGENTS.md` is reviewed in a terminal rather than as a document.
Stefan starts several projects a month, and every later session in each one reads
what this step writes.

## Acceptance criteria

1. After the toolkit's `install.sh` runs, `agent-init` is on `PATH` on the
   workstation (Linux) and the Mac (macOS, bash 3.2), and `agent-init --help`
   exits 0 and lists every flag.
2. In an empty directory, `agent-init --no-launch` produces a git repository with
   `AGENTS.md` absent (the agent proposes it), `.workspace/{memory,memory-auto,transitions,work}`,
   `.workspace/memory/MEMORY_INDEX.md`, `.claude/settings.json`, and a gitignored
   `.claude/settings.local.json` whose `autoMemoryDirectory` is this checkout's
   absolute path; no `CLAUDE.md` exists in the directory or above it.
3. A second `agent-init --no-launch` in the same directory changes no file
   (content hashes of every file identical, `git status --porcelain` identical).
   In an existing repository with its own `AGENTS.md`, settings and memory files,
   it changes none of them.
4. Before setup, `agent-init` fast-forwards the plugin marketplace checkout and
   the toolkit checkout to `origin/main` when each is clean and fast-forwardable,
   and otherwise leaves it unchanged and prints which checkout and why (dirty,
   diverged, offline). It never resets, stashes or discards.
5. Without a flag it launches `claude` with the initial prompt; with `--codex` it
   launches `codex` with the same prompt text. `--context PATH` (repeatable)
   passes existing documents, inside or outside the repository, to the prompt.
6. The initial prompt makes the agent ask, one question at a time, for what the
   project is, its objectives, its requirements and hard rules, and where
   existing instructions or documents live; read every named document; and then
   write a proposal under `.workspace/work/project-setup/proposal/` containing
   the proposed `AGENTS.md`, each further instruction, configuration or
   documentation file, and the proposed project and agent structure with the
   reason for each item. Before approval, no file outside that folder is written.
7. On Claude Code, the proposal is published as a private artifact and the agent
   gives the link. On Codex, the same page is written to
   `.workspace/work/project-setup/proposal.html` and opened in the browser
   (`xdg-open` / `open`). A requested change revises the proposal files and
   republishes or rewrites the page; the agent reports what changed.
8. After Stefan approves in the chat, the agent writes each proposed file to its
   target path byte for byte (a diff between proposal and target is empty),
   commits, and writes a transition file recording the approval.
9. One implementation: the mechanical layout step lives in one script that both
   `agent-init` and `/setup:project` call; `/setup:project` keeps working in
   Claude, and Codex gains the same step as a prompt.
10. Real runs, not structure checks: one `claude -p` and one `codex exec` run of
    the proposal stage, each given canned answers and one `--context` file, end
    with a complete proposal folder and no `AGENTS.md` written.

## Verification

| Criterion | Check | Evidence | Failure looks like |
|---|---|---|---|
| 1 | `tests/test_agent_init.sh::help_and_path` on Linux; same test over `ssh mac` | test output for both machines in the PR | command not found, or `--help` non-zero or missing a flag |
| 2 | `tests/test_agent_init.sh::empty_dir_layout` | file list and `autoMemoryDirectory` value | a missing directory, a relative path, a `CLAUDE.md` |
| 3 | `tests/test_agent_init.sh::idempotent_and_preserving` (hash every file before and after the second run; seed a repo with its own `AGENTS.md`) | before/after hash lists | any hash differs |
| 4 | `tests/test_agent_init.sh::update_checkouts` with a clean, a dirty and a diverged fixture clone | printed status per fixture, fixture shas before/after | a dirty or diverged fixture moved, or a clean one did not |
| 5 | `tests/test_agent_init.sh::launch_args` with stub `claude` and `codex` on `PATH` recording argv | recorded argv for default, `--codex`, `--context` twice | wrong binary, missing prompt text, a context path dropped |
| 6, 10 | `tests/functional/proposal_stage.sh claude` and `... codex` (real runs, canned answers) | proposal folder listing and `git status` after each run | proposal incomplete, or a file written outside the proposal folder |
| 7 | manual run on each host, link or opened page recorded | artifact link (Claude), screenshot of `proposal.html` (Codex) | no page, or a page missing a proposed file |
| 8 | `tests/functional/apply_stage.sh` (approval given as the next canned answer) | `diff -r` proposal vs targets, commit sha, transition file path | a non-empty diff or no commit |
| 9 | `grep` for the layout logic in `setup/commands/project.md` returns only the script call; `/setup:project` run in a scratch dir | grep output, scratch-dir file list | duplicated logic, or `/setup:project` output differs from `agent-init --no-launch` |

## In scope

- `agent-init` (shell), installed onto `PATH` by the toolkit's `install.sh`.
- Extracting `/setup:project` Phase 3 (the layout) into a script shared by both.
- The initial prompt, used for both hosts.
- A Codex prompt mirror for the setup step.
- The proposal folder format and its rendering as one HTML page for both hosts.
- Proposing, inside the setup, whether to create a private GitHub repository and
  wire it as `origin`; doing it only after approval.

## Out of scope

- Creating the tmux session or a sesh preset for the new project (deferred;
  see Open questions).
- Secret storage: the 1Password work is a separate spec; `agent-init` creates no
  `.env`.
- Python, Node or other language scaffolding beyond what `/setup:project`
  Phase 5 already offers.
- Changing `/setup:user` or user-level configuration beyond `install.sh` adding
  `agent-init` to `PATH`.

## Constraints

- Runs on Linux and macOS; bash 3.2 compatible (no associative arrays).
- Idempotent, and never overwrites an existing project file without approval.
- Public repositories: no client names, paths or data in the toolkit, the
  prompt, or the tests.
- No `CLAUDE.md` is ever created (AGENTS.md interop rule).
- Codex is launched without changing `~/.codex` configuration.
- The functional runs use the subscription hosts, no API keys.

## Environment / prior art

- `~/agents/coding/plugins/setup/commands/project.md`: interview-driven
  `/setup:project` (detect, interview, layout, `AGENTS.md`, Python, roborev).
- `~/agents/coding/coding-agent-toolkit/install.sh`: per-machine installer that
  enables the core plugins at user level and links the Codex prompt mirror.
- `~/agents/coding/coding-agent-toolkit/codex/prompts/`: Codex mirrors of the
  workflow steps; no setup prompt yet.
- `~/dotfiles/bin/tmux-project-layout.sh` and `~/.config/sesh/sesh.toml`: the
  tmux layout and session presets.
- The `claude-artifacts` MCP server publishes private pages from Claude Code.
- GitHub Project "Agent toolkit" (#2) on `stefan-jansen`.

## Existing surface (must not break)

- `/setup:project` and `/setup:user` in Claude Code.
- `install.sh` re-runs on both machines without changing settings it already set.
- Existing projects: running `agent-init` in one changes nothing it did not
  propose and Stefan did not approve.

## Open questions

- tmux: should `agent-init` also open the agent in a tmux session named after the
  project and add a sesh preset? Default: no, it launches in the current
  terminal. Owner: Stefan; deferred, does not block planning.
- Repository for the milestone: `coding-agent-toolkit` holds `agent-init`, the
  prompt and the tests; the layout script stays in the `setup` plugin in
  `coding-agent-plugins`, which needs one issue there. Decompose follows this
  split; both go on the "Agent toolkit" Project.
