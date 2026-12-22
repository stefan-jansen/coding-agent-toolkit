"""State a floating window remembers in a JSON file.

Loading never fails. A missing, unreadable or corrupt file, or a field of the
wrong type, falls back to the default for that field, so a bad state file can
cost a remembered position but never the widget starting.
"""

import json
import os
import tempfile
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import TypeVar


def is_number(value) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


@dataclass
class WindowState:
    collapsed: bool = False
    x: int | None = None
    y: int | None = None
    width: int | None = None
    height: int | None = None

    @classmethod
    def valid(cls, name: str, value) -> bool:
        if name == "collapsed":
            return isinstance(value, bool)
        whole = isinstance(value, int) and not isinstance(value, bool)
        return value is None or (whole and (value > 0 or name in ("x", "y")))


S = TypeVar("S", bound=WindowState)


def config_path(app: str) -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config"
    return Path(base) / app / "state.json"


def load(cls: type[S], path: Path) -> S:
    state = cls()
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return state
    if not isinstance(data, dict):
        return state
    for f in fields(cls):
        if f.name in data and cls.valid(f.name, data[f.name]):
            value = data[f.name]
            setattr(state, f.name, float(value) if f.type is float else value)
    return state


def save(state: WindowState, path: Path) -> None:
    """Write atomically: a crash mid-write leaves the previous file intact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".state-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(asdict(state), fh, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
