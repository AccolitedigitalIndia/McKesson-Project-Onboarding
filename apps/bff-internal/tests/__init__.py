"""Tests never write the shared repo-root logs/ file (onboard_logging.config.log_file_path)."""

import os

os.environ.setdefault("LOG_TO_FILE", "false")
# `app.main` builds the app when it is imported (at collection, before any fixture runs), and
# SESSION_BACKEND defaults to db, which needs a database and keys. The suite runs on the in-process
# login (the local mock federation), allowed only in local development; the db-mode tests put the
# database session backend on the app themselves. Assigned, not defaulted: a developer's own
# SESSION_BACKEND=db must not reach the suite.
os.environ["ENVIRONMENT"] = "development"
os.environ["SESSION_BACKEND"] = "memory"
for _name in (
    "SESSION_REFRESH_TOKEN_KEYS",
    "SERVICE_TOKEN_PRIVATE_KEY_PEM",
    "SERVICE_TOKEN_KID",
    "SIGNIN_GATEWAY",
    "STAFF_PENDING_URL",
):
    os.environ.pop(_name, None)
