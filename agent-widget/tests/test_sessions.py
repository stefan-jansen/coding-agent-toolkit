"""Which sessions are listed, what they are said to need, and where a click leads.

Transcript entries carry the fields Claude Code 2.1 and Codex 0.179 write; their text is made up.
"""

import contextlib
import fcntl
import json
import os
import pathlib
import shutil
import subprocess
import termios
import threading
import time
import uuid

import pytest
from agent_widget import sessions as ap

T0 = 1_797_000_000.0


def stamp(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(T0 + seconds))


def said(text, at=0, stop="end_turn", **extra):
    return {
        "type": "assistant",
        "timestamp": stamp(at),
        **extra,
        "message": {"stop_reason": stop, "content": [{"type": "text", "text": text}]},
    }


def called(name, tool_input, at=0, call="t1"):
    return {
        "type": "assistant",
        "timestamp": stamp(at),
        "message": {
            "stop_reason": "tool_use",
            "content": [{"type": "tool_use", "id": call, "name": name, "input": tool_input}],
        },
    }


def answered(call="t1", at=0):
    return {
        "type": "user",
        "timestamp": stamp(at),
        "message": {"content": [{"type": "tool_result", "tool_use_id": call, "content": "ok"}]},
    }


@pytest.fixture
def state(tmp_path, monkeypatch):
    """claude_state() of a session with this transcript."""
    monkeypatch.setattr(ap.Path, "home", lambda: tmp_path)

    def run(entries, status="idle", **fields):
        folder = tmp_path / ".claude/projects/-work-x-y"
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "s1.jsonl").write_text("\n".join(map(json.dumps, entries)) + "\n")
        return ap.claude_state({"sessionId": "s1", "cwd": "/work/x.y", "status": status, **fields})

    return run


@pytest.mark.parametrize(
    "ending",
    [
        "**Next actions:** none for you.",
        "## Next actions\n\nNothing needs you now.",
        "Next actions: none for you. Sam reviews and merges.",
        "**Next actions:** none for you.\n\nFor the reviewer:\n- merge it\n- remove the branch",
        "**Next actions**\n- No user action required. Merge once the checks pass.",
        "All tests pass. Nothing new needs you.",
        "## Next actions\n- Nothing needed from you on this.",
        "## Next actions\n- No further approval is needed at present. It waits for the checks.",
    ],
)
def test_a_report_that_asks_nothing_is_not_listed(ending):
    """Most reports end this way; listing them would bury the real questions."""
    assert ap.asks(f"The run finished.\n\n{ending}") == []


@pytest.mark.parametrize(
    "ending, first, count",
    [
        (
            "## Next actions\n- **Rotate the key:** sign in and create one.\n- Merge #4.",
            "Rotate the key: sign in and create one.",
            2,
        ),
        (
            "**Next actions:** tell me if you want this change.",
            "tell me if you want this change.",
            1,
        ),
        (
            "## Next actions\nNothing new. Two decisions are open:\n1. **Pick a logo** "
            "(by Friday). Without an answer, I "
            "use the first.\n2. Decide on the drafts. Without an answer, they stay.",
            "Pick a logo (by Friday). Without an answer, I use the first.",
            2,
        ),
        (
            "**Next actions**\n- Nothing new for you. #12 still needs your answer by Monday.",
            "#12 still needs your answer by Monday.",
            1,
        ),
        (
            "## Next actions\n1. Pick a date:\n   - Monday\n   - Tuesday",
            "Pick a date: Monday Tuesday",
            1,
        ),
        ("Both dates are in the calendar.\n\nWhich date is right?", "Which date is right?", 1),
    ],
)
def test_the_first_request_is_the_description(ending, first, count):
    found = ap.asks(f"The run finished.\n\n{ending}")
    assert (found[0], len(found)) == (first, count)


def test_paragraph_after_a_list_is_its_own_entry():
    report = (
        "## Next actions\n"
        "1. Pick a date.\n"
        "2. Choose a room.\n\n"
        "   It needs a projector.\n\n"
        "Can I send the\ninvitation?"
    )
    assert ap.asks(report) == [
        "Pick a date.",
        "Choose a room. It needs a projector.",
        "Can I send the invitation?",
    ]


def test_an_idle_session_waits_since_its_report(state):
    got = state([said("Done.\n\nNext actions: approve the plan.", at=60)])
    assert (got["kind"], got["items"], got["since"]) == ("question", ["approve the plan."], T0 + 60)


