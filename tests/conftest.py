import sys
from pathlib import Path

# The engine lives in rule-engine/ (package `live`); make it importable from here.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "rule-engine"))
