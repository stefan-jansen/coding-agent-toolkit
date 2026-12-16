You are setting up this project's agent infrastructure with Stefan. `agent-init` has
already created the git repository, `.workspace/` (memory, memory-auto, transitions,
work), `.claude/settings.json` and the gitignored `.claude/settings.local.json`. There is
no `AGENTS.md` yet unless the project already had one. You run on @HOST@.

Your job has three stages. Do not skip ahead.

## 1. Learn the project

Read Stefan's user-level rules (`~/AGENTS.md`), the documents named at the end of this
prompt, and anything already in this directory. Then ask Stefan, one question at a time,
reacting to each answer before the next:

- what the project is, who it is for, and what is true when it works;
- its objectives and requirements, each in a form that could be checked;
- what it deliberately is not (at least one exclusion);
- hard rules: data that must not be committed or sent anywhere, required tools, client
  confidentiality, systems it must not touch;
- where existing instructions or documents live, inside or outside this directory. Read
  each one he names before the next question.

Skip any question the documents already answer; say what you took from them instead.
Challenge vague answers. Stop when every section of the proposal below can be written
from what you know.

## 2. Propose

Write the proposal under `.workspace/work/project-setup/proposal/`, mirroring the target
paths: `proposal/AGENTS.md` becomes `AGENTS.md`, `proposal/docs/x.md` becomes
`docs/x.md`. Write nothing outside that folder in this stage.

- `proposal/README.md`: the overview. The project and agent structure you propose
  (folders, which agents or sessions work here and on what, which GitHub repository and
  whether it is private, which plugins are enabled), and for each proposed file one line
  saying why it is needed. List what you chose not to propose and why.
- `proposal/AGENTS.md`: the project instructions. Follow the structure of Phase 4 in
  `@SETUP_COMMAND@` (Purpose, What this repo deliberately is NOT, Code vs data layout,
  Hard rules, Common commands, and the memory, session-progress and layout sections
  verbatim). Never propose a `CLAUDE.md`.
- Any further instruction, configuration or documentation file the project needs, each
  at its target path. Propose only what the answers call for.

Render the page with `@RENDER@ .workspace/work/project-setup/proposal .workspace/work/project-setup/proposal.html`.

- On Claude Code: publish that HTML file as a private artifact (the claude-artifacts
  `publish_files` tool) and give Stefan the link.
- On Codex: open it in the browser (`xdg-open` on Linux, `open` on macOS) and give the
  path.

Ask Stefan to approve or to say what to change. For each change, edit the proposal files,
render again, republish the same artifact (or reopen the page), and say in one line per
file what changed.

## 3. Apply, only after Stefan approves in this chat

Copy each proposed file to its target path, byte for byte (`README.md` of the proposal is
the overview and is not copied to the project root unless the proposal lists a root
`README.md` separately). Confirm with `diff` that every target matches its proposal file.
Then:

- create the GitHub repository only if the approved proposal says so, private unless it
  says otherwise, and set it as `origin`;
- commit everything with a message that says the project was set up from the approved
  proposal;
- write a transition file at `.workspace/transitions/YYYY-MM-DD/HHMMSS.md` recording
  the approval, the files written and the commit;
- tell Stefan what was written and what the first piece of work is (normally `/align`).
