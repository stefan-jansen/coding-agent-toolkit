"""Exercise the claim lifecycle on real Git refs. All GitHub reads and writes stay local."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

import claim_stop_guard as guard
import issue_hygiene as ih
import pytest
import reconcile
import release_claim
import select_issue as si
from fake_github import FakeGitHub

APP = "example/app"
DEV = "example/app-dev"
WHO = "host claude session-a"


class Repositories:
    def __init__(self, root: Path):
        self.calls = []
        self.root = root
        self.pulls = {APP: [], DEV: []}
        self.issues = {}
        self.work = root / "work"
        self.work.mkdir()
        si.git(self.work, "init", "-b", "main")
        for repo in (APP, DEV):
            self.issues[repo] = FakeGitHub().add_issue(f"title in {repo}", f"text in {repo}")
            path = self.bare(repo)
            path.mkdir(parents=True)
            si.git(path, "init", "--bare", "-b", "main")
            si.git(self.work, "remote", "add", repo.split("/")[1], str(path))
            (self.work / "file").write_text(repo)
            si.git(self.work, "add", "file")
            si.git(self.work, "commit", "-m", "initial")
            si.git(self.work, "push", repo.split("/")[1], "main")
        self.second = root / "second"
        si.git(root, "clone", str(self.bare(APP)), str(self.second))
        si.git(self.second, "remote", "add", "dev", str(self.bare(DEV)))

    def bare(self, repo):
        return self.root / "github.com" / f"{repo}.git"

    def heads(self, repo):
        return si.git(self.bare(repo), "branch", "--format=%(refname:short)").splitlines()

    def refs(self, repo):
        refs = []
        for name in self.heads(repo):
            if name.startswith("issue-"):
                sha, date, message = si.git(
                    self.bare(repo), "log", "-1", "--format=%H%n%cI%n%B", name
                ).split("\n", 2)
                refs.append(
                    {
                        "name": name,
                        "target": {
                            "message": message,
                            "oid": sha,
                            "committedDate": date,
                        },
                    }
                )
        return refs

    def gh(self, *args):
        assert args[:2] != ("api", "graphql"), "claim workflow used gh api graphql"
        if args[:2] == ("search", "prs"):
            self.calls.append("search/prs")
            return json.dumps(self.pulls[APP])
        if args[:2] == ("api", "--paginate"):
            return "\n".join(json.dumps(item) for item in self.rest(args[2]))
        assert args[:2] == ("api", "-X")
        fields = {}
        for flag, field in zip(args[4::2], args[5::2]):
            key, value = field.split("=", 1)
            fields[key] = json.loads(value) if flag == "-F" else value
        return json.dumps(self.rest(args[3], args[2], **fields))

    def rest(self, path, method="GET", **fields):
        self.calls.append(path)
        _, owner, name, *parts = path.split("?")[0].split("/")
        repo = f"{owner}/{name}"
        resource = "/".join(parts)
        if not resource:
            return {"default_branch": "main"}
        if resource == "issues/1":
            return self.issues[repo]
        if resource == "issues/1/dependencies/blocked_by":
            return []
        if resource == "pulls" and method == "POST":
            pr = {
                **fields,
                "number": 10,
                "head": {"ref": fields["head"], "repo": {"full_name": repo}},
                "url": f"https://github.com/{repo}/pull/10",
            }
            self.pulls[repo].append(pr)
            return pr
        if resource == "pulls":
            return self.pulls[repo]
        if resource == "pulls/10":
            return self.pulls[repo][0]
        if resource.startswith("git/commits/"):
            sha = parts[-1]
            return {"message": si.git(self.bare(repo), "log", "-1", "--format=%B", sha)}
        if resource.startswith("compare/"):
            revisions = resource.removeprefix("compare/")
            log = si.git(self.bare(repo), "log", "--reverse", "--format=%s", revisions)
            files = si.git(self.bare(repo), "diff", "--name-only", revisions)
            return {
                "commits": [{"commit": {"message": m}} for m in log.splitlines()],
                "files": [{"filename": f} for f in files.splitlines()],
            }
        raise AssertionError((method, path, fields))

    def change(self, head):
        si.git(self.work, "switch", "-c", head, f"app/{head}" if head == "issue-1" else "app/main")
        (self.work / "file").write_text("new contents")
        si.git(self.work, "commit", "-am", "Change the file")
        si.git(self.work, "push", "app", head)


@pytest.fixture
def repos(tmp_path, monkeypatch):
    repos = Repositories(tmp_path)
    monkeypatch.setattr(ih, "gh", repos.gh)
    return repos


def run_claim(repos, capsys, *args, repo=APP, checkout=None, action="--claim", status=0):
    flags = [
        "--repo",
        repo,
        "--issue",
        "1",
        action,
        "--who",
        WHO,
        "--json",
        "--checkout",
        str(checkout or repos.work),
        *args,
    ]
    result = si.main(flags)
    output = capsys.readouterr()
    assert result == status, output.err
    return json.loads(output.out) if output.out else output.err


def test_claim_opens_no_pr(repos, capsys):
    claim = run_claim(repos, capsys)
    assert repos.pulls[APP] == [] and claim["pr"] is None
    repos.change(claim["branch"])
    for _ in range(2):
        assert run_claim(repos, capsys, action="--open-pr")["pr"] == 10
    (pr,) = repos.pulls[APP]
    assert pr["draft"] and pr["body"].startswith("Closes #1.")
    assert si.claimant(pr) == WHO


def test_two_claims_one_owner(repos):
    snapshot = si.load(APP, None, 1, repos.work)
    with ThreadPoolExecutor(2) as pool:
        jobs = [
            pool.submit(si.claim_first, APP, checkout, who, snapshot)
            for checkout, who in [(repos.work, WHO), (repos.second, "racer-b")]
        ]
        winners = [job.result()[0] for job in jobs if job.result()[0]]
    assert len(winners) == 1
    assert not repos.pulls[APP]


def test_resume_claim_without_pr(repos, capsys):
    si.push_claim(repos.work, APP, 1, WHO)
    result = run_claim(repos, capsys, checkout=repos.second)
    assert result["resumed"] and result["pr"] is None
    assert not repos.pulls[APP]


def test_open_pr_refuses_unchanged_branch(repos, capsys):
    run_claim(repos, capsys)
    assert not repos.pulls[APP]
    assert "unchanged" in run_claim(repos, capsys, action="--open-pr", status=2)
    assert not repos.pulls[APP]


def test_claim_across_repositories_same_number(repos, capsys):
    si.push_claim(repos.work, APP, 1, "other")
    original = repos.refs(APP)
    claim = run_claim(repos, capsys, "--code-repo", APP, repo=DEV)
    assert repos.refs(APP) == original and "issue-1" in repos.heads(DEV)
    assert claim["branch"] != "issue-1" and not repos.pulls[DEV]
    resumed = run_claim(repos, capsys, "--code-repo", APP, repo=DEV, checkout=repos.second)
    assert resumed["resumed"] and resumed["branch"] == claim["branch"]


def test_cross_repository_pr_leaves_private_title_out(repos, capsys):
    claim = run_claim(repos, capsys, "--code-repo", APP, repo=DEV)
    repos.change(claim["branch"])
    run_claim(repos, capsys, "--code-repo", APP, repo=DEV, action="--open-pr")
    (pr,) = repos.pulls[APP]
    assert pr["body"].startswith("Closes example/app-dev#1.") and pr["draft"]
    assert si.claimant(pr) == WHO
    assert all(repos.issues[DEV][k] not in json.dumps(pr) for k in ("title", "body"))
    assert repos.pulls[DEV] == []


def test_stop_guard_sees_claim_without_pr(repos):
    si.push_claim(repos.work, DEV, 1, WHO)
    event = {"cwd": str(repos.second), "session_id": "session-a"}
    answer = guard.decide(event)
    assert answer and answer["decision"] == "block"
    assert f"{DEV}/issues/1" in answer["reason"]
    assert guard.decide({**event, "session_id": "other"}) is None
    repos.issues[DEV]["body"] += "\nBlocked: awaiting review"
    assert guard.decide(event) is None


def test_existing_draft_claim_still_resumes(repos, capsys):
    si.git(repos.work, "push", "app", "app/main:refs/heads/issue-1")
    repos.rest(
        f"repos/{APP}/pulls",
        "POST",
        head="issue-1",
        draft=True,
        body=f"Closes #1.\n\n{si.CLAIM_MARKER}\nclaimed by {WHO}\n",
    )
    repos.calls.clear()
    result = run_claim(repos, capsys, checkout=repos.second)
    assert not any("/git/commits/" in path for path in repos.calls)
    assert result["resumed"] and result["pr"] == 10
    assert len(repos.pulls[APP]) == 1


def test_quiet_claim_without_pr_is_reported(repos):
    si.push_claim(repos.work, APP, 1, WHO)
    snap = {
        "repo": APP,
        "pullRequests": [],
        "refs": repos.refs(APP),
        "issues": [{"number": 1, "state": "OPEN"}],
    }
    now = datetime.now(timezone.utc)
    assert not reconcile.r2_quiet_claims(snap, now)
    (finding,) = reconcile.r2_quiet_claims(snap, now + timedelta(hours=25))
    assert WHO in finding["detail"]


def test_interrupted_push_keeps_owner_and_rejects_another_session(repos, capsys):
    claim = run_claim(repos, capsys)
    repos.change(claim["branch"])
    event = {"cwd": str(repos.second), "session_id": "session-a"}
    assert guard.decide(event)["decision"] == "block"
    other = run_claim(repos, capsys, "--who", "racer-b", status=3)
    assert other["skipped"][0]["reason"] == f"claimed by {WHO}"
    run_claim(repos, capsys, "--who", "racer-b", action="--open-pr", status=2)
    assert not repos.pulls[APP]
    assert run_claim(repos, capsys, checkout=repos.second, action="--open-pr")["pr"] == 10


def test_blocked_cross_repository_draft_supersedes_the_claim(repos, capsys):
    claim = run_claim(repos, capsys, "--code-repo", APP, repo=DEV)
    repos.change(claim["branch"])
    run_claim(repos, capsys, "--code-repo", APP, repo=DEV, action="--open-pr")
    event = {"cwd": str(repos.second), "session_id": "session-a"}
    repos.calls.clear()
    answer = guard.decide(event)
    assert repos.calls == ["search/prs"]
    assert "/pull/10" in answer["reason"] and "/issues/1" not in answer["reason"]
    repos.pulls[APP][0]["body"] += "\nBlocked: awaiting review"
    assert guard.decide(event) is None


def test_only_a_merged_pr_releases_its_matching_cross_repository_branch(repos, capsys):
    si.push_claim(repos.work, APP, 1, "other")
    original = repos.refs(APP)
    claim = run_claim(repos, capsys, "--code-repo", APP, repo=DEV)
    repos.change(claim["branch"])
    run_claim(repos, capsys, "--code-repo", APP, repo=DEV, action="--open-pr")
    pr = repos.pulls[APP][0]
    pr["merged"] = False
    with pytest.raises(ih.GhError, match="merged"):
        release_claim.release(APP, 10, repos.work)
    assert "issue-1" in repos.heads(DEV)
    pr["merged"] = True
    repos.issues[DEV]["state"] = "closed"
    for _ in range(2):
        release_claim.release(APP, 10, repos.work)
        assert "issue-1" not in repos.heads(DEV)
        assert original[0] in repos.refs(APP)
    si.push_claim(repos.work, DEV, 1, "another session")
    with pytest.raises(ih.GhError, match="owner"):
        release_claim.release(APP, 10, repos.work)
    assert "issue-1" in repos.heads(DEV)


def test_quiet_claim_uses_the_cross_repository_draft_head(repos, capsys):
    claim = run_claim(repos, capsys, "--code-repo", APP, repo=DEV)
    repos.change(claim["branch"])
    run_claim(repos, capsys, "--code-repo", APP, repo=DEV, action="--open-pr")
    pr = repos.pulls[APP][0]
    refs = repos.refs(DEV)
    now = datetime.now(timezone.utc)
    old = (now - timedelta(hours=25)).isoformat()
    refs[0]["target"]["committedDate"] = old
    link = {
        "number": pr["number"],
        "headRefName": pr["head"]["ref"],
        "state": "OPEN",
        "isDraft": pr["draft"],
        "headRef": repos.refs(APP)[0],
    }
    issue = {"number": 1, "state": "OPEN", "closedByPullRequestsReferences": {"nodes": [link]}}
    snap = {"repo": DEV, "pullRequests": [], "refs": refs, "issues": [issue]}
    assert not reconcile.r2_quiet_claims(snap, now)
    link["headRef"]["target"]["committedDate"] = old
    (finding,) = reconcile.r2_quiet_claims(snap, now)
    assert "draft PR #10" in finding["detail"]
    link["isDraft"] = False
    assert not reconcile.r2_quiet_claims(snap, now)


def test_stale_snapshot_cannot_advance_an_existing_branch_at_main(repos):
    snapshot = si.load(APP, None, 1, repos.work)
    si.git(repos.second, "push", "origin", "main:refs/heads/issue-1")
    original = repos.refs(APP)
    assert si.claim_first(APP, repos.work, WHO, snapshot)[0] is None
    assert original == repos.refs(APP)


def test_split_fetch_and_push_cannot_publish_the_other_repositories_history(repos):
    si.git(repos.work, "remote", "set-url", "--push", "app-dev", str(repos.bare(APP)))
    si.git(repos.work, "remote", "remove", "app")
    with pytest.raises(ih.GhError, match="no remote"):
        si.push_claim(repos.work, APP, 1, WHO)
    assert repos.heads(APP) == ["main"]


def test_selector_skips_unrelated_tips_and_needs_no_graphql(repos, capsys):
    si.push_claim(repos.work, APP, 2, "other")
    repos.calls.clear()
    assert not run_claim(repos, capsys)["resumed"]
    assert len(repos.calls) == 5
    assert not any("/git/commits/" in path for path in repos.calls)
    repos.calls.clear()
    assert run_claim(repos, capsys, checkout=repos.second)["resumed"]
    sha = si.git(repos.bare(APP), "rev-parse", "issue-1")
    assert len(repos.calls) == 4
    assert repos.calls[-1] == f"repos/{APP}/git/commits/{sha}"


def test_stop_needs_no_graphql_and_only_searches_when_no_claim_exists(repos):
    event = {"cwd": str(repos.second), "session_id": "session-a"}
    assert guard.decide(event) is None
    assert repos.calls == ["search/prs"]
    si.push_claim(repos.work, APP, 1, WHO)
    repos.calls.clear()
    assert guard.decide(event)["decision"] == "block"
    sha = si.git(repos.bare(APP), "rev-parse", "issue-1")
    assert repos.calls == ["search/prs", f"repos/{APP}/git/commits/{sha}", f"repos/{APP}/issues/1"]


def test_release_reads_only_the_matching_tip_without_graphql(repos):
    si.push_claim(repos.work, DEV, 1, WHO)
    si.push_claim(repos.work, DEV, 2, "other")
    sha = si.git(repos.bare(DEV), "rev-parse", "issue-1")
    repos.change(si.branch(1, DEV))
    pr = si.open_pr(DEV, APP, repos.issues[DEV], WHO)
    repos.pulls[APP][0]["merged"] = True
    repos.issues[DEV]["state"] = "closed"
    repos.calls.clear()
    release_claim.release(APP, pr["number"], repos.work)
    assert repos.heads(DEV) == ["issue-2", "main"]
    assert repos.calls == [
        f"repos/{APP}/pulls/10",
        f"repos/{DEV}/git/commits/{sha}",
        f"repos/{DEV}/issues/1",
    ]


def test_hook_does_not_read_a_shared_tip_twice(repos):
    si.push_claim(repos.work, APP, 1, WHO)
    si.git(repos.work, "push", "app-dev", "app/issue-1:refs/heads/issue-1")
    repos.calls.clear()
    assert guard.decide({"cwd": str(repos.work), "session_id": "other"}) is None
    assert len(repos.calls) == 2


BRANCH_GATE = """#!/bin/sh
# Like the RoboRev gate: review only a commit that a local branch resolves to.
while read -r local_ref local_sha remote_ref _; do
    case "$local_ref" in
        refs/heads/*) ;;
        *) echo "unsupported source ref: $local_ref" >&2; exit 1 ;;
    esac
    test "$(git rev-parse "$local_ref")" = "$local_sha" || exit 1
    git log -1 --format="reviewed %s for $remote_ref" "$local_ref" >&2
done
exit $VERDICT
"""


def install_gate(checkout, verdict):
    hook = checkout / ".git" / "hooks" / "pre-push"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(BRANCH_GATE.replace("$VERDICT", str(verdict)))
    hook.chmod(0o755)


def local_branches(checkout):
    return si.git(checkout, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads")


@pytest.mark.parametrize("local_branch_exists", [False, True])
def test_claim_passes_a_gate_that_reviews_local_branches(repos, capsys, local_branch_exists):
    """A new worktree, or the code repository's own issue-1, already has a local issue-1."""
    if local_branch_exists:
        si.git(repos.work, "switch", "-c", "issue-1")
    install_gate(repos.work, verdict=0)
    before = local_branches(repos.work)
    assert run_claim(repos, capsys)["branch"] == "issue-1"
    (claim,) = repos.refs(APP)
    assert claim["target"]["message"].strip() == f"claim #1 by {WHO}"
    assert local_branches(repos.work) == before


def test_refused_claim_reports_the_gate_and_leaves_no_branch(repos, capsys):
    install_gate(repos.work, verdict=1)
    before = local_branches(repos.work)
    error = run_claim(repos, capsys, status=2)
    assert f"reviewed claim #1 by {WHO} for refs/heads/issue-1" in error
    assert repos.heads(APP) == ["main"]
    assert local_branches(repos.work) == before
