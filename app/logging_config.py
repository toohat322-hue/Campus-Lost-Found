"""Structured JSON logging: one JSON object per line on stdout.

Docker stores stdout; Grafana Alloy reads it and sends it to Loki, where we
can filter on the "level" field. Extra fields are passed like this:
    log.info("Item reported", extra={"fields": {"item_id": 12}})
Never log `contact` or `secret_detail` (privacy).
"""
import json
import logging
import sys
from datetime import datetime, timezone

LOGGER_NAME = "lostfound"


class JsonFormatter(logging.Formatter):
    def format(self, record):
        timestamp = datetime.fromtimestamp(record.created, timezone.utc)
        entry = {
            "timestamp": timestamp.strftime("%Y-%m-%dT%H:%M:%S.") + f"{int(record.msecs):03d}Z",
            "level": record.levelname,          # INFO / WARNING / ERROR
            "logger": record.name,
            "message": record.getMessage(),
        }
        entry.update(getattr(record, "fields", {}))   # our extra fields
        if record.exc_info:                            # stack trace for errors
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging():
    """Configure the 'lostfound' logger once and return it."""
    logger = logging.getLogger(LOGGER_NAME)
    if not logger.handlers:                     # avoid duplicate handlers (tests call create_app many times)
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
        logger.propagate = False                # don't print a second, plain-text copy
    return logger
