"""The agent widget: grouping and dismissals, then the window on a private X display.

Row data is what `sessions.py waiting --json` prints, with made-up sessions.
"""

import json
import os
import time

import pytest
from agent_widget import waiting
from agent_widget.waiting import group, parse

NOW = 1_797_000_000.0
HOUR = 3600


def record(name="docs", kind="question", age=HOUR, items=("Merge #7?",), key=None, **extra):
    return {
        "pane": f"%{name}",
        "target": f"{name}:1.1",
        "session": name,
        "program": "claude",
        "name": f"{name} work",
        "kind": kind,
        "ask": items[0],
        "more": len(items) - 1,
        "items": list(items),
        "since": NOW - age,
        "prompted": 0,
        "key": key or f"{name}:1",
        **extra,
    }


def rows(*records):
    return parse(json.dumps(records))


def names(found):
    return [r.session for r in found]


def test_blocked_sessions_come_first_then_the_longest_wait():
    found = group(
        rows(
            record("new", age=60),
            record("long", age=5 * HOUR),
            record("blocked", kind="dialog", age=30),
            record("done", kind="finished"),
            record("forgotten", age=30 * HOUR),
        ),
        {},
        NOW,
    )
    assert names(found.now) == ["blocked", "long", "new"]
    assert (names(found.older), names(found.finished)) == (["forgotten"], ["done"])


def test_a_dismissed_question_stays_away_until_something_new_is_asked():
    dismissed = {"docs:1": NOW - 60}
    assert names(group(rows(record()), dismissed, NOW).dismissed) == ["docs"]
    assert names(group(rows(record(key="docs:2")), dismissed, NOW).now) == ["docs"]


def test_the_same_question_after_a_reply_is_listed_again():
    """'Merge #7?' asked again after you typed is a new request, though its text did not change."""
    again = rows(record(prompted=NOW - 30))
    assert names(group(again, {"docs:1": NOW - 60}, NOW).now) == ["docs"]


def test_dismissals_survive_a_restart_and_a_damaged_file(tmp_path):
    path = tmp_path / "state.json"
    waiting.save_state(waiting.AgentState(dismissed={"docs:1": NOW}, x=5), path)
    assert waiting.load_state(path).dismissed == {"docs:1": NOW}
    path.write_text('{"dismissed": {"docs:1": "yesterday"}, "x": 5}')
    loaded = waiting.load_state(path)
    assert (loaded.dismissed, loaded.x) == ({}, 5)


needs_display = pytest.mark.skipif(
    not os.environ.get("DISPLAY"), reason="needs an X display: install Xvfb"
)


@pytest.fixture(scope="module")
def app():
    from agent_widget.window import Gtk

    application = Gtk.Application(application_id="io.github.test.AgentWidget", flags=0)
    application.register(None)
    return application


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    from agent_widget import ui

    from tests.helpers import spin

    now = time.time() - NOW
    records = [
        record("docs", items=("Merge #7?", "Delete the old branch?")),
        record("site", kind="dialog", items=("Which colour? " * 30,)),
        record("done", kind="finished", items=("All tests pass.",)),
    ]
    for r in records:
        r["since"] += now
    jumped = []
    monkeypatch.setattr(waiting, "fetch", lambda host: rows(*records))
    monkeypatch.setattr(waiting, "hosts", lambda: [])
    monkeypatch.setattr(waiting, "jump", lambda row: jumped.append(row.pane))
    win = ui.AgentWindow(app, state_path=tmp_path / "state.json")
    win.jumped, win.records = jumped, records
    win.present()
    assert spin(5, until=lambda: listed(win))
    spin(0.2)
    yield win
    win.destroy()
    spin(0.1)


def listed(win):
    return [c.row.session for c in win._list.get_children() if hasattr(c, "row")]


def widget_for(win, attribute, value):
    found = win._list.get_children()
    return next(c for c in found if value in str(getattr(c, attribute, "")))


@needs_display
def test_clicking_a_row_opens_its_pane_and_dismisses_it(window):
    from tests.helpers import click, spin

    assert listed(window) == ["site", "docs"]
    click(window, widget_for(window, "row", "docs"))
    assert spin(3, until=lambda: listed(window) == ["site"])
    assert window.jumped == ["%docs"]
    assert window._title.get_text() == "1 blocked"