def test_a_question_stays_listed_while_the_session_works_on_a_timer(state):
    """A session that wakes on a timer must not lose its open question each time."""
    entries = [
        said("Next actions: approve the plan.", at=60),
        called("Bash", {"command": "ls"}, at=90),
    ]
    assert state(entries, status="busy", promptedAt=T0 * 1000)["items"] == ["approve the plan."]


def test_typing_an_answer_clears_the_question(state):
    entries = [
        said("Next actions: approve the plan.", at=60),
        called("Bash", {"command": "ls"}, at=90),
    ]
    assert state(entries, status="busy", promptedAt=(T0 + 80) * 1000) is None


def test_text_before_a_tool_call_is_not_the_report(state):
    entries = [
        said("Next actions: approve the plan.", at=60),
        said("Should I look further?", at=90, stop="tool_use"),
    ]
    assert state(entries)["items"] == ["approve the plan."]


def test_an_open_dialog_shows_its_question(state):
    ask = {"questions": [{"question": "Which database?", "header": "DB", "options": []}]}
    entries = [
        called("Bash", {"command": "ls"}),
        answered(),
        called("AskUserQuestion", ask, call="t2"),
    ]
    got = state(entries, status="waiting", waitingFor="dialog open", statusUpdatedAt=T0 * 1000)
    assert (got["kind"], got["items"]) == ("dialog", ["Which database?"])


def test_a_permission_prompt_names_the_action(state):
    entries = [called("Bash", {"command": "rm x", "description": "Delete the scratch file"})]
    got = state(
        entries, status="waiting", waitingFor="permission prompt", statusUpdatedAt=T0 * 1000
    )
    assert got["items"] == ["Permission for Bash: Delete the scratch file"]


def test_a_session_stopped_by_an_api_error_is_listed(state):
    got = state([said("API Error: 529 overloaded", stop="stop_sequence", isApiErrorMessage=True)])
    assert got["kind"] == "error"


def test_the_report_is_found_behind_a_long_run_of_tool_output(state, monkeypatch):
    monkeypatch.setattr(ap, "TAIL_BYTES", 2000)
    noise = [called("Bash", {"command": "x" * 500}, at=90) for _ in range(40)]
    assert (
        state([said("Next actions: approve the plan.", at=60), *noise], status="busy")["kind"]
        == "question"
    )


def test_codex_lists_a_finished_turn_and_an_approval(tmp_path):
    rollout = tmp_path / "rollout.jsonl"
    event = {
        "timestamp": stamp(5),
        "type": "event_msg",
        "payload": {"type": "task_complete", "last_agent_message": "Next actions: merge #7."},
    }
    rollout.write_text(json.dumps(event) + "\n")
    assert ap.codex_state("Fix the docs | repo", rollout)["items"] == ["merge #7."]
    assert (
        ap.codex_state("[ ! ] Action Required | Fix the docs | repo", rollout)["kind"] == "dialog"
    )
    with rollout.open("a") as fh:
        fh.write(
            json.dumps(
                {"timestamp": stamp(9), "type": "event_msg", "payload": {"type": "task_started"}}
            )
            + "\n"
        )
    assert ap.codex_state("Fix the docs | repo", rollout) is None


def on_a_pty(command):
    """Shell text that runs the command as a terminal would; macOS has another `script`."""
    if ap.MAC:
        return f'script -qF /dev/null sh -c "{command}"'
    return f'script -qfc "{command}" /dev/null'


def test_jump_shows_the_pane_in_the_attached_terminal(monkeypatch):
    """A real tmux client is moved to a pane in another session's second window."""
    socket = f"agent-widget-{uuid.uuid4().hex[:8]}"

    def tmux(*args):
        return subprocess.run(
            ["tmux", "-L", socket, *args], check=True, capture_output=True, text=True
        ).stdout

    monkeypatch.setattr(ap, "tmux", tmux)
    monkeypatch.setattr(ap, "raise_terminal", lambda app: None)
    monkeypatch.setattr(ap, "config", lambda: {"terminal_app": ""})
    try:
        tmux("-f", "/dev/null", "new-session", "-d", "-s", "one", "cat")
        tmux("new-session", "-d", "-s", "two", "cat")
        target = tmux("new-window", "-d", "-P", "-F", "#{pane_id}", "-t", "two:", "cat").strip()
        client = subprocess.Popen(
            ["sh", "-c", on_a_pty(f"tmux -L {socket} attach -t one")],
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            env={"TERM": "xterm", "PATH": os.environ["PATH"]},
        )
        deadline = time.time() + 10
        while not tmux("list-clients") and time.time() < deadline:
            time.sleep(0.05)
        assert ap.main(["jump", target]) == 0
        assert tmux("list-clients", "-F", "#{pane_id}").strip() == target
        assert ap.main(["jump", "%999"]) == 1
    finally:
        subprocess.run(["tmux", "-L", socket, "kill-server"], capture_output=True)
        client.wait(5)


