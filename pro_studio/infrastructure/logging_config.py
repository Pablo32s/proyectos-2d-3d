"""Rotating file + stderr logger for the Pro layer (kept separate from Free's logger)."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

LOGGER_NAME = "pro_studio"


def configure_pro_logger(log_path: Path) -> logging.Logger:
    """Create/refresh the isolated `pro_studio` logger writing to its own rotating file."""
    resolved = Path(log_path).resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for handler in list(logger.handlers):
        logger.removeHandler(handler)
        try:
            handler.close()
        except Exception:
            pass

    file_handler = RotatingFileHandler(
        resolved, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8", delay=True
    )
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler(sys.stderr)
    stream_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    logger.addHandler(stream_handler)
    return logger