@needs_display
def test_a_failed_jump_keeps_the_row_and_says_why(window, monkeypatch):
    from tests.helpers import click, spin

    def gone(row):
        raise RuntimeError("pane is gone")

    monkeypatch.setattr(waiting, "jump", gone)
    click(window, widget_for(window, "row", "docs"))
    assert spin(3, until=lambda: "pane is gone" in window._problem.get_text())
    assert listed(window) == ["site", "docs"]


@needs_display
def test_a_failing_source_is_shown_and_clears(window, monkeypatch):
    """A list that stopped updating looks like a list where nothing changed."""
    from tests.helpers import spin

    def broken(host):
        raise RuntimeError("tmux is down")

    working = waiting.fetch
    monkeypatch.setattr(waiting, "fetch", broken)
    window._refresh()
    assert spin(3, until=lambda: "tmux is down" in window._problem.get_text())
    monkeypatch.setattr(waiting, "fetch", working)
    window._refresh()
    assert spin(3, until=lambda: not window._problem.get_visible())


def test_a_row_of_another_machine_is_read_and_opened_there(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert waiting.hosts() == []
    (tmp_path / "agent-widget").mkdir()
    config = tmp_path / "agent-widget/config.json"
    config.write_text('{"hosts": ["laptop", "laptop"]}')
    assert waiting.hosts() == ["laptop"]
    monkeypatch.setattr(
        waiting, "read_sessions", lambda *args: calls.append(args) or json.dumps([record()])
    )
    row = waiting.fetch("laptop")[0]
    waiting.jump(row)
    assert row.place == "laptop/docs"
    assert calls == [
        ("waiting", "--json", "--host", "laptop"),
        ("jump", "%docs", "--host", "laptop"),
    ]


@needs_display
def test_a_broken_config_file_is_shown_and_this_machine_still_listed(app, tmp_path, monkeypatch):
    from agent_widget import ui

    from tests.helpers import spin

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "agent-widget").mkdir()
    (tmp_path / "agent-widget/config.json").write_text("{hosts: laptop}")
    monkeypatch.setattr(waiting, "fetch", lambda host: rows(record()))
    win = ui.AgentWindow(app, state_path=tmp_path / "state.json")
    win.present()
    assert spin(5, until=lambda: win._shown is not None)
    assert "config.json" in win._problem.get_text()
    win.destroy()
    spin(0.1)


@needs_display
def test_a_machine_that_is_off_loses_its_rows_but_this_one_keeps_updating(window, monkeypatch):
    """One lost connection must not empty the list; a machine asleep for an hour must."""
    from agent_widget import ui

    from tests.helpers import spin

    there = parse(json.dumps([dict(record("away", key="away:1"), since=time.time())]), "laptop")
    window._fetched("laptop", there, None)
    assert "away" in listed(window)
    window._fetched("laptop", None, "timed out")
    assert "away" in listed(window) and not window._problem.get_visible()
    window._reached["laptop"] -= ui.UNREACHABLE_SECONDS
    window._fetched("laptop", None, "laptop: timed out")
    assert listed(window) == ["site", "docs"]
    assert "laptop: timed out" in window._problem.get_text()
    window._refresh()
    spin(0.3)
    assert "laptop: timed out" in window._problem.get_text()
    window._fetched("laptop", there, None)
    assert "away" in listed(window) and not window._problem.get_visible()


@needs_display
def test_groups_open_on_a_click(window):
    from tests.helpers import click, spin

    click(window, widget_for(window, "group", "Finished"))
    spin(0.2)
    assert listed(window) == ["site", "docs", "done"]
    assert window.jumped == []


@needs_display
def test_long_text_does_not_widen_the_window(window):
    from agent_widget.ui import WIDTH

    from tests.helpers import spin

    assert window.get_size()[0] == WIDTH
    window._toggle_collapsed()
    spin(0.3)
    width, height = window.get_size()
    assert width <= WIDTH and height <= 60, (width, height)
