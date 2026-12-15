"""Make Project 3 (DocsQA) importable: this project evaluates and guards it.

Named differently from the other projects' path helpers so they never shadow
each other when pytest puts every project folder on sys.path."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
P3 = ROOT / "03-rag"
if str(P3) not in sys.path:
    sys.path.insert(0, str(P3))
