import json
import logging
import os
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        return json.dumps(
            {
                "message": record.getMessage(),
                "context": getattr(record, "event_context", {}),
                "level": record.levelno * 10,
                "level_name": record.levelname,
                "channel": record.name,
                "datetime": datetime.fromtimestamp(record.created, UTC).isoformat(),
                "extra": {},
            },
            ensure_ascii=False,
        )


def setup_logging() -> logging.Logger:
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger = logging.getLogger("estatewatch")
    logger.handlers = [handler]
    logger.setLevel(logging.DEBUG if os.getenv("ESTATEWATCH_DEBUG") == "1" else logging.INFO)
    logger.propagate = False
    return logger
