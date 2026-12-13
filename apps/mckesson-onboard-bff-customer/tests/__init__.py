"""Tests never write the shared repo-root logs/ file (mckesson_logging.config.log_file_path)."""

import os

os.environ.setdefault("LOG_TO_FILE", "false")
