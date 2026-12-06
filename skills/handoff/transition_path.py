#!/usr/bin/env python3
"""Reserve the next transition file and print its path.

The file is the first free name among `HHMMSS.md`, `HHMMSS-2.md`, `HHMMSS-3.md`, ... in
`<root>/.workspace/transitions/<YYYY-MM-DD>/`, by the UTC clock, created empty and exclusively:
a name another handoff or the compaction hook already holds is never replaced, even when
both write in the same second. The caller then writes the handoff into the printed path.

    transition_path.py [--root <project root>]   # default: the current directory
"""

from __future__ import annotations

import argparse
import os
from datetime import datetime, timezone
from pathlib import Path


def reserve(root: Path, now: datetime) -> Path:
    """Create the first free transition file for `now` under `root` and return its path."""
    directory = root / ".workspace" / "transitions" / now.strftime("%Y-%m-%d")
    directory.mkdir(parents=True, exist_ok=True)
    stem = now.strftime("%H%M%S")
    k = 1
    while True:
        path = directory / (f"{stem}.md" if k == 1 else f"{stem}-{k}.md")
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            return path
        except FileExistsError:
            k += 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", type=Path, default=Path("."))
    args = ap.parse_args(argv)
    print(reserve(args.root, datetime.now(timezone.utc)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
