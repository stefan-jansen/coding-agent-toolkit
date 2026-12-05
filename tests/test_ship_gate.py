"""ship refuses a PR without its evidence or the tests its issue names, and merges a complete one.

PR bodies are rendered from the template in next-issue/SKILL.md, so a template
that dropped a section would fail here too. The GitHub tests open real PRs in
the sandbox repo with the commands the skills give.
"""

from __future__ import annotations

import base64
import re
import subprocess
import sys
import time
from pathlib import Path

import check_pr
import close_milestone as cm
import issue_hygiene as ih
import pytest
import sandbox as sb

SCRIPT = Path(check_pr.__file__)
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


def drop_section(body: str, name: str) -> str:
    return re.sub(rf"^## {name}\n.*?(?=^## |\Z)", "", body, flags=re.S | re.M)


# --- offline: the gate on PR bodies people write --------------------------------

ISSUES = [{"number": 7, "title": "Probe", "body": ISSUE_BODY}]


def pr(body: str, commits=()) -> dict:
    return {"body": body, "commits": list(commits)}


def test_rendered_template_passes_and_each_dropped_section_is_named():
    body = name_tests(render(7))
    assert check_pr.gate(pr(body), ISSUES) == []
    unnamed = f"PR Tests section does not name `{NAMED_ID}` from issue #7"
    for name in check_pr.SECTIONS:
        assert check_pr.gate(pr(drop_section(body, name)), ISSUES) == [
            f"PR body has no non-empty '{name}' section",
            *([unnamed] if name == "Tests" else []),
        ]


@pytest.mark.parametrize(
    "layout",
    [
        "#### {name}\n\nsearched skills/ test_probe_named\n",
        "**{name}**\nsearched skills/ test_probe_named\n",
        "<details>\n<summary>{name}</summary>\n\nsearched skills/ test_probe_named\n</details>\n",
    ],
    ids=["h4", "bold", "details"],
)
def test_sections_count_at_any_heading_level_and_in_details(layout):
    body = "Closes #7\n\n" + "".join(layout.format(name=n) for n in check_pr.SECTIONS)
    assert check_pr.gate(pr(body), ISSUES) == []


def test_empty_section_is_missing():
    body = name_tests(render(7)).replace(
        "## Performance\n\nFilled in for the probe PR.", "## Performance\n\n<!-- todo -->"
    )
    assert check_pr.gate(pr(body), ISSUES) == ["PR body has no non-empty 'Performance' section"]


def test_named_evidence_is_the_leading_backticked_item_of_each_tests_bullet():
    issue_body = (
        "### Deliverable\n\n- `skills/x.py`: not evidence\n\n### Tests\n\n"
        "- `tests/test_a.py::test_one`: fails on A, with `inline` code ignored.\n"
        "* `uv run pytest -q -m github`: the sandbox run.\n"
        "Prose naming `not_a_bullet`.\n"
    )
    assert check_pr.named_evidence(issue_body) == [
        "tests/test_a.py::test_one",
        "uv run pytest -q -m github",
    ]
    assert check_pr.mentioned("tests/test_a.py::test_one", "test_one failed on A")
    assert not check_pr.mentioned("uv run pytest -q -m github", "ran pytest")


def test_closing_references_come_from_commits_and_body_in_this_repo_only():
    text = "Fixes: #3, resolved stefan-jansen/workflow-sandbox#4, closes other/repo#5, #6"
    assert check_pr.keyword_refs(text, sb.REPO) == {3, 4}
    got = check_pr.closing_refs(pr("Closes #2.", commits=["feat: x\n\nCloses #7."]), sb.REPO)
    assert got == {2, 7}


def test_milestone_closes_only_when_nothing_but_parents_is_open():
    parent = {"number": 1, "body": f"{cm.ih.PARENT_MARKER}\n### Objective"}
    sub = {"number": 2, "body": "<!-- plan-issues -->"}
    assert cm.parents_to_close([parent, sub]) is None
    assert cm.parents_to_close([parent]) == [1]
    assert cm.parents_to_close([]) == []


# --- GitHub: real PRs in the sandbox ---------------------------------------------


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


def ship_check(number: int) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--repo", sb.REPO, "--pr", str(number)],
        capture_output=True,
        text=True,
    )