@pytest.mark.parametrize(
    "argv",
    [
        [
            "node /opt/homebrew/bin/codex resume {id}",
            "/opt/homebrew/lib/codex/bin/codex resume {id}",
        ],
        ["codex -m gpt-5 resume {id}"],
    ],
)
def test_a_codex_pane_is_matched_to_its_thread_from_the_process_list(argv):
    """Read from ps, since macOS has no /proc; Codex may sit below a shell and a node wrapper."""
    thread = "0199a213-81a3-7800-8aa1-bbab2a035a53"
    procs = {
        "10": dict(ppid="1", start="", args="-bash"),
        "99": dict(ppid="1", start="", args="codex resume other"),
    }
    for n, a in enumerate(argv):
        procs[str(11 + n)] = dict(ppid=str(10 + n), start="", args=a.format(id=thread))
    assert ap.codex_thread({"pane_pid": "10", "path": "/w"}, procs) == thread
    assert ap.codex_thread({"pane_pid": "1234", "path": "/w"}, procs) is None


def test_the_process_list_has_this_process():
    me = ap.processes()[str(os.getpid())]
    assert me["ppid"] == str(os.getppid())
    assert abs(time.mktime(time.strptime(me["start"], "%a %b %d %H:%M:%S %Y")) - time.time()) < 3600


@pytest.fixture
def other_machine(tmp_path, monkeypatch):
    """`ssh` runs its command here, on a private tmux server; `wezterm` runs its own on a pty."""
    folder = tmp_path / "bin"
    folder.mkdir()
    for name, body in {
        "ssh": 'for last; do :; done; exec sh -c "$last"',
        "wezterm": f'echo x >> {tmp_path}/windows; while [ "$1" != -- ]; do shift; done; shift; '
        "for last; do :; done; sleep 20 | " + on_a_pty("$last"),
        "gdbus": 'echo "(true,)"',
        "osascript": "echo true",
    }.items():
        (folder / name).write_text(f"#!/bin/sh\n{body}\n")
        (folder / name).chmod(0o755)
    monkeypatch.setattr(ap, "REMOTE_PATH", f'PATH="{folder}:$PATH"')
    monkeypatch.setenv("PATH", f"{folder}:{os.environ['PATH']}")
    monkeypatch.setenv("TERM", "xterm")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    # Not tmp_path: a tmux socket path must stay under 108 bytes.
    sockets = pathlib.Path(f"/tmp/ap-{uuid.uuid4().hex[:8]}")
    sockets.mkdir()
    monkeypatch.setenv("TMUX_TMPDIR", str(sockets))
    monkeypatch.delenv("TMUX", raising=False)
    yield tmp_path
    subprocess.run(["tmux", "kill-server"], capture_output=True)
    shutil.rmtree(sockets)


def test_jump_reaches_the_terminal_that_attached_again(monkeypatch):
    """Ctrl+Z leaves a stopped client under the terminal's name; it took the switch instead."""
    socket = f"agent-widget-{uuid.uuid4().hex[:8]}"
    form = "#{client_flags} #{pane_id}"

    def tmux(*args):
        return subprocess.run(
            ["tmux", "-L", socket, *args], check=True, capture_output=True, text=True
        ).stdout

    def until(done):
        deadline = time.time() + 10
        while not done():
            assert time.time() < deadline, tmux("list-clients", "-F", form)
            time.sleep(0.05)

    def visible():
        """tmux 3.8 leaves a stopped client out of the list, earlier ones list it as suspended."""
        clients = tmux("list-clients", "-F", form).splitlines()
        return [c for c in clients if "suspended" not in c]

    monkeypatch.setattr(ap, "tmux", tmux)
    monkeypatch.setattr(ap, "raise_terminal", lambda app: None)
    monkeypatch.setattr(ap, "config", lambda: {"terminal_app": ""})
    ours, theirs = os.openpty()
    shell = None
    try:
        tmux("-f", "/dev/null", "new-session", "-d", "-s", "one", "cat")
        target = tmux("new-session", "-d", "-P", "-F", "#{pane_id}", "-s", "two", "cat").strip()
        shell = subprocess.Popen(
            ["bash", "--norc", "-i"],
            stdin=theirs,
            stdout=theirs,
            stderr=theirs,
            start_new_session=True,
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0),
            env={"TERM": "xterm", "PATH": os.environ["PATH"]},
        )
        threading.Thread(target=drain, args=(ours,), daemon=True).start()
        attach = f"tmux -L {socket} attach -t one\n".encode()
        os.write(ours, attach)
        until(visible)
        tmux("suspend-client")
        until(lambda: not visible())
        os.write(ours, attach)
        until(visible)
        assert ap.main(["jump", target]) == 0
        assert [c.split()[-1] for c in visible()] == [target]
    finally:
        subprocess.run(["tmux", "-L", socket, "kill-server"], capture_output=True)
        if shell:
            shell.kill()
            shell.wait(5)


