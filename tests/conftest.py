import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEPS = ("align", "backlog-review", "decompose", "handoff", "next-issue", "plan-issues", "ship")
for step in STEPS:
    sys.path.insert(0, str(ROOT / "skills" / step))
sys.path.insert(0, str(Path(__file__).resolve().parent))
