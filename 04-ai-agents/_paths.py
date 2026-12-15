"""Make Project 2 and Project 3 modules importable (this project reuses them)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for project in ("02-tool-calling", "03-rag"):
    if str(ROOT / project) not in sys.path:
        sys.path.insert(0, str(ROOT / project))
