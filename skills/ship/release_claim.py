#!/usr/bin/env python3
"""After merge, release the separate claim in the issue repository."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "next-issue"))

import claims  # noqa: E402
import issue_hygiene as ih  # noqa: E402
import select_issue as si  # noqa: E402
from check_pr import keyword_refs  # noqa: E402


def release(repo: str, number: int, checkout: Path) -> None:
    pr = ih.rest(f"repos/{repo}/pulls/{number}")
    if not pr["merged"]:
        raise ih.GhError("PR has not merged")
    who = si.claimant(pr)
    head = pr["head"]
    if not who or (head.get("repo") or {}).get("full_name", "").lower() != repo.lower():
        return
    for home, n in keyword_refs(pr["body"], repo):
        if home == repo.lower() or head["ref"] != claims.branch(n, home):
            continue
        name = claims.branch(n)
        target = next((r["target"] for r in claims.refs(home) if r["name"] == name), None)
        if not target:
            return
        if claims.commit_owner(n, target["message"]) != who:
            raise ih.GhError(f"{home} {name} no longer matches the claim owner")
        if ih.rest(f"repos/{home}/issues/{n}")["state"] != "closed":
            raise ih.GhError(f"{home}#{n} is still open")
        ref = f"refs/heads/{name}"
        si.git(
            checkout,
            "push",
            f"--force-with-lease={ref}:{target['oid']}",
            si.github_remote(checkout, home),
            f":{ref}",
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True, help="code repository")
    parser.add_argument("--pr", required=True, type=int)
    args = parser.parse_args()
    try:
        release(args.repo, args.pr, Path.cwd())
    except ih.GhError as exc:
        print(f"release_claim: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
