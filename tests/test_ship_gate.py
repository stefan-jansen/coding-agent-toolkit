"""ship refuses a PR without its evidence sections or closing references, and merges a complete one.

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
import issue_hygiene as ih
import pytest
import sandbox as sb

SCRIPT = Path(check_pr.__file__)
SKILLS = Path(__file__).resolve().parent.parent / "skills"


def template() -> str:
    text = (SKILLS / "next-issue" / "SKILL.md").read_text()
    after = text[text.index("PR body template.") :]
    return re.search(r"```markdown\n(.*?)```", after, re.S).group(1)


def render(milestone: str, issues: list[tuple[int, str]], parent: int) -> str:
    """Fill the template the way next-issue does after its last issue."""
    lines = []
    for line in template().splitlines():
        if line.startswith("- [<x or space>]"):
            if "<n1>" in line:
                lines += [f"- [x] #{n} {title}" for n, title in issues]
            continue
        lines.append(line)
    body = "\n".join(lines)
    body = body.replace("<title>", milestone).replace("#<parent>", f"#{parent}")
    body = body.replace("<default branch>", "main")
    return re.sub(r"<[^>\n]+>", "Filled in for the probe PR.", body)


def drop_section(body: str, name: str) -> str:
    return re.sub(rf"^## {name}\n.*?(?=^## |\Z)", "", body, flags=re.S | re.M)


# --- offline: the gate on PR bodies people write --------------------------------

ISSUES = [{"number": 7, "title": "Probe", "state": "open"}]


def pr(body: str, commits=(), milestone=True) -> dict:
    return {
        "body": body,
        "milestone": {"number": 1, "title": "m"} if milestone else None,
        "commits": {"nodes": [{"commit": {"message": m}} for m in commits]},
        "closingIssuesReferences": {"nodes": []},
    }


def test_rendered_template_passes_and_each_dropped_section_is_named():
    body = render("m", [(7, "Probe")], 7)
    assert check_pr.gate(pr(body), ISSUES, sb.REPO) == []
    for name in check_pr.SECTIONS:
        assert check_pr.gate(pr(drop_section(body, name)), ISSUES, sb.REPO) == [
            f"PR body has no non-empty '{name}' section"
        ]


@pytest.mark.parametrize(
    "layout",
    [
        "#### {name}\n\nsearched skills/\n",
        "**{name}**\nsearched skills/\n",
        "<details>\n<summary>{name}</summary>\n\nsearched skills/\n</details>\n",
    ],
    ids=["h4", "bold", "details"],
)
def test_sections_count_at_any_heading_level_and_in_details(layout):
    body = "Closes #7\n\n" + "".join(layout.format(name=n) for n in check_pr.SECTIONS)
    assert check_pr.gate(pr(body), ISSUES, sb.REPO) == []


def test_empty_section_is_missing():
    body = render("m", [(7, "Probe")], 7).replace(
        "## Performance\n\nFilled in for the probe PR.", "## Performance\n\n<!-- todo -->"
    )
    assert check_pr.gate(pr(body), ISSUES, sb.REPO) == [
        "PR body has no non-empty 'Performance' section"
    ]


def test_closing_references_come_from_commits_and_body_in_this_repo_only():
    text = "Fixes: #3, resolved stefan-jansen/workflow-sandbox#4, closes other/repo#5, #6"
    assert check_pr.keyword_refs(text, sb.REPO) == {3, 4}
    body = render("m", [(7, "Probe")], 7).replace("Closes #7", "")
    issues = ISSUES + [{"number": 8, "title": "Other", "state": "open"}]
    got = check_pr.gate(pr(body, commits=["feat: x\n\nCloses #7."]), issues, sb.REPO)
    assert got == ["open issue #8 in milestone 'm' is not in the PR's closing references (Other)"]


def test_pr_without_milestone_is_refused():
    body = render("m", [(7, "Probe")], 7)
    assert check_pr.gate(pr(body, milestone=False), [], sb.REPO) == [
        "PR has no milestone, so its issues cannot be checked"
    ]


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
    m1, m2 = f"sandbox {run} - ship probe", f"sandbox {run} - ship extra issue"
    made = {"issues": [], "milestones": [], "prs": [], "run": run}
    try:
        made["milestones"] += [sb.create_milestone(m1, None), sb.create_milestone(m2, None)]
        i1 = sb.gh_issue_create(f"{run} shipped issue", "probe", milestone=m1)
        i2 = sb.gh_issue_create(f"{run} referenced issue", "probe", milestone=m2)
        i3 = sb.gh_issue_create(f"{run} unreferenced issue", "probe", milestone=m2)
        made["issues"] += [i1, i2, i3]
        complete = render(m1, [(i1, "shipped issue")], i1)
        bodies = {name: drop_section(complete, name) for name in check_pr.SECTIONS}
        bodies["complete"] = complete
        for k, (case, body) in enumerate(bodies.items()):
            made["prs"].append((case, open_pr(run, k, m1, body, [i1])))
        extra = render(m2, [(i2, "referenced issue")], i2)
        made["prs"].append(("extra", open_pr(run, 9, m2, extra, [i2])))
        made.update(m1=m1, m1_number=made["milestones"][0], i1=i1, i3=i3)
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
    assert proc.stdout.splitlines()[1:] == [f"  PR body has no non-empty '{name}' section"]


@pytest.mark.github
def test_ship_refuses_pr_leaving_a_milestone_issue_unreferenced(prs):
    proc = prs["checks"]["extra"]
    assert proc.returncode == 1, proc.stdout
    assert f"open issue #{prs['i3']} in milestone" in proc.stdout
    assert len(proc.stdout.splitlines()) == 2


@pytest.mark.github
def test_ship_merges_complete_pr_and_merge_commit_closes_the_issue(prs):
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
    ih.rest(f"repos/{sb.REPO}/milestones/{prs['m1_number']}", "PATCH", state="closed")

    merged = ih.rest(f"repos/{sb.REPO}/pulls/{number}")
    assert merged["merged"] is True
    sha = merged["merge_commit_sha"]
    assert ih.rest(f"repos/{sb.REPO}/milestones/{prs['m1_number']}")["state"] == "closed"
    # GitHub closes the referenced issue asynchronously after the merge.
    closed = []
    for _ in range(15):
        events = ih.rest_list(f"repos/{sb.REPO}/issues/{prs['i1']}/events")
        closed = [e for e in events if e["event"] == "closed"]
        if closed:
            break
        time.sleep(2)
    assert sb.issue(prs["i1"])["state"] == "closed"
    assert [e["commit_id"] for e in closed] == [sha]
