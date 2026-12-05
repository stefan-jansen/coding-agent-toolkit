#!/usr/bin/env python3
"""PreToolUse hook for Bash: refuse a PR merge that ship's gate would refuse.

Reads the hook input on stdin. When the command merges a pull request (`gh pr
merge`, or `gh api -X PUT .../pulls/N/merge`), it resolves the repo and PR,
runs check_pr.py's gate and the PR's status checks, and denies the call with
every reason either gives. A merge whose repo or PR cannot be resolved (a shell
variable, no GitHub remote) or checked (gh fails) is denied with the reason.
Any other command returns at once, without a GitHub call.

Text that only mentions a merge (a quoted string, a heredoc, a grep pattern) is
not a merge: the command is split into simple commands the way the shell does,
and only one whose words start with `gh pr merge` or `gh api` counts.

Stdlib plus `gh`; reuses check_pr.py beside this file.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import check_pr  # noqa: E402

ih = check_pr.ih
OPERATORS = "();<>|&\n"
PREFIX_WORDS = {"then", "do", "else", "elif", "if", "while", "until", "!", "{", "time"}
PREFIX_COMMANDS = {"command", "exec", "nohup", "env", "sudo"}
MERGE_VALUE_FLAGS = {
    "-R",
    "--repo",
    "--match-head-commit",
    "-t",
    "--subject",
    "-b",
    "--body",
    "-F",
    "--body-file",
    "-A",
    "--author-email",
}
API_VALUE_FLAGS = {
    "-X",
    "--method",
    "-f",
    "--raw-field",
    "-F",
    "--field",
    "-H",
    "--header",
    "-q",
    "--jq",
    "-t",
    "--template",
    "--input",
    "--hostname",
    "--cache",
    "-p",
    "--preview",
}
MERGE_PATH = re.compile(r"^/?(?:repos/)?(\S+?)/pulls/([^/\s]+)/merge/?$")
PR_URL = re.compile(r"^https://github\.com/([^/]+/[^/]+)/pull/(\d+)")
HEREDOC = re.compile(r"<<-?\s*(['\"]?)(\w+)\1[^\n]*\n(.*?)^\s*\2\s*$", re.S | re.M)


@dataclass
class Merge:
    repo: str | None  # owner/name, or None: the repo of `cwd`
    pr: str | None  # number, URL or branch; None: the current branch's PR
    cwd: str


class Unresolved(Exception):
    pass


def simple_commands(command: str) -> list[list[str]]:
    """The command's simple commands as word lists; heredoc bodies dropped."""
    command = HEREDOC.sub(lambda m: m.group(0).split("\n", 1)[0] + "\n", command)
    lex = shlex.shlex(command, posix=True, punctuation_chars=OPERATORS)
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    out, words, target = [], [], False
    for token in lex:
        if token and all(c in OPERATORS for c in token):
            if "<" in token or ">" in token:  # a redirection stays in its command
                if words and words[-1].isdigit():
                    words.pop()  # the fd in 2>&1, which the lexer splits off
                target = True
                continue
            if words:
                out.append(words)
            words, target = [], False
        elif target:
            target = False  # the redirection's file or fd
        else:
            words.append(token)
    if words:
        out.append(words)
    return out


def strip_prefix(words: list[str]) -> list[str]:
    """Drop what precedes the command word: keywords, VAR=x, timeout N, env, sudo."""
    i = 0
    while i < len(words):
        w = words[i]
        if w in PREFIX_WORDS or w in PREFIX_COMMANDS or re.match(r"^\w+=", w):
            i += 1
        elif w == "timeout":
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in ("-k", "-s", "--kill-after", "--signal") else 1
            i += 1  # the duration
        else:
            break
    return words[i:]


def pr_merge(args: list[str], cwd: str) -> Merge:
    repo = pr = None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-R", "--repo"):
            repo = args[i + 1] if i + 1 < len(args) else None
            i += 2
            continue
        if a.startswith("--repo="):
            repo = a.split("=", 1)[1]
        elif a in MERGE_VALUE_FLAGS:
            i += 2
            continue
        elif not a.startswith("-") and pr is None:
            pr = a
        i += 1
    return Merge(repo, pr, cwd)


def api_merge(args: list[str], cwd: str) -> Merge | None:
    method, path = None, None
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-X", "--method"):
            method = args[i + 1].upper() if i + 1 < len(args) else None
            i += 2
            continue
        if a.startswith("--method="):
            method = a.split("=", 1)[1].upper()
        elif a in API_VALUE_FLAGS:
            i += 2
            continue
        elif not a.startswith("-") and path is None:
            path = a
        i += 1
    match = MERGE_PATH.match(path or "")
    if method != "PUT" or not match:
        return None
    repo, pr = match.groups()
    return Merge(None if repo == "{owner}/{repo}" else repo, pr, cwd)


