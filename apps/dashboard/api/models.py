from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Source = Literal["vinci", "immoland", "century21", "remax", "tecnocasa", "mubawab"]
Language = Literal["php", "python"]
JobState = Literal["created", "queued", "running", "retry_scheduled", "succeeded", "partial", "blocked", "dead_lettered", "legacy"]
Severity = Literal["info", "warning", "error"]
TransactionType = Literal["sale", "rent", "short_term_rent", "unknown"]
PropertyType = Literal["apartment", "house", "villa", "duplex", "triplex", "penthouse", "land", "office",
                       "commercial_space", "warehouse", "industrial_property", "building", "farm", "other", "unknown"]
QualityField = Literal["price", "property_type", "locality", "external_id", "total_area"]
Count = Annotated[int, Field(ge=0)]
T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: Count
    limit: int
    offset: Count


class Pagination(BaseModel):
    limit: int = Field(default=25, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=1_000_000)


class TimeRange(BaseModel):
    hours: int = 168

    @field_validator("hours")
    @classmethod
    def supported_range(cls, hours):
        if hours not in (24, 168, 720, 2160, 0):
            raise ValueError("Choose 24, 168, 720 or 2160 hours, or 0 for all time")
        return hours


class ListingFilters(Pagination):
    model_config = ConfigDict(extra="forbid")
    source: Source | None = None
    q: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=120)
    transaction: TransactionType | None = None
    property_type: PropertyType | None = None
    price_min: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=3)
    price_max: Decimal | None = Field(default=None, ge=0, max_digits=16, decimal_places=3)
    area_min: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    area_max: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=3)
    seen_from: date | None = None
    seen_to: date | None = Field(default=None, lt=date.max)
    missing: QualityField | None = None
    price_changed: bool = False
    price_change_hours: Literal["24", "168", "720", "2160"] | None = None
    sort: Literal["last_seen", "first_seen", "title", "price", "area", "source"] = "last_seen"
    direction: Literal["asc", "desc"] = "desc"

    @model_validator(mode="after")
    def validate_ranges(self):
        for low, high in [(self.price_min, self.price_max), (self.area_min, self.area_max), (self.seen_from, self.seen_to)]:
            if low is not None and high is not None and low > high:
                raise ValueError("Range start must be less than or equal to its end")
        return self


class Listing(BaseModel):
    id: int
    source_code: Source
    title: str
    external_id: str | None
    reference: str | None
    url: str | None
    amount: str | None
    currency: str
    transaction_type: TransactionType | None
    property_type: PropertyType | None
    locality: str | None
    governorate: str | None
    total_area: float | None
    first_seen_at: datetime
    last_seen_at: datetime


class Snapshot(BaseModel):
    id: int
    seen_at: datetime
    amount: str | None
    content_hash: str
    record: dict[str, Any]


class ListingDetail(Listing):
    record: dict[str, Any]
    snapshots: Page[Snapshot]


class LogFilters(Pagination, TimeRange):
    model_config = ConfigDict(extra="forbid")
    source: Source | None = None
    job_id: str | None = Field(default=None, pattern=r"^[0-9a-f-]{36}$")
    correlation_id: str | None = Field(default=None, pattern=r"^(?:[0-9a-f]{32}|[0-9a-f-]{36})$")
    language: Language | None = None
    severity: Severity | None = None
    category: str | None = Field(default=None, pattern=r"^[a-z_]{1,64}$")
    http_status: int | None = Field(default=None, ge=100, le=599)
    quality: Literal["unexpected_empty", "rejected", "validation_failures", "duplicates"] | None = None


class RunEvent(BaseModel):
    id: str
    source_code: Source
    started_at: datetime
    finished_at: datetime | None
    status: str
    severity: Severity
    category: str | None
    job_id: str | None
    correlation_id: str | None
    worker_language: Language
    message: str
    metrics: dict[str, Any]
    artifacts: list[str]


class JobFilters(Pagination, TimeRange):
    model_config = ConfigDict(extra="forbid")
    source: Source | None = None
    state: JobState | None = None


class Job(BaseModel):
    id: str
    source_code: Source
    worker_language: Language
    correlation_id: str
    requested_at: datetime
    state: JobState
    category: str | None
    trigger: Literal["manual", "schedule", "replay"] | None
    scheduled_at: datetime | None
    published_at: datetime | None
    consumed_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None
    next_at: datetime | None
    queue_wait_ms: int | None
    execution_ms: int | None
    attempts: int
    attempt: int | None
    max_attempts: int | None
    retry_scheduled: bool
    publication_pending: bool
    replay_eligible: bool
    parent_job_id: str | None
    proxy_pool: str | None
    proxy_fault: str | None
    inserted: int | None
    updated: int | None
    unchanged: int | None
    rejected: int | None


