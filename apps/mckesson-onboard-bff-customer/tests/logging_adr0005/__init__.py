"""ADR-0005 logging tests (mckesson_logging package + its wiring into bff-customer).

Everything under this directory is self-contained so it can be reviewed, or skipped, on its own:
    pytest tests/logging_adr0005            # just these
    pytest --ignore=tests/logging_adr0005   # everything else

They live in bff-customer (not in packages/python/mckesson-onboard-logging) so the existing CI test
step runs them
without a pipeline or pyproject change. `tests/__init__.py` sets LOG_TO_FILE=false, so none of
these write to the repo-root logs/ folder unless a test opts in with a tmp_path.
"""