# For a command shlex cannot read (unbalanced quotes, or a heredoc body with an odd
# number of them, which the shell runs), whether its text names a merge.
MERGE_TEXT = re.compile(r"\bgh\s+pr\s+merge\b|/pulls/\S+/merge\b")


def is_merge(command: str, cwd: str) -> bool:
    """Whether the command merges a pull request; by MERGE_TEXT when it cannot be parsed."""
    try:
        return bool(merges(command, cwd))
    except ValueError:
        return bool(MERGE_TEXT.search(command))


def merges(command: str, cwd: str) -> list[Merge]:
    """Every PR merge the command runs, in order, with the directory it runs in."""
    found = []
    for words in simple_commands(command):
        words = strip_prefix(words)
        if len(words) == 2 and words[0] == "cd" and "$" not in words[1]:
            cwd = os.path.join(cwd, os.path.expanduser(words[1]))
        elif words[:3] == ["gh", "pr", "merge"]:
            found.append(pr_merge(words[3:], cwd))
        elif words[:2] == ["gh", "api"]:
            merge = api_merge(words[2:], cwd)
            if merge:
                found.append(merge)
    return found


def run_gh(cwd: str, *args: str) -> str:
    proc = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, check=False)
    if proc.returncode != 0:
        raise Unresolved(f"gh {' '.join(args[:3])}: {proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def resolve(merge: Merge) -> tuple[str, int]:
    """(owner/name, PR number), or Unresolved with the reason."""
    for value in (merge.repo, merge.pr):
        if value and "$" in value:
            raise Unresolved(
                f"cannot check `{value}`: write the repo and PR number literally so the"
                " merge guard can run ship's gate"
            )
    repo, pr = merge.repo, merge.pr
    if pr and (url := PR_URL.match(pr)):
        repo, pr = url.group(1), url.group(2)
    if not repo:
        if not os.path.isdir(merge.cwd):
            raise Unresolved(f"no directory {merge.cwd} to find the repo in")
        repo = run_gh(merge.cwd, "repo", "view", "--json", "nameWithOwner", "-q", ".nameWithOwner")
    if pr and pr.isdigit():
        return repo, int(pr)
    view = ["pr", "view", *([pr] if pr else []), "-R", repo, "--json", "number", "-q", ".number"]
    if pr is None:  # the current branch's PR: gh needs the checkout, not -R
        view = ["pr", "view", "--json", "number", "-q", ".number"]
    return repo, int(run_gh(merge.cwd, *view))


def check_failures(repo: str, sha: str) -> list[str]:
    """One message per status check on `sha` that has not passed."""
    problems = []
    runs = ih.rest(f"repos/{repo}/commits/{sha}/check-runs?per_page=100")["check_runs"]
    for run in runs:
        if run["status"] != "completed":
            problems.append(f"check '{run['name']}' is {run['status']}")
        elif run["conclusion"] not in ("success", "neutral", "skipped"):
            problems.append(f"check '{run['name']}' concluded {run['conclusion']}")
    for status in ih.rest(f"repos/{repo}/commits/{sha}/status")["statuses"]:
        if status["state"] != "success":
            problems.append(f"status '{status['context']}' is {status['state']}")
    return problems


def problems_for(merge: Merge) -> list[str]:
    try:
        repo, number = resolve(merge)
        pr, issues = check_pr.fetch(repo, number)
        found = check_pr.gate(pr, issues) + check_failures(repo, pr["head_sha"])
    except (Unresolved, ih.GhError, ValueError) as exc:
        return [str(exc)]
    return [f"{repo}#{number}: {p}" for p in found]


def decide(hook_input: dict) -> str | None:
    """The deny reason for this tool call, or None to let it through."""
    if hook_input.get("tool_name") != "Bash":
        return None
    command = (hook_input.get("tool_input") or {}).get("command") or ""
    if "merge" not in command:
        return None
    cwd = hook_input.get("cwd") or os.getcwd()
    try:
        found = merges(command, cwd)
    except ValueError as exc:
        if MERGE_TEXT.search(command):
            return f"merge guard could not parse the command ({exc}); not merging"
        return None
    problems = [p for merge in found for p in problems_for(merge)]
    if not problems:
        return None
    return (
        "ship's gate refuses this merge:\n"
        + "\n".join(f"- {p}" for p in problems)
        + "\nFix the PR (body sections, the tests its issue names, failing checks) and retry,"
        " or run /ship."
    )


def main() -> int:
    try:
        hook_input = json.load(sys.stdin)
    except json.JSONDecodeError:
        return 0
    reason = decide(hook_input)
    if reason:
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "PreToolUse",
                        "permissionDecision": "deny",
                        "permissionDecisionReason": reason,
                    }
                }
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
