export type SourceCode = 'vinci' | 'immoland' | 'century21' | 'remax' | 'tecnocasa' | 'mubawab'
export type Page<T> = { items: T[]; total: number; offset: number; limit: number }
export type Metrics = Record<string, unknown>
export type RunEvent = {
  id: string; source_code: SourceCode; started_at: string; finished_at: string | null
  status: string; severity: string; category: string | null; job_id: string | null
  correlation_id: string | null; worker_language: string; message: string; metrics: Metrics; artifacts: string[]
}
export type Schedule = {
  source_code: SourceCode; enabled: boolean; cron: string; timezone: string; description: string
  max_pages: number; max_listings: number; overridden: boolean; next_slot: string | null; last_scheduled_at: string | null
  last_scheduled_execution_at: string | null
}
export type Scheduler = {
  schedules: Schedule[]; mode: string | null; observed_at: string | null; stale: boolean
  events: { source_code: SourceCode; occurrence: string; outcome: string; observed_at: string }[]
}
export type Source = {
  code: SourceCode; display_name: string; entry_point: string; worker_language: string; technology: string
  extraction_strategy: string; enabled: boolean; implementation_status: string; max_pages: number; max_listings: number
  proxy_pools: string[]; fixture_proxy_pools: string[]
  proxy_faults: { id: string; label: string }[]; toxiproxy_ready: boolean
  listing_count: number; last_run_at: string | null; last_status: string | null; last_success_at: string | null
  success_rate: number | null; average_duration_ms: number | null; last_duration_ms: number | null
  schedule: Schedule; recent_errors: RunEvent[]; recent_durations_ms: number[]
}
export type Queue = {
  name: string; language: string; kind: string; ready: number | null; unacknowledged: number | null
  consumers: number | null; state: string
}
export type Broker = {
  connected: boolean; checked_at: string; management_url: string; worker_consumers: number | null
  retry_messages: number | null; dead_messages: number | null; queues: Queue[]
}
export type Bucket = { bucket: string; inserted: number | null; updated: number | null; runs: number }
export type Overview = {
  observed_at: string; total_listings: number; inserted: number | null; updated: number | null
  success: number; partial: number; failed: number; blocked: number; avg_duration_ms: number | null
  queued: number; running: number; retry_scheduled: number; dead_lettered: number
  broker: Broker; activity: Bucket[]; sources: Source[]; failures: RunEvent[]
}
export type Listing = {
  id: number; source_code: SourceCode; title: string; external_id: string | null; reference: string | null
  url: string | null; amount: string | null; currency: string; transaction_type: string | null
  property_type: string | null; locality: string | null; governorate: string | null; total_area: number | null
  first_seen_at: string; last_seen_at: string
}
export type CanonicalRecord = {
  title: string; description: string | null; property_type: string | null; usage_type: string | null
  pricing: Record<string, unknown>; location: Record<string, unknown>; dimensions: Record<string, unknown>
  composition: Record<string, unknown>; characteristics: Record<string, unknown>; amenities: string[]
  media: { cover_image_url: string | null; image_urls: (string | null)[] }
  metadata: { validation_warnings: string[] }
}
export type Snapshot = { id: number; seen_at: string; amount: string | null; content_hash: string; record: CanonicalRecord }
export type ListingDetail = Listing & { record: CanonicalRecord; snapshots: Page<Snapshot> }
export type Job = {
  id: string; source_code: SourceCode; worker_language: string; correlation_id: string; requested_at: string
  state: string; category: string | null; trigger: string | null; scheduled_at: string | null; published_at: string | null
  consumed_at: string | null; started_at: string | null; finished_at: string | null; next_at: string | null
  queue_wait_ms: number | null; execution_ms: number | null; attempts: number; attempt: number | null
  max_attempts: number | null; retry_scheduled: boolean; publication_pending: boolean; replay_eligible: boolean
  parent_job_id: string | null; inserted: number | null; updated: number | null; unchanged: number | null; rejected: number | null
  proxy_pool: string | null
  proxy_fault: string | null
}
export type Attempt = {
  attempt: number; run_id: string; started_at: string; finished_at: string | null; retry_not_before: string | null
  outcome: string; category: string | null; metrics: Metrics; artifacts: string[]
}
export type JobDetail = Job & { attempts_detail: Attempt[] }
export type Receipt = { job_id: string; correlation_id: string | null; outcome: string; queue: string | null }
export type Proxy = {
  id: string; endpoint: string; health: string; authentication: string; average_latency_ms: number | null
  successes: number; failures: number; consecutive_failures: number; cooldown_until: string | null; last_check_at: string | null
}

export type ProxyPool = {
  id: string; route_ids: string[]; fixture_only: boolean; revision: number | null
}
export type Quality = { sources: {
  source_code: SourceCode; total: number; last_seen_at: string | null; missing_percent: Record<string, number | null>
  rejected: number | null; validation_failures: number | null; validation_failure_rate: number | null
  duplicates: number | null; unexpected_empty: number | null; price_changes: number
}[] }
