import json
import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

SHARED = Path(os.environ.get("ESTATEWATCH_SHARED", Path(__file__).resolve().parents[3] / "shared"))


class RetryPolicy(BaseModel):
    max_attempts: int = Field(ge=1, le=10)
    max_wait_seconds: float = Field(ge=0, le=300)
    initial_delay_seconds: float = Field(default=0.5, ge=0, le=60)
    backoff_multiplier: float = Field(default=2, ge=1, le=10)
    jitter_seconds: float = Field(default=0.25, ge=0, le=60)
    max_elapsed_seconds: float = Field(default=300, gt=0, le=3600)


class QualityThresholds(BaseModel):
    min_listings: int = Field(default=0, ge=0)
    max_missing_price_rate: float = Field(default=0.8, ge=0, le=1)
    max_duplicate_rate: float = Field(default=0.5, ge=0, le=1)


class Source(BaseModel):
    code: str
    base_url: str
    entry_point: str
    enabled: bool
    worker_language: Literal["php", "python"]
    implementation_status: str
    extraction_strategy: str | None
    parser_version: str | None
    connect_timeout: float = Field(gt=0)
    read_timeout: float = Field(gt=0)
    request_delay_ms: int = Field(ge=0)
    max_pages: int = Field(ge=1)
    max_listings: int = Field(ge=1)
    retry: RetryPolicy
    quality: QualityThresholds = Field(default_factory=QualityThresholds)


def load_source(code: str) -> Source:
    entries = json.loads((SHARED / "source-configs/sources.json").read_text(encoding="utf-8"))
    for entry in entries:
        if entry["code"] == code:
            return Source.model_validate(entry)
    raise ValueError("unknown_source")


def bounded_setting(name: str, maximum: int) -> int:
    value = os.getenv(name) # get the value of the environment variable with the given name
    if not value:
        return maximum
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= maximum:
        raise ValueError(f"{name} must be between 1 and {maximum}")
    return int(value)
