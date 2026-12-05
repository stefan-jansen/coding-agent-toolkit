"""Skill and prompt text must not contain an unescaped `$<digit>`.

Claude Code replaces `$N` in a skill body with the N-th argument the skill was
invoked with, and Codex does the same for `$1`-`$9` in custom prompts. A shell
or awk snippet that uses positional fields then arrives broken: `/next-issue
--repo o/r` turned `awk '{print $1}'` into `awk '{print o/r}'`.
"""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER = re.compile(r"(?<!\\)\$[0-9]")


def prompt_files() -> list[Path]:
    return sorted([*ROOT.glob("skills/**/*.md"), *ROOT.glob("codex/prompts/*.md")])


def test_prompt_files_found():
    assert len(prompt_files()) > 5


def test_no_unescaped_positional_placeholder():
    hits = [
        f"{path.relative_to(ROOT)}:{n}: {line.strip()}"
        for path in prompt_files()
        for n, line in enumerate(path.read_text().splitlines(), 1)
        if PLACEHOLDER.search(line)
    ]
    assert not hits, "argument placeholders the loader will substitute:\n" + "\n".join(hits)
