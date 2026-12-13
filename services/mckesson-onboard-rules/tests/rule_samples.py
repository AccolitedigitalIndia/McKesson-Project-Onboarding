"""Rule text used by the tests."""

from pathlib import Path

SEED = Path(__file__).resolve().parents[1] / "src" / "onboard_rules" / "seed"


def seed_text(name: str) -> str:
    return next(SEED.glob(f"*/{name}.md")).read_text(encoding="utf-8")


def rule_text(rule_id: str = "test-path", threshold: str = "$20,000,000") -> str:
    """A small valid rule based on the monitored-path sample, under a new id."""
    return (
        seed_text("monitored-path")
        .replace("id: monitored-path", f"id: {rule_id}")
        .replace("Monitored path for large accounts", f"Test rule {rule_id}")
        .replace("$20,000,000", threshold)
    )
