"""/handoff reserves the first free transition name and never replaces an existing file.

Before 1.10.0 the default `--out` was `$(date -u +%H%M%S).md`: a handoff in the same second
as another handoff, or as the compaction hook's summary, overwrote it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import transition_path as tp

NOW = datetime(2026, 12, 6, 15, 4, 5, tzinfo=timezone.utc)
DAY = Path(".workspace/transitions/2026-12-06")
ROOT = Path(__file__).resolve().parent.parent


def test_handoff_naming_same_second_keeps_the_earlier_file(tmp_path):
    """Fails on the date-based default, which named both files 150405.md."""
    first = tp.reserve(tmp_path, NOW)
    first.write_text("earlier summary\n")
    second = tp.reserve(tmp_path, NOW)
    assert first == tmp_path / DAY / "150405.md"
    assert second == tmp_path / DAY / "150405-2.md"
    assert first.read_text() == "earlier summary\n"


def test_handoff_naming_takes_the_first_free_suffix(tmp_path):
    """Fails if a name the hook already took (here -2) is reused, or a gap is skipped."""
    day = tmp_path / DAY
    day.mkdir(parents=True)
    for name in ("150405.md", "150405-2.md", "150405-4.md"):
        (day / name).write_text(name)
    assert tp.reserve(tmp_path, NOW).name == "150405-3.md"
    assert tp.reserve(tmp_path, NOW).name == "150405-5.md"
    assert (day / "150405-2.md").read_text() == "150405-2.md"


def test_handoff_naming_concurrent_writers_get_distinct_files(tmp_path):
    """Fails if two writers racing in one second can both get a name: the create must be
    exclusive, not a check followed by a write."""
    with ThreadPoolExecutor(8) as pool:
        paths = list(pool.map(lambda _: tp.reserve(tmp_path, NOW), range(16)))
    assert len(set(paths)) == 16


def test_handoff_naming_cli_prints_a_reserved_path_under_root(tmp_path):
    """The command both surfaces run: prints a path that exists, under the given root."""
    script = ROOT / "skills" / "handoff" / "transition_path.py"
    out = subprocess.run(
        [sys.executable, str(script), "--root", str(tmp_path)],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    path = Path(out)
    assert path.is_file() and path.stat().st_size == 0
    assert re.fullmatch(
        r"\d{4}-\d{2}-\d{2}/\d{6}\.md", str(path.relative_to(tmp_path / ".workspace/transitions"))
    )


def test_handoff_naming_rule_in_both_surfaces():
    """Fails while the Claude skill or the Codex prompt still defaults to a bare
    `$(date -u +%H%M%S).md`, which the agent writes without checking for a file."""
    for surface in ("skills/handoff/SKILL.md", "codex/prompts/handoff.md"):
        text = (ROOT / surface).read_text()
        assert "transition_path.py" in text, surface
        assert "$(date -u +%H%M%S).md" not in text, surface
