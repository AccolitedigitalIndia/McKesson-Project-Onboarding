"""Make the skill's scripts importable.

Run: python -m pytest .claude/skills/document-validation/tests
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