def drain(terminal):
    """Read what is drawn, so that the clients do not wait for a full terminal."""
    with contextlib.suppress(OSError):
        while os.read(terminal, 65536):
            pass


def test_jump_to_another_machine_opens_one_window_and_reuses_it(other_machine, capfd):
    first = subprocess.run(
        ["tmux", "-f", "/dev/null", "new-session", "-dP", "-F", "#{pane_id}", "-s", "one", "cat"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    second = ap.tmux("new-session", "-dP", "-F", "#{pane_id}", "-s", "two", "cat").strip()

    def shown():
        return ap.tmux("list-clients", "-F", "#{pane_id}").split()

    assert ap.main(["jump", first, "--host", "laptop"]) == 0
    deadline = time.time() + 10
    while shown() != [first] and time.time() < deadline:
        time.sleep(0.05)
    assert shown() == [first]
    assert ap.main(["jump", second, "--host", "laptop"]) == 0
    assert shown() == [second]
    assert (other_machine / "windows").read_text().count("x") == 1
    assert ap.main(["jump", "%999", "--host", "laptop"]) == 1
    assert "pane %999 is gone" in capfd.readouterr().err


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv fetches the old Python")
def test_the_reader_runs_on_the_oldest_supported_python(tmp_path):
    """It is piped to `python3 -` on another machine, which on macOS can be Apple's 3.9."""
    (tmp_path / "tmux").write_text("#!/bin/sh\n")
    (tmp_path / "tmux").chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "HOME": str(tmp_path)}
    env["UV_CACHE_DIR"] = os.environ.get("UV_CACHE_DIR") or str(pathlib.Path.home() / ".cache/uv")
    env["UV_PYTHON_INSTALL_DIR"] = subprocess.run(
        ["uv", "python", "dir"], check=True, capture_output=True, text=True
    ).stdout.strip()
    done = subprocess.run(
        ["uv", "run", "--no-project", "--python", "3.9", "python", "-", "waiting", "--json"],
        input=pathlib.Path(ap.__file__).read_text(),
        capture_output=True,
        text=True,
        env=env,
    )
    assert (done.returncode, done.stdout.strip()) == (0, "[]"), done.stderr


def test_a_terminal_without_an_app_placeholder_is_raised_as_itself(tmp_path, monkeypatch):
    """Otherwise the widget asks for a window that no terminal ever opened."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "data"))
    (tmp_path / "agent-widget").mkdir()
    file = tmp_path / "agent-widget/config.json"
    file.write_text(json.dumps({"terminal": ["ptyxis", "--"], "terminal_app": "org.gnome.Ptyxis"}))
    assert ap.window_app("laptop") == "org.gnome.Ptyxis"
    file.write_text(json.dumps({"terminal": ["wezterm", "start", "--class", "{app}", "--"]}))
    assert ap.window_app("laptop") == "agent-widget.laptop"
    if not ap.MAC:  # GNOME finds the window through it
        assert (tmp_path / "data/applications/agent-widget.laptop.desktop").exists()


def test_on_macos_the_terminal_starts_from_its_bundle(tmp_path, monkeypatch):
    """A WezTerm window started through Homebrew's link opens, but a later click cannot raise it."""
    inside = tmp_path / "Term.app/Contents/MacOS/term"
    inside.parent.mkdir(parents=True)
    inside.write_text("#!/bin/sh\n")
    inside.chmod(0o755)
    (tmp_path / "term").symlink_to(inside)
    started = []
    monkeypatch.setattr(ap, "MAC", True)
    monkeypatch.setattr(ap, "config", lambda: {"terminal": [str(tmp_path / "term"), "{app}"]})
    monkeypatch.setattr(ap.subprocess, "Popen", lambda argv, **_: started.append(argv))
    ap.open_terminal("agent-widget.laptop", ["ssh"])
    assert started == [[os.path.realpath(inside), "agent-widget.laptop", "ssh"]]
