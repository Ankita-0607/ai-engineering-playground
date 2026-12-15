"""Make Project 4 importable (and, through it, Projects 2 and 3). This project reuses them.

Named differently from 04-ai-agents/_paths.py so the two never shadow each other
when pytest puts both folders on sys.path."""

import sys
from pathlib import Path

P4 = Path(__file__).resolve().parent.parent / "04-ai-agents"
if str(P4) not in sys.path:
    sys.path.insert(0, str(P4))

import _paths  # noqa: E402, F401  (Project 4's: adds Projects 2 and 3)
