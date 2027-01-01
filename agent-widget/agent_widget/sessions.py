#!/usr/bin/env python3
"""Which Claude Code and Codex sessions in tmux wait for you, and showing one of them.

    sessions.py waiting [--json] [--host H]   sessions that ask something, and the finished ones
    sessions.py jump PANE_ID [--host H]       show that pane in the terminal attached last

It reads files the agents write and never the screen, and calls no model:
- ~/.claude/sessions/<pid>.json names the tmux pane and status of each running Claude Code; what
  the session asks comes from the end of its transcript in ~/.claude/projects.
- A Codex pane is matched to its thread in ~/.codex/state_5.sqlite, by the id it was resumed with
  or else by folder, and read from that thread's rollout file.

A report asks something when its "Next actions" section holds an item, or, without that section,
when it closes on a question. A session at work again on a timer still waits while you have not
typed since it asked.

--host names another machine as ssh knows it. This file is sent to that machine's python3, so
nothing is installed there; it runs on Python 3.9, the version macOS ships. `jump` keeps one local
terminal window per host, attached to that machine's tmux.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

MAC = sys.platform == "darwin"
MAC_WEZTERM = "com.github.wez.wezterm"
SESSIONS = Path.home() / ".claude" / "sessions"
RESUMED = re.compile(r"\bresume\b.*?\b([0-9a-f]{8}-[0-9a-f-]{27})\b")
PANE_FORMAT = "\t".join(
    [
        "#{pane_id}",
        "#{session_name}",
        "#{window_index}",
        "#{window_name}",
        "#{pane_index}",
        "#{pane_current_path}",
        "#{pane_current_command}",
        "#{pane_pid}",
        "#{pane_title}",
    ]
)


def config() -> dict:
    """~/.config/agent-widget/config.json over the defaults; see the README for the keys."""
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    path = Path(base) / "agent-widget" / "config.json"
    settings = {"hosts": [], "terminal": ["x-terminal-emulator", "-e"], "terminal_app": ""}
    if shutil.which("wezterm"):
        settings["terminal"] = ["wezterm", "start", "--class", "{app}", "--"]
        settings["terminal_app"] = MAC_WEZTERM if MAC else "org.wezfurlong.wezterm"
    elif MAC:
        settings.update(terminal=[], terminal_app="com.apple.Terminal")
    if path.exists():
        try:
            settings.update(json.loads(path.read_text()))
        except ValueError as error:
            raise RuntimeError(f"{path}: {error}") from None
    return settings


def tmux(*args: str) -> str:
    return subprocess.run(["tmux", *args], check=True, capture_output=True, text=True).stdout


def panes() -> dict[str, dict]:
    out = {}
    for line in tmux("list-panes", "-a", "-F", PANE_FORMAT).splitlines():
        pid, sess, win, wname, idx, path, cmd, ppid, title = line.split("\t", 8)
        out[pid] = dict(
            target=f"{sess}:{win}.{idx}",
            session=sess,
            window=int(win),
            window_name=wname,
            pane=int(idx),
            path=path,
            command=cmd,
            pane_pid=ppid,
            title=title,
        )
    return out


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def claude_sessions() -> dict[str, dict]:
    """Live Claude sessions keyed by tmux pane id (%N)."""
    out = {}
    for f in SESSIONS.glob("*.json"):
        try:
            d = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        pid, where = d.get("pid"), d.get("tmux") or ""
        if not pid or "%" not in where or not alive(pid):
            continue
        out["%" + where.rsplit("%", 1)[1]] = d
    return out


def processes() -> dict[str, dict]:
    """Every process by pid, read with ps because macOS has no /proc."""
    out, env = {}, dict(os.environ, LC_ALL="C")
    listing = subprocess.run(
        ["ps", "-axo", "pid=,ppid=,lstart=,args="],
        check=True,
        capture_output=True,
        text=True,
        errors="replace",
        env=env,
    ).stdout
    for line in listing.splitlines():
        pid, ppid, *start, argv = line.split(None, 7)
        out[pid] = dict(pid=int(pid), ppid=ppid, start=" ".join(start), args=argv)
    return out


def codex_process(pane_pid: str, procs: dict[str, dict]) -> dict | None:
    """The native codex process under a pane, through any shell or node wrapper."""
    below = {}
    for pid, p in procs.items():
        below.setdefault(p["ppid"], []).append(pid)
    queue = [pane_pid]
    while queue:
        pid = queue.pop(0)
        if pid in procs and procs[pid]["args"].split()[0].rsplit("/", 1)[-1] == "codex":
            return procs[pid]
        queue += below.get(pid, [])
    return None


def codex_running_id(process: dict) -> str | None:
    """The thread a running Codex was resumed with (codex resume <id>), if any."""
    found = RESUMED.search(process["args"])
    return found.group(1) if found else None


def process_start(process: dict) -> float:
    return time.mktime(time.strptime(process["start"], "%a %b %d %H:%M:%S %Y"))


def codex_thread(pane: dict, procs: dict[str, dict]) -> str | None:
    process = codex_process(pane["pane_pid"], procs)
    if process is None:
        return None
    return codex_running_id(process) or codex_thread_by_folder(pane["path"], process_start(process))


def codex_thread_by_folder(cwd: str, started: float) -> str | None:
    """Best guess: the newest interactive thread in this folder since the process began."""
    db = Path.home() / ".codex" / "state_5.sqlite"
    if not db.exists():
        return None
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        row = con.execute(
            "select id from threads where cwd=? and source in ('cli','vscode')"
            " and archived=0 and updated_at>=?"
            " order by updated_at desc limit 1",
            (cwd, int(started)),
        ).fetchone()
    return row[0] if row else None


NEXT_ACTIONS = re.compile(r"^[\W\d_]*next actions?\b(?: for \w+)?[\W_]*(.*)$", re.I)
NOTHING = re.compile(
    r"^(none|nothing|no (next )?actions?)\b|\b(nothing|none)( \w+)? (needs|is needed|needed|for)\b"
    r"|\bno (user |further )?(action|decision|input|approval) (is )?(needed|required)\b",
    re.I,
)
ITEM = re.compile(r"^(?:[-*•]|\d+[.)])\s+(.*)$")
REQUEST = re.compile(
    r"\?$|\b(tell me|let me know|say so|your (decision|call|approval|ok|answer|go-ahead)|needs? you"
    r"|waiting (for|on) you|without (an|your) answer|please (confirm|run|check|approve|choose))\b",
    re.I,
)
TAIL_BYTES = 256 * 1024
TAIL_MAX = 16 * 1024 * 1024
ASK_CHARS = 220


def plain(text: str) -> str:
    """Markdown to one line of text."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return re.sub(r"\s+", " ", re.sub(r"\*\*|__|`|^#+\s*", "", text)).strip()


def shorten(text: str, limit: int = ASK_CHARS) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = max(cut.rfind(". "), cut.rfind("? "))
    return cut[: end + 1] if end > limit // 3 else cut.rsplit(" ", 1)[0] + "…"


def sentences_of(text: str) -> list[str]:
    return re.split(r"(?<=[.?!])\s+", text)


def without_denials(text: str) -> str:
    return " ".join(s for s in sentences_of(text) if not NOTHING.search(s))


def asks(report: str) -> list[str]:
    """What a finished report asks of you, one entry per item; empty when it asks nothing."""
    lines = report.strip().splitlines()
    heading = next((i for i in range(len(lines) - 1, -1, -1) if NEXT_ACTIONS.match(lines[i])), None)
    if heading is None:
        paragraphs = [plain(p) for p in re.split(r"\n\s*\n", report) if p.strip()][-2:]
        if not paragraphs or NOTHING.search(paragraphs[-1]):
            return []
        return [
            s
            for p in paragraphs
            for s in sentences_of(p)
            if REQUEST.search(s) and not s.endswith(":")
        ]
    inline = NEXT_ACTIONS.match(lines[heading]).group(1).strip()
    items, loose = [], [inline] if inline else []
    for i in range(heading + 1, len(lines)):
        line = lines[i]
        if found := ITEM.match(line):  # nested bullets are indented and stay with their item
            items.append(found.group(1))
        elif line.strip() and items:
            if not lines[i - 1].strip() and not line[0].isspace():
                items.append(line)
            else:
                items[-1] += " " + ITEM.sub(r"\1", line.strip())
        elif line.strip():
            loose.append(line.strip())
    opening = plain(" ".join(loose))
    entries = [e for e in map(plain, items or loose) if not e.endswith(":")] or [opening]
    denied = NOTHING.search(opening)  # then what follows is usually another agent's work
    return [
        rest
        for e in entries
        if (rest := without_denials(e))
        and (REQUEST.search(rest) or not (denied or NOTHING.search(sentences_of(e)[0])))
    ]


def tail_entries(path: Path, wanted) -> list[dict]:
    """The last entries of a JSONL file, reading further back until one satisfies `wanted`."""
    size, take = path.stat().st_size, TAIL_BYTES
    while True:
        with path.open("rb") as fh:
            fh.seek(max(0, size - take))
            lines = fh.read().split(b"\n")
        entries = []
        for line in lines if take >= size else lines[1:]:
            try:
                entries.append(json.loads(line))
            except ValueError:
                continue  # the line being written now
        if take >= min(size, TAIL_MAX) or any(map(wanted, entries)):
            return entries
        take *= 4


def epoch(stamp: str) -> float:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()


def claude_text(entry: dict) -> str:
    content = entry["message"]["content"]
    return (
        content
        if isinstance(content, str)
        else "\n".join(c["text"] for c in content if c.get("type") == "text")
    )


def ended_turn(entry: dict) -> bool:
    """The assistant's closing message of a turn, or the error that ended it."""
    return (
        entry.get("type") == "assistant"
        and not entry.get("isSidechain")
        and (
            entry["message"].get("stop_reason") == "end_turn"
            or bool(entry.get("isApiErrorMessage"))
        )
        and bool(claude_text(entry).strip())
    )


def pending_question(entries: list[dict]) -> str | None:
    """What an open Claude dialog is about, from the tool call that has no result yet."""
    calls, done = {}, set()
    for e in entries:
        content = (
            e.get("message", {}).get("content") if e.get("type") in ("assistant", "user") else None
        )
        for c in content if isinstance(content, list) else []:
            if c.get("type") == "tool_use" and not e.get("isSidechain"):
                calls[c["id"]] = c
            elif c.get("type") == "tool_result":
                done.add(c["tool_use_id"])
    call = next((c for i, c in reversed(calls.items()) if i not in done), None)
    if call is None:
        return None
    if call["name"] == "AskUserQuestion":
        return " / ".join(q["question"] for q in call["input"]["questions"])
    if call["name"] == "ExitPlanMode":
        return "Approve or change the plan"
    about = (
        call["input"].get("description")
        or call["input"].get("file_path")
        or call["input"].get("command")
        or ""
    )
    return f"Permission for {call['name']}: {plain(str(about))}".rstrip(": ")


def transcript(session: dict) -> Path | None:
    root = Path.home() / ".claude" / "projects"
    direct = root / re.sub(r"[^A-Za-z0-9]", "-", session["cwd"]) / f"{session['sessionId']}.jsonl"
    return direct if direct.exists() else next(root.glob(f"*/{session['sessionId']}.jsonl"), None)


def claude_state(session: dict) -> dict | None:
    """What it waits for: kind dialog, question, error or finished; None while it works."""
    path = transcript(session)
    entries = tail_entries(path, ended_turn) if path else []
    if session.get("status") == "waiting":
        what = (
            pending_question(entries)
            or f"Unanswered prompt: {session.get('waitingFor') or 'dialog open'}"
        )
        return dict(
            kind="dialog", items=[plain(what)], since=session["statusUpdatedAt"] / 1000, detail=what
        )
    last = next((e for e in reversed(entries) if ended_turn(e)), None)
    if last is None:
        return None
    since, text = epoch(last["timestamp"]), claude_text(last)
    if session.get("promptedAt", 0) / 1000 > since:
        return None  # you have typed since
    if last.get("isApiErrorMessage"):
        return (
            None
            if session.get("status") == "busy"
            else dict(
                kind="error",
                items=[f"Stopped on an error: {plain(text)}"],
                since=since,
                detail=text,
            )
        )
    return report_state(text, since, session.get("status") == "busy")


def report_state(text: str, since: float, busy: bool) -> dict | None:
    items = asks(text)
    if not items and busy:
        return None
    return dict(
        kind="question" if items else "finished",
        items=items or [shorten(plain(text))],
        since=since,
        detail=text,
    )


def codex_finished(entry: dict) -> bool:
    return (
        entry.get("type") == "event_msg" and entry.get("payload", {}).get("type") == "task_complete"
    )


def codex_threads(ids: list[str]) -> dict[str, dict]:
    db = Path.home() / ".codex" / "state_5.sqlite"
    if not ids or not db.exists():
        return {}
    with sqlite3.connect(f"file:{db}?mode=ro", uri=True) as con:
        rows = con.execute(
            f"select id, rollout_path, title from threads where id in ({','.join('?' * len(ids))})",
            ids,
        )
        return {i: dict(path=Path(path), title=title) for i, path, title in rows}


def codex_state(title: str, rollout: Path | None) -> dict | None:
    entries = tail_entries(rollout, codex_finished) if rollout and rollout.exists() else []
    if "Action Required" in title:
        since = epoch(entries[-1]["timestamp"]) if entries else time.time()
        return dict(
            kind="dialog", items=["Approval or question open in Codex"], since=since, detail=title
        )
    turns = [
        e
        for e in entries
        if codex_finished(e)
        or (e.get("type") == "event_msg" and e.get("payload", {}).get("type") == "task_started")
    ]
    if (
        not turns
        or not codex_finished(turns[-1])
        or not turns[-1]["payload"].get("last_agent_message")
    ):
        return None
    return report_state(
        turns[-1]["payload"]["last_agent_message"], epoch(turns[-1]["timestamp"]), False
    )


def waiting_sessions() -> list[dict]:
    """Every agent pane that waits, longest first. `key` changes with what the session asks."""
    live, here = claude_sessions(), panes()
    codex = {pane: p for pane, p in here.items() if p["command"].startswith("codex")}
    procs = processes() if codex else {}
    ids = {pane: tid for pane, p in codex.items() if (tid := codex_thread(p, procs))}
    threads, rows = codex_threads(list(ids.values())), []
    for pane, p in here.items():
        if session := live.get(pane):
            program, name, state = "claude", session.get("name") or "", claude_state(session)
            identity, prompted = session["sessionId"], session.get("promptedAt", 0) / 1000
        elif pane in codex:
            thread = threads.get(ids.get(pane, ""), {})
            title = p["title"]
            program, name = "codex", thread.get("title") or title
            state = codex_state(title, thread.get("path"))
            identity, prompted = ids.get(pane, pane), 0
        else:
            continue
        if state is None:
            continue
        asked = state["items"][0].lower()
        rows.append(
            dict(
                pane=pane,
                target=p["target"],
                session=p["session"],
                program=program,
                name=plain(name),
                kind=state["kind"],
                ask=shorten(state["items"][0]),
                more=len(state["items"]) - 1,
                items=state["items"],
                since=state["since"],
                prompted=prompted,
                key=f"{identity}:{hashlib.sha256(asked.encode()).hexdigest()[:16]}",
            )
        )
    return sorted(rows, key=lambda r: r["since"])


SSH = [
    "ssh",
    "-o",
    "BatchMode=yes",
    "-o",
    "ConnectTimeout=5",
    "-o",
    "ServerAliveInterval=5",
    "-o",
    "ControlMaster=auto",
    "-o",
    "ControlPersist=10m",
    "-o",
    "ControlPath=~/.ssh/agent-widget-%C",
]
REMOTE_PATH = 'PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"'
WINDOW_APP = "agent-widget."  # and the host: app id of the window that shows its sessions
VIEWER = "@agent_widget_viewer"  # tmux option on the other machine: the client of our window there


def on_host(host: str, *args: str) -> str:
    """Run this file on another machine; RuntimeError with its message when that fails."""
    command = f"{REMOTE_PATH} python3 - {shlex.join(args)}"
    done = subprocess.run(
        [*SSH, host, command], input=Path(__file__).read_text(), capture_output=True, text=True
    )
    if done.returncode:
        raise RuntimeError(
            (done.stderr.strip().splitlines() or [f"ssh exit {done.returncode}"])[-1]
        )
    return done.stdout


def waiting(args: argparse.Namespace) -> int:
    try:
        rows = (
            json.loads(on_host(args.host, "waiting", "--json")) if args.host else waiting_sessions()
        )
    except RuntimeError as error:
        print(f"{args.host}: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(rows))
        return 0
    for r in (r for r in rows if r["kind"] != "finished"):
        hours = (time.time() - r["since"]) / 3600
        more = f" (+{r['more']} more)" if r["more"] else ""
        print(f"{hours:6.1f}h  {r['target']:<20} {r['name'][:48]}\n         {r['ask']}{more}")
    print(f"{sum(r['kind'] == 'finished' for r in rows)} finished and ask nothing")
    return 0


def focus(app: str) -> str:
    """Raise the app's last used window; return what went wrong, empty when it worked.

    Wayland lets only the shell raise another program's window, hence gnome-extension/.
    """
    if not app:
        return "no terminal_app is configured"
    if MAC:
        return focus_mac(app)
    call = ["gdbus", "call", "--session", "--dest", "org.gnome.Shell"]
    call += ["--object-path", "/io/github/stefanjansen/AgentWidgetFocus"]
    call += ["--method", "io.github.stefanjansen.AgentWidgetFocus.Focus", app]
    try:
        done = subprocess.run(call, capture_output=True, text=True)
    except FileNotFoundError:
        return "gdbus is not installed"
    return "" if "true" in done.stdout else done.stderr.strip() or f"no window of {app}"


# The last argument is a bundle id; the ones before it are process ids to try, or, after "not",
# to leave out. macOS lets a program activate another one without a permission.
ACTIVATE = """
ObjC.import("AppKit");
function run(argv) {
  const pids = argv.slice(0, -1).filter((a) => a !== "not").map(Number);
  const apps = argv[0] === "not"
    ? $.NSRunningApplication.runningApplicationsWithBundleIdentifier(argv[argv.length - 1]).js
        .filter((a) => !pids.includes(a.processIdentifier))
    : pids.map((p) => $.NSRunningApplication.runningApplicationWithProcessIdentifier(p))
        .filter((a) => !a.isNil());
  return apps.some((a) => a.activateWithOptions($.NSApplicationActivateAllWindows));
}
"""


def focus_mac(app: str) -> str:
    """Another machine's window is a process of its own, known by the app id among its arguments."""
    ours = {p: v["args"] for p, v in processes().items() if WINDOW_APP in v["args"]}
    if app.startswith(WINDOW_APP):
        found = [pid for pid, args in ours.items() if app in args.split()]
        if not found:
            return f"no window of {app}"
        chosen = [*found, app]
    else:
        chosen = ["not", *ours, app]
    call = ["osascript", "-l", "JavaScript", "-e", ACTIVATE, *chosen]
    done = subprocess.run(call, capture_output=True, text=True)
    return "" if "true" in done.stdout else done.stderr.strip() or f"no window of {app}"


def raise_terminal(app: str, seconds: float = 0) -> None:
    """Raise it, waiting up to `seconds` for a window that is just opening."""
    deadline = time.time() + seconds
    while (problem := focus(app)) and time.time() < deadline:
        time.sleep(0.2)
    if problem:
        print(
            f"the pane is shown, but the terminal window was not raised: {problem}", file=sys.stderr
        )


def open_terminal(app: str, command: list[str]) -> None:
    terminal = config()["terminal"]
    if not terminal:
        raise RuntimeError("no terminal is configured to open a window with; see the README")
    if MAC:  # started through a link outside its bundle, a program cannot be activated later
        terminal = [os.path.realpath(shutil.which(terminal[0]) or terminal[0]), *terminal[1:]]
    subprocess.Popen(
        [word.replace("{app}", app) for word in terminal] + command,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )


def show(pane: str) -> bool:
    """Select the pane in its session; False when it is gone."""
    if pane not in tmux("list-panes", "-a", "-F", "#{pane_id}").split():
        print(f"pane {pane} is gone", file=sys.stderr)
        return False
    tmux("select-window", "-t", pane)
    tmux("select-pane", "-t", pane)
    return True


def view(args: argparse.Namespace) -> int:
    """On the other machine: show the pane in our window; print whether that window is attached."""
    if not show(args.pane):
        return 1
    viewer = tmux("show-options", "-gqv", VIEWER).strip()
    attached = viewer in tmux("list-clients", "-F", "#{client_name}").split()
    if attached:
        tmux("switch-client", "-c", viewer, "-t", args.pane)
    print("attached" if attached else "not attached")
    return 0


def window_app(host: str) -> str:
    """The app id of the host's window; the terminal's own when it cannot be given one.

    GNOME finds a window by app id only when a desktop entry has that name.
    """
    settings = config()
    if "{app}" not in " ".join(settings["terminal"]):
        return settings["terminal_app"]
    name = WINDOW_APP + re.sub(r"[^A-Za-z0-9]", "-", host)
    if MAC:
        return name
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    entry = data / "applications" / f"{name}.desktop"
    if not entry.exists():
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(
            f"[Desktop Entry]\nType=Application\nName=Agent sessions on {host}\n"
            f"Exec={settings['terminal'][0]}\nIcon=utilities-terminal\nNoDisplay=true\n"
            f"StartupWMClass={name}\n"
        )
    return name


def jump_on_host(host: str, pane: str) -> int:
    try:
        attached = on_host(host, "view", pane).strip() == "attached"
    except RuntimeError as error:
        print(f"{host}: {error}", file=sys.stderr)
        return 1
    app = window_app(host)
    if not attached:
        remote = f"export {REMOTE_PATH}; tmux set-option -g {VIEWER} $(tty); "
        remote += f"exec tmux attach -t {shlex.quote(pane)}"
        open_terminal(app, [*SSH, "-t", host, remote])
    raise_terminal(app, seconds=0 if attached else 8)
    return 0


def viewer_name() -> str:
    """The name of the client used last, or "" when no terminal shows tmux.

    A client stopped with Ctrl+Z shows nothing but keeps its name. When its terminal attached
    again, tmux takes the name for the stopped one, so that one has to end.
    """
    form = "#{client_activity}\t#{client_pid}\t#{client_flags}\t#{client_name}"
    found = [line.split("\t", 3) for line in tmux("list-clients", "-F", form).splitlines()]
    visible = [c for c in found if "suspended" not in c[2].split(",")]
    if not visible:
        return ""
    name = max(visible, key=lambda c: int(c[0]))[3]
    # Asked by name, because tmux 3.8 leaves stopped clients out of its list.
    asked = "display-message", "-p", "-c", name, "#{client_pid}\t#{client_flags}"
    deadline = time.time() + 2
    while time.time() < deadline:
        pid, _, flags = tmux(*asked).strip().partition("\t")
        if "suspended" not in flags.split(","):
            break
        with contextlib.suppress(ProcessLookupError):
            os.kill(int(pid), signal.SIGKILL)
        time.sleep(0.02)
    return name


def jump(args: argparse.Namespace) -> int:
    if args.host:
        return jump_on_host(args.host, args.pane)
    if not show(args.pane):
        return 1
    app = config()["terminal_app"]
    if client := viewer_name():
        tmux("switch-client", "-c", client, "-t", args.pane)
        raise_terminal(app)
    else:
        open_terminal(app, ["tmux", "attach", "-t", args.pane])
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(required=True)
    w = sub.add_parser("waiting", help="sessions that need you, longest wait first")
    w.add_argument("--json", action="store_true")
    w.add_argument("--host", help="another machine, as ssh knows it")
    w.set_defaults(func=waiting)
    j = sub.add_parser("jump", help="show a pane in the terminal attached last")
    j.add_argument("pane")
    j.add_argument("--host", help="the machine the pane is on, as ssh knows it")
    j.set_defaults(func=jump)
    v = sub.add_parser("view", help="used by jump --host, on the other machine")
    v.add_argument("pane")
    v.set_defaults(func=view)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except RuntimeError as error:  # an unreadable config file
        print(error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