@pytest.fixture(scope="module")
def prs():
    run = sb.token()
    m1, m2 = f"sandbox {run} - ship probe", f"sandbox {run} - ship one of two"
    made = {"issues": [], "milestones": [], "prs": [], "run": run}
    try:
        made["milestones"] += [sb.create_milestone(m1, None), sb.create_milestone(m2, None)]
        parent = sb.gh_issue_create(
            f"{run} parent", f"{ih.PARENT_MARKER}\n### Objective\n\nprobe", milestone=m1
        )
        i1 = sb.gh_issue_create(f"{run} shipped issue", ISSUE_BODY, milestone=m1)
        i2 = sb.gh_issue_create(f"{run} issue in its own PR", ISSUE_BODY, milestone=m2)
        i3 = sb.gh_issue_create(f"{run} issue still open", ISSUE_BODY, milestone=m2)
        made["issues"] += [parent, i1, i2, i3]
        complete = name_tests(render(i1))
        bodies = {name: drop_section(complete, name) for name in check_pr.SECTIONS}
        bodies["complete"] = complete
        bodies["unnamed"] = render(i1)
        for k, (case, body) in enumerate(bodies.items()):
            made["prs"].append((case, open_pr(run, k, m1, body, [i1])))
        made["prs"].append(("one of two", open_pr(run, 9, m2, name_tests(render(i2)), [i2])))
        made.update(m1=m1, m1_number=made["milestones"][0], i1=i1, parent=parent)
        made["checks"] = {case: ship_check(n) for case, n in made["prs"]}
        yield made
    finally:
        for _, n in made["prs"]:
            if ih.rest(f"repos/{sb.REPO}/pulls/{n}")["state"] == "open":
                ih.rest(f"repos/{sb.REPO}/pulls/{n}", "PATCH", state="closed")
        for ref in ih.rest_list(f"repos/{sb.REPO}/git/matching-refs/heads/probe/{run}-"):
            ih.rest(f"repos/{sb.REPO}/git/{ref['ref']}", "DELETE")
        # Leave main as it was: remove any probe file a merge added.
        try:
            probes = ih.rest_list(f"repos/{sb.REPO}/contents/probes")
        except ih.GhError:  # no probes directory: nothing was merged
            probes = []
        for f in probes:
            if f["name"].startswith(f"{run}-"):
                ih.rest(
                    f"repos/{sb.REPO}/contents/{f['path']}",
                    "DELETE",
                    message="test: remove probe",
                    sha=f["sha"],
                )
        for n in made["issues"]:
            sb.delete_issue(n)
        for n in made["milestones"]:
            sb.delete_milestone(n)


@pytest.mark.github
@pytest.mark.parametrize("name", check_pr.SECTIONS)
def test_ship_refuses_pr_missing_a_section(prs, name):
    proc = prs["checks"][name]
    assert proc.returncode == 1, proc.stdout
    assert proc.stdout.splitlines()[1] == f"  PR body has no non-empty '{name}' section"


@pytest.mark.github
def test_missing_named_evidence_fails(prs):
    proc = prs["checks"]["unnamed"]
    assert proc.returncode == 1, proc.stdout
    assert proc.stdout.splitlines()[1:] == [
        f"  PR Tests section does not name `{NAMED_ID}` from issue #{prs['i1']}"
    ]


@pytest.mark.github
def test_one_issue_pr_in_open_milestone_passes(prs):
    proc = prs["checks"]["one of two"]
    assert proc.returncode == 0, proc.stdout


@pytest.mark.github
def test_ship_merges_complete_pr_and_the_merge_closes_the_issue(prs):
    assert prs["checks"]["complete"].returncode == 0, prs["checks"]["complete"].stdout
    number = dict(prs["prs"])["complete"]
    # The commands ship/SKILL.md gives: mark ready, squash with the footers, close the milestone.
    gh("pr", "ready", str(number), "--repo", sb.REPO)
    footers = "\n".join(
        sorted(
            {
                ln
                for c in ih.rest_list(f"repos/{sb.REPO}/pulls/{number}/commits")
                for ln in c["commit"]["message"].splitlines()
                if re.match(r"(?i)^(closes|fixes|resolves) #\d+", ln)
            }
        )
    )
    gh(
        "pr",
        "merge",
        str(number),
        "--repo",
        sb.REPO,
        "--squash",
        "--subject",
        prs["m1"],
        "--body",
        f"Probe ship.\n\n{footers}",
        "--delete-branch",
    )
    merged = ih.rest(f"repos/{sb.REPO}/pulls/{number}")
    assert merged["merged"] is True
    # GitHub closes the referenced issue asynchronously after the merge.
    closed = []
    for _ in range(15):
        events = ih.rest_list(f"repos/{sb.REPO}/issues/{prs['i1']}/events")
        closed = [e for e in events if e["event"] == "closed"]
        if closed:
            break
        time.sleep(2)
    assert sb.issue(prs["i1"])["state"] == "closed"
    # GitHub no longer puts the merge commit on the closed event (commit_id is null,
    # checked 2026-12-05); one close, no earlier than the merge, is what remains.
    assert len(closed) == 1 and closed[0]["created_at"] >= merged["merged_at"]
    # ship's last step: the milestone and its parent close once no sub-issue is open.
    close = subprocess.run(
        [sys.executable, str(Path(cm.__file__)), "--repo", sb.REPO],
        capture_output=True,
        text=True,
    )
    assert close.returncode == 2  # --milestone is required
    out = subprocess.run(
        [sys.executable, str(Path(cm.__file__)), "--repo", sb.REPO, "--milestone"]
        + [str(prs["m1_number"])],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.strip() == f"closed milestone '{prs['m1']}', parent #{prs['parent']}"
    assert ih.rest(f"repos/{sb.REPO}/milestones/{prs['m1_number']}")["state"] == "closed"
    assert sb.issue(prs["parent"])["state"] == "closed"
