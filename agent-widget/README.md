# agent-widget

A small always-on-top window that lists the Claude Code and Codex sessions in tmux that wait for
you, with the question each one asks. Click a row to show that session in your terminal.

![Three waiting sessions, one of them blocked on a permission prompt](screenshot.png)

- **Blocked** sessions come first, in orange: an open permission prompt, a question dialog, or an
  error that stopped the session. Then come questions, longest wait first.
- Sessions that finished and ask nothing, and questions older than a day, are folded away.
- Opening a row dismisses it. The x dismisses it without opening. It returns when the session asks
  something new.
- Sessions on other machines are one click away: each machine you name in the settings has a line
  "Show sessions on ..." at the bottom. The choice is remembered, and a machine is asked only while
  it is switched on.

It reads the files the agents already write. It calls no model and sends nothing anywhere, apart
from the ssh connections to machines you name.

## Requirements

- tmux, with the agents running inside it.
- Linux: the system Python 3.10 or later with GTK 3, `sudo apt install python3-gi gir1.2-gtk-3.0`.
  Tested on Ubuntu with GNOME 50 on Wayland and WezTerm.
- macOS: [uv](https://docs.astral.sh/uv/), which fetches PyObjC and Python. Tested on macOS 27 with
  WezTerm.
- Other machines can be Linux or macOS. They need tmux, Python 3.9 or later, and ssh access with a
  key. Nothing is installed there.

## Start it

From the repository root:

```bash
agent-widget/install.sh       # start at login; Linux also gets an app-grid entry
python3 agent-widget          # Linux, without installing anything
```

On macOS the install also starts it, and prints the command that starts it again after you quit.

Drag the window anywhere; it remembers the place. `install.sh --uninstall` reverses the install.

Without a window, `python3 agent-widget/agent_widget/sessions.py waiting` prints the same list.

## Raising the terminal

A click always switches tmux to the session, and on macOS it raises the terminal too. On Wayland, only the desktop shell may also bring the
terminal window to the front, so that part needs a small GNOME extension:

```bash
agent-widget/install.sh --extension
```

Log out and in, then run the `gnome-extensions enable` command it prints. Once enabled, any program
in your desktop session can ask it to raise a window. For a GNOME version other than 50, add yours to
`shell-version` in `gnome-extension/metadata.json`.

## Settings

`~/.config/agent-widget/config.json`, read when the widget starts. Every key is optional.

```json
{
  "hosts": ["laptop"],
  "terminal": ["wezterm", "start", "--class", "{app}", "--"],
  "terminal_app": "org.wezfurlong.wezterm"
}
```

| Key | Meaning | Default |
|---|---|---|
| `hosts` | Other machines you can switch on, as ssh knows them | none |
| `terminal` | The command that opens a terminal; the program to run is appended. `{app}` becomes the app id of the new window, which lets the widget find a remote machine's window again | WezTerm if installed, else `x-terminal-emulator -e` on Linux and none on macOS |
| `terminal_app` | The app id of your terminal; on macOS its bundle id, such as `com.googlecode.iterm2` | WezTerm's if installed, else none on Linux and Terminal's on macOS |

On macOS, sessions on another machine open only when `terminal` is set or WezTerm is installed.

A remote machine is asked every 15 seconds, this one every 5. When a machine has not answered for a
minute, its rows go and a line says so.

## Better questions in the list

The widget looks for a "Next actions" section at the end of a session's last report and shows its
first item. Without one, it lists the session only if the report closes on a question. This line in
your `AGENTS.md` makes every report end that way:

    End every report with a "Next actions" section that lists only what needs me: a decision, an
    approval, or a fact only I have. When nothing does, say so in one line.

## Limits

- It depends on files that Claude Code and Codex do not document (tested with Claude Code 2.1 and
  Codex 0.179), so an update of either can break it.
- A Codex session started without `resume <id>` is matched by folder. Two of them in one folder can
  show the same thread.
- Outside tmux, sessions are not listed.

## Tests

```bash
cd agent-widget && python3 -m pytest
```

On Linux they need `python3-pytest`, tmux and Xvfb, and open their windows on a private X display.
On macOS the window shows briefly:

```bash
uv run --no-project --with pytest --with pyobjc-framework-Quartz python -m pytest
```
