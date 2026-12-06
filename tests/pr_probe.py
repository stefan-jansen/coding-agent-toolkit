"""Probe PRs in the sandbox repo, shaped the way next-issue leaves them."""

from __future__ import annotations

import base64
import re
import subprocess
from pathlib import Path

import issue_hygiene as ih
import sandbox as sb

SKILLS = Path(__file__).resolve().parent.parent / "skills"


def template() -> str:
    text = (SKILLS / "next-issue" / "SKILL.md").read_text()
    after = text[text.index("PR body template.") :]
    return re.search(r"```markdown\n(.*?)```", after, re.S).group(1)


NAMED_ID = "tests/test_probe.py::test_probe_named"
ISSUE_BODY = f"### Tests\n\n- `{NAMED_ID}`: fails when the probe is unnamed.\n"


def render(issue: int) -> str:
    """Fill the template the way next-issue does for the issue it claimed."""
    body = template().replace("#<N>", f"#{issue}")
    return re.sub(r"<(?!!--)[^>\n]+>", "Filled in for the probe PR.", body)


def name_tests(body: str) -> str:
    """Name the issue's test in the PR's Tests section, as next-issue must."""
    return body.replace(
        "## Tests\n\nFilled in for the probe PR.",
        "## Tests\n\n`test_probe_named` failed on the unnamed probe.",
    )


def gh(*args: str) -> str:
    return subprocess.run(["gh", *args], capture_output=True, text=True, check=True).stdout


def open_pr(run: str, k: int, milestone: str, body: str, closes: list[int]) -> int:
    """Branch, one commit with closing footers, draft PR: what next-issue leaves behind."""
    branch = f"probe/{run}-{k}"
    main = ih.rest(f"repos/{sb.REPO}/git/ref/heads/main")["object"]["sha"]
    ih.rest(f"repos/{sb.REPO}/git/refs", "POST", ref=f"refs/heads/{branch}", sha=main)
    footers = "\n".join(f"Closes #{n}." for n in closes)
    ih.rest(
        f"repos/{sb.REPO}/contents/probes/{run}-{k}.txt",
        "PUT",
        message=f"test(probe): change {k}\n\n{footers}",
        content=base64.b64encode(f"{run} {k}\n".encode()).decode(),
        branch=branch,
    )
    url = gh(
        "pr",
        "create",
        "--repo",
        sb.REPO,
        "--draft",
        "--head",
        branch,
        "--base",
        "main",
        "--title",
        f"{milestone} ({k})",
        "--milestone",
        milestone,
        "--body",
        body,
    ).strip()
    return int(url.rsplit("/", 1)[1])
