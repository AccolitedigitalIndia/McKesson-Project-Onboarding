"""Load src/app/data/facts.yaml into PostgreSQL (local convenience wrapper).

    cd services/fact-catalog-service
    poetry run alembic upgrade head
    poetry run python scripts/seed_facts.py [--file PATH]

This service uses `package-mode = false`, so `app` is not installed in the venv;
this wrapper puts `src/` on the path, then runs the same entry point as
`python -m app.seed` (which is what the Docker image runs, with PYTHONPATH set).
See `app/seed.py` for the loader's rules. Reads DATABASE_URL from the environment or `.env`.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from app.seed import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