class Attempt(BaseModel):
    attempt: int
    run_id: str
    started_at: datetime
    finished_at: datetime | None
    outcome: str
    category: str | None
    retry_not_before: datetime | None
    metrics: dict[str, Any]
    artifacts: list[str]


class JobDetail(Job):
    attempts_detail: list[Attempt]


class CollectionLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    max_pages: int = Field(ge=1, le=100)
    max_listings: int = Field(ge=1, le=1000)


PoolId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")]
LocalProxyId = Literal["proxy-a", "proxy-b", "proxy-c"]
ProxyFaultId = Literal["latency", "bandwidth", "reset"]


class ProxyFaultOption(BaseModel):
    id: ProxyFaultId
    label: str


class ManualJob(CollectionLimits):
    proxy_pool: PoolId | None = None
    proxy_fault: ProxyFaultId | None = None


class ScheduleChange(CollectionLimits):
    enabled: bool
    cron: str = Field(min_length=9, max_length=160, pattern=r"^[0-9*,/\- ]+$")


class ScheduleToggle(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool


class Replay(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    fix_verified: Literal[True]


class Receipt(BaseModel):
    job_id: str
    correlation_id: str | None = None
    outcome: str
    queue: str | None = None


class Schedule(BaseModel):
    source_code: Source
    enabled: bool
    cron: str
    timezone: str
    description: str
    max_pages: int
    max_listings: int
    overridden: bool
    next_slot: datetime | None
    last_scheduled_at: datetime | None
    last_scheduled_execution_at: datetime | None


class ScheduleEvent(BaseModel):
    source_code: Source
    occurrence: str
    outcome: str
    observed_at: datetime


class Scheduler(BaseModel):
    schedules: list[Schedule]
    events: list[ScheduleEvent]
    mode: Literal["disabled", "live", "fixture"] | None
    observed_at: datetime | None
    stale: bool


class SourceView(BaseModel):
    code: Source
    display_name: str
    entry_point: str
    worker_language: Language
    technology: str
    extraction_strategy: str
    enabled: bool
    implementation_status: str
    max_pages: int
    max_listings: int
    proxy_pools: list[str] = Field(default_factory=list)
    fixture_proxy_pools: list[str] = Field(default_factory=list)
    proxy_faults: list[ProxyFaultOption] = Field(default_factory=list)
    toxiproxy_ready: bool = False
    listing_count: Count
    last_run_at: datetime | None
    last_status: str | None
    last_success_at: datetime | None
    success_rate: float | None
    average_duration_ms: float | None
    last_duration_ms: int | None
    recent_durations_ms: list[int]
    schedule: Schedule
    recent_errors: list[RunEvent]


class Queue(BaseModel):
    name: str
    language: Language
    kind: Literal["main", "retry", "dead"]
    ready: int | None
    unacknowledged: int | None
    consumers: int | None
    state: str


class Broker(BaseModel):
    connected: bool
    checked_at: datetime
    management_url: str
    worker_consumers: int | None
    retry_messages: int | None
    dead_messages: int | None
    queues: list[Queue]


class Bucket(BaseModel):
    bucket: datetime
    inserted: int | None
    updated: int | None
    runs: int


class Overview(BaseModel):
    observed_at: datetime
    total_listings: int
    inserted: int | None
    updated: int | None
    success: int
    partial: int
    failed: int
    blocked: int
    avg_duration_ms: float | None
    queued: int
    running: int
    retry_scheduled: int
    dead_lettered: int
    broker: Broker
    activity: list[Bucket]
    sources: list[SourceView]
    failures: list[RunEvent]


class QualitySource(BaseModel):
    source_code: Source
    total: int
    last_seen_at: datetime | None
    missing_percent: dict[str, float | None]
    rejected: int | None
    validation_failures: int | None
    validation_failure_rate: float | None
    duplicates: int | None
    unexpected_empty: int | None
    price_changes: int


class Quality(BaseModel):
    sources: list[QualitySource]


class ProxyView(BaseModel):
    id: str
    endpoint: str
    health: str
    authentication: str
    average_latency_ms: float | None
    successes: int
    failures: int
    consecutive_failures: int
    cooldown_until: datetime | None
    last_check_at: datetime | None


class ProxyPoolEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    route_ids: list[LocalProxyId] = Field(min_length=2, max_length=3)
    revision: int | None = Field(default=None, ge=1)

    @field_validator("route_ids")
    @classmethod
    def unique_routes(cls, routes):
        if len(set(routes)) != len(routes):
            raise ValueError("Choose each route once")
        return routes


class ProxyPoolView(BaseModel):
    id: PoolId
    route_ids: list[str]
    fixture_only: bool
    revision: int | None
