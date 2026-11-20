"""Tests never write the shared repo-root logs/ file (onboard_logging.config.log_file_path)."""

import os

os.environ.setdefault("LOG_TO_FILE", "false")
