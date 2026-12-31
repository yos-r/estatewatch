import { Fragment, useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowRight, ChevronDown, Filter, Radio, RefreshCw, RotateCcw } from 'lucide-react'
import type { Broker, Job, JobDetail, Page, Proxy, Quality as QualityData, Receipt, RunEvent } from './types'
import { ProxyPools } from './ProxyPools'
import { Badge, Empty, External, Fields, Json, Notice, Pager, Panel, ResourceView, SOURCE_NAMES, SourceSelect, Table,
  label, ms, number, percent, query, request, timestamp, useResource } from './ui'

const JOB_STATES = ['created', 'queued', 'running', 'retry_scheduled', 'succeeded', 'partial', 'blocked', 'dead_lettered', 'legacy']
const jobLink = (id: string) => `#jobs?id=${id}`
const logLink = (values: Record<string, string>) => `#logs${query(values)}`

export function Jobs({ hours, params }: { hours: number; params: URLSearchParams }) {
  const id = params.get('id')
  const base = { source: params.get('source'), state: params.get('state') }
  const response = useResource<Page<Job>>(`/api/jobs${query({ ...base, hours, offset: params.get('offset') })}`, 12000)
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const form = new FormData(event.currentTarget)
    window.location.hash = 'jobs' + query({ source: String(form.get('source') ?? ''), state: String(form.get('state') ?? '') })
  }
  return <>
    {id && <JobView key={id} id={id} close={`#jobs${query({ ...base, offset: params.get('offset') })}`} onReplay={response.refresh} />}
    <Panel title="Job history">
      <form key={query(base)} className="filter-row" onSubmit={apply}>
        <label>Source<SourceSelect name="source" defaultValue={base.source ?? ''} /></label>
        <label>State<select name="state" defaultValue={base.state ?? ''}><option value="">All states</option>
          {JOB_STATES.map(state => <option key={state} value={state}>{label(state)}</option>)}</select></label>
        <button type="submit"><Filter size={14} />Apply filters</button>
      </form>
      <ResourceView value={response}>{data => <>
        {data.items.length ? <Table columns={['Job / correlation', 'Source / worker', 'Trigger', 'Requested · UTC', 'Queue wait', 'Execution', 'State', 'Attempts', 'Next retry · UTC', 'New / upd. / same / rej.']}>
          {data.items.map(item => <tr key={item.id} className={item.id === id ? 'selected-row' : ''}>
            <td><a className="mono" title={item.id} href={`#jobs${query({ ...base, id: item.id, offset: params.get('offset') })}`}>{item.id.slice(0, 12)}…</a>
              <small className="mono muted" title={item.correlation_id}>{item.correlation_id.slice(0, 12)}…</small></td>
            <td>{SOURCE_NAMES[item.source_code]}<small className="mono muted">{item.worker_language}</small></td>
            <td>{item.trigger ?? '—'}</td><td className="mono">{timestamp(item.requested_at)}</td>
            <td className="mono">{ms(item.queue_wait_ms)}</td><td className="mono">{ms(item.execution_ms)}</td>
            <td><Badge value={item.state} />{item.publication_pending && <small className="muted">dispatch pending</small>}</td>
            <td className="mono">{item.attempts}{item.max_attempts ? ` / ${item.max_attempts}` : ''}</td>
            <td className="mono">{timestamp(item.next_at)}</td>
            <td className="mono">{[item.inserted, item.updated, item.unchanged, item.rejected].map(number).join(' / ')}</td>
          </tr>)}</Table> : <Empty />}
        <Pager page={data} onOffset={offset => { window.location.hash = 'jobs' + query({ ...base, id, offset }) }} />
      </>}</ResourceView>
    </Panel>
  </>
}

function JobView({ id, close, onReplay }: { id: string; close: string; onReplay: () => void }) {
  const response = useResource<JobDetail>(`/api/jobs/${encodeURIComponent(id)}`, 10000)
  const [fix, setFix] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [receipt, setReceipt] = useState<Receipt>()
  async function replay(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      setReceipt(await request<Receipt>(`/api/jobs/${encodeURIComponent(id)}/replay`, 'POST', { fix_verified: fix }))
      onReplay()
    } catch (failure) {
      setError((failure as Error).message)
    } finally { setBusy(false) }
  }
  return <Panel title="Job details" actions={<a className="button" href={close}>Close details</a>}>
    <ResourceView value={response}>{data => <>
      <div className="panel-body stack">
        <Fields items={[
          ['Job ID', <span className="mono">{data.id}</span>], ['Correlation ID', <span className="mono">{data.correlation_id}</span>],
          ['Source / worker', `${SOURCE_NAMES[data.source_code]} / ${data.worker_language}`], ['Trigger', data.trigger],
          ['Proxy pool', data.proxy_pool ?? 'Worker default'],
          ['Toxiproxy fault', data.proxy_fault ?? 'None'],
          ['Execution state', <Badge value={data.state} />], ['Failure classification', data.category && label(data.category)],
          ['Requested · UTC', <span className="mono">{timestamp(data.requested_at)}</span>], ['Scheduled · UTC', <span className="mono">{timestamp(data.scheduled_at)}</span>],
          ['Last publication · UTC', <span className="mono">{timestamp(data.published_at)}</span>],
          ['Consumed · UTC', <span className="mono">{timestamp(data.consumed_at)}</span>],
          ['Next retry · UTC', <span className="mono">{timestamp(data.next_at)}</span>],
          ['Retry eligibility', data.retry_scheduled ? 'Retry scheduled' : data.state === 'running' ? 'Evaluated on failure' : 'No retry scheduled'],
          ['Replay eligibility', data.replay_eligible ? 'Eligible with verified fix' : 'Unavailable'],
          ['Parent job', data.parent_job_id && <a className="mono" href={jobLink(data.parent_job_id)}>{data.parent_job_id}</a>],
        ]} />
        <a className="external" href={logLink({ job_id: id })}>Open job diagnostics <ArrowRight size={14} /></a>
        {data.replay_eligible && <form className="form-row" onSubmit={replay}>
          <label className="checkbox"><input type="checkbox" checked={fix} onChange={event => setFix(event.currentTarget.checked)} />I verified the fix for this failure</label>
          <button type="submit" className="primary" disabled={!fix || busy || !!receipt}><RotateCcw size={14} />{busy ? 'Publishing…' : 'Replay job'}</button>
        </form>}
        {receipt && <Notice>Replay publication <Badge value={receipt.outcome} /> · <a className="mono" href={jobLink(receipt.job_id)}>{receipt.job_id}</a></Notice>}
        {error && <Notice error>{error}</Notice>}
      </div>
      {data.attempts_detail.length ? <Table columns={['Attempt', 'Run ID', 'Started · UTC', 'Finished · UTC', 'Proxy route', 'Outcome', 'Classification', 'Diagnostics']}>
        {data.attempts_detail.map(item => <tr key={item.attempt}>
          <td className="mono">{item.attempt}</td><td className="mono">{item.run_id}</td>
          <td className="mono">{timestamp(item.started_at)}</td><td className="mono">{timestamp(item.finished_at)}</td>
          <td className="mono">{typeof item.metrics.proxy_id === 'string' ? item.metrics.proxy_id : '—'}</td>
          <td><Badge value={item.outcome} /></td><td>{item.category ? label(item.category) : '—'}</td>
          <td><details><summary>Run details</summary><Json value={{ ...item.metrics, artifacts: item.artifacts, retry_not_before: item.retry_not_before }} /></details></td>
        </tr>)}</Table> : <Empty>No execution attempts have been recorded.</Empty>}
    </>}</ResourceView>
  </Panel>
}

export function Queues() {
  const response = useResource<Broker>('/api/broker', 10000)
  return <ResourceView value={response}>{broker => <>
    <Panel title={<><Radio size={16} /> RabbitMQ management</>} actions={<External href={broker.management_url}>Open management console</External>}>
      <div className="panel-body stack">
        <Fields items={[
          ['Connectivity', <Badge value={broker.connected ? 'connected' : 'unavailable'} />],
          ['Checked · UTC', <span className="mono">{timestamp(broker.checked_at)}</span>],
          ['Main queue consumers', <span className="mono">{number(broker.worker_consumers)}</span>],
          ['Retry queue messages', <span className="mono">{number(broker.retry_messages)}</span>],
          ['Dead-letter queue messages', <span className="mono">{number(broker.dead_messages)}</span>],
        ]} />
        <p className="note">Consumer counts measure active subscriptions. Queue metrics do not report individual worker process health.</p>
      </div>
    </Panel>
    {!broker.connected && <Notice>Queue metrics are unavailable while the RabbitMQ management API is unreachable.</Notice>}
    {['main', 'retry', 'dead'].map(kind => <Panel key={kind} title={{ main: 'Worker queues', retry: 'Retry queues', dead: 'Dead-letter queues' }[kind]}>
      <Table columns={['Queue', 'Language', 'State', 'Ready', 'Unacknowledged', 'Consumers']}>
        {broker.queues.filter(queue => queue.kind === kind).map(queue => <tr key={queue.name}>
          <td className="mono">{queue.name}</td><td className="mono">{queue.language}</td><td><Badge value={queue.state} /></td>
          <td className="mono">{number(queue.ready)}</td><td className="mono">{number(queue.unacknowledged)}</td>
          <td className="mono">{number(queue.consumers)}</td>
        </tr>)}
      </Table>
    </Panel>)}
  </>}</ResourceView>
}

export function Proxies() {
  const response = useResource<Proxy[]>('/api/proxies', 15000)
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  async function probe(id: string) {
    setBusy(id)
    setError('')
    try {
      await request<Proxy>(`/api/proxies/${id}/probe`, 'POST')
      response.refresh()
    } catch (failure) {
      setError((failure as Error).message)
    } finally { setBusy('') }
  }
  return <>
    <Notice>Probes route through the configured local Squid service to the EstateWatch playground. Public egress IP rotation is unverified. Probe counts and latency cover this dashboard process.</Notice>
    {error && <Notice error>{error}</Notice>}
    <ProxyPools />
    <Panel title="Local proxy routes">
      <ResourceView value={response}>{data => <Table columns={['Proxy ID', 'Endpoint', 'Health', 'Authentication', 'Avg. probe', 'Success / failure', 'Consec. failures', 'Cooldown until · UTC', 'Last check · UTC', 'Action']}>
        {data.map(item => <tr key={item.id}>
          <td className="mono">{item.id}</td><td className="mono">{item.endpoint}</td><td><Badge value={item.health} /></td>
          <td><Badge value={item.authentication} /></td><td className="mono">{ms(item.average_latency_ms)}</td>
          <td className="mono">{item.successes} / {item.failures}</td><td className="mono">{item.consecutive_failures}</td>
          <td className="mono">{timestamp(item.cooldown_until)}</td><td className="mono">{timestamp(item.last_check_at)}</td>
          <td><button type="button" disabled={!!busy || !!item.cooldown_until} onClick={() => void probe(item.id)}>
            <RefreshCw size={13} />{busy === item.id ? 'Checking…' : 'Test route'}</button></td>
        </tr>)}
      </Table>}</ResourceView>
    </Panel>
  </>
}

const LOG_FIELDS = ['source', 'job_id', 'correlation_id', 'language', 'severity', 'category', 'http_status', 'quality']
export function Logs({ params, hours }: { params: URLSearchParams; hours: number }) {
  const filters = Object.fromEntries(LOG_FIELDS.flatMap(key => params.has(key) ? [[key, params.get(key)!]] : []))
  const [expanded, setExpanded] = useState<string | null>(null)
  const [auto, setAuto] = useState(true)
  const values = { ...filters, offset: params.get('offset'), hours }
  const response = useResource<Page<RunEvent>>('/api/logs' + query(values), auto ? 12000 : 0)
  function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    window.location.hash = 'logs' + query({ ...filters, ...Object.fromEntries([...new FormData(event.currentTarget)].map(([key, value]) => [key, String(value)])) })
  }
  return <>
    <Panel title="Log filters" actions={<div className="actions">
      <label className="checkbox"><input type="checkbox" checked={auto} onChange={event => setAuto(event.currentTarget.checked)} />Auto-refresh</label>
      <button type="button" onClick={response.refresh}><RefreshCw size={14} />Refresh</button></div>}>
      <form key={query(filters)} className="filters" onSubmit={apply}>
        <div className="filter-grid">
          <label>Source<SourceSelect name="source" defaultValue={filters.source ?? ''} /></label>
          <label>Language<select name="language" defaultValue={filters.language ?? ''}><option value="">All workers</option><option value="php">PHP</option><option value="python">Python</option></select></label>
          <label>Severity<select name="severity" defaultValue={filters.severity ?? ''}><option value="">Any severity</option>
            {['info', 'warning', 'error'].map(item => <option key={item}>{item}</option>)}</select></label>
          <label>Classification<input name="category" placeholder="e.g. parsing_failure" defaultValue={filters.category} pattern="[a-z_]{1,64}" /></label>
          <label>HTTP status<input name="http_status" type="number" min="100" max="599" defaultValue={filters.http_status} /></label>
          <label>Quality signal<select name="quality" defaultValue={filters.quality ?? ''}><option value="">Any signal</option>
            {['unexpected_empty', 'rejected', 'validation_failures', 'duplicates'].map(item => <option key={item} value={item}>{label(item)}</option>)}</select></label>
          <label className="span-2">Job ID<input className="mono" name="job_id" defaultValue={filters.job_id} maxLength={36} /></label>
          <label className="span-2">Correlation ID<input className="mono" name="correlation_id" defaultValue={filters.correlation_id} maxLength={36} /></label>
        </div>
        <div className="form-row"><button type="submit" className="primary"><Filter size={14} />Apply filters</button><a href="#logs" className="button">Reset</a></div>
      </form>
    </Panel>
    <Panel title="Persisted execution events">
      <ResourceView value={response}>{data => <>
        {data.items.length ? <Table columns={['Timestamp · UTC', 'Source / worker', 'Severity', 'Message', 'HTTP statuses', 'Job ID', 'Details']}>
          {data.items.map(item => <Fragment key={item.id}>
            <tr><td className="mono">{timestamp(item.finished_at ?? item.started_at)}</td>
              <td>{SOURCE_NAMES[item.source_code]}<small className="muted mono">{item.worker_language}</small></td>
              <td><Badge value={item.severity} /></td><td>{item.message}</td>
              <td className="mono">{item.metrics.statuses ? Object.keys(item.metrics.statuses).join(', ') || '—' : '—'}</td>
              <td>{item.job_id ? <a className="mono" title={item.job_id} href={jobLink(item.job_id)}>{item.job_id.slice(0, 12)}…</a> : '—'}</td>
              <td><button type="button" aria-expanded={expanded === item.id} onClick={() => setExpanded(expanded === item.id ? null : item.id)}>
                <ChevronDown size={14} />JSON {item.artifacts.length ? `· ${item.artifacts.length} artifacts` : ''}</button></td></tr>
            {expanded === item.id && <tr className="detail-row"><td colSpan={7}><Json value={item} />
              {item.artifacts.length > 0 && <p className="note">Artifact files under <code>var/browser/{item.source_code}/{item.id}/</code></p>}</td></tr>}
          </Fragment>)}
        </Table> : <Empty />}
        <Pager page={data} onOffset={offset => { window.location.hash = 'logs' + query({ ...filters, offset }) }} />
      </>}</ResourceView>
    </Panel>
  </>
}

export function Quality({ hours }: { hours: number }) {
  const response = useResource<QualityData>(`/api/quality?hours=${hours}`, 20000)
  return <ResourceView value={response}>{data => <>
    <Panel title="Collection quality">
      <Table columns={['Source', 'Rejected', 'Validation failures', 'Validation failure rate', 'Duplicate observations', 'Abnormal empty runs', 'Price changes', 'Last observed · UTC']}>
        {data.sources.map(item => <tr key={item.source_code}>
          <td>{SOURCE_NAMES[item.source_code]}</td>
          {([['rejected', item.rejected], ['validation_failures', item.validation_failures]] as const).map(([key, value]) =>
            <td className="mono" key={key}>{value ? <a href={logLink({ source: item.source_code, quality: key })}>{number(value)}</a> : number(value)}</td>)}
          <td className="mono">{percent(item.validation_failure_rate)}</td>
          {([['duplicates', item.duplicates], ['unexpected_empty', item.unexpected_empty]] as const).map(([key, value]) =>
            <td className="mono" key={key}>{value ? <a href={logLink({ source: item.source_code, quality: key })}>{number(value)}</a> : number(value)}</td>)}
          <td className="mono">{item.price_changes ? <a href={`#listings${query({ source: item.source_code, price_changed: true, price_change_hours: hours || null })}`}>{number(item.price_changes)}</a> : '0'}</td>
          <td className="mono">{timestamp(item.last_seen_at)}</td>
        </tr>)}
      </Table>
      <div className="panel-body"><p className="note">Run indicators use the selected time range. Price changes count persisted snapshot transitions, including transitions to or from an unknown price.</p></div>
    </Panel>
    <Panel title="Field completeness" actions={<span className="muted">Current stored listings · percentage missing</span>}>
      <Table columns={['Source', 'Sample', 'Price', 'Property type', 'Locality', 'External ID', 'Total area']}>
        {data.sources.map(item => <tr key={item.source_code}><td>{SOURCE_NAMES[item.source_code]}</td><td className="mono">{number(item.total)}</td>
          {['price', 'property_type', 'locality', 'external_id', 'total_area'].map(key => {
            const value = item.missing_percent[key]
            return <td key={key} className="mono">{value ? <a className="quality-rate" href={`#listings?source=${item.source_code}&missing=${key}`}>
              <i style={{ width: `${value}%` }} aria-hidden="true" /><span>{percent(value)}</span></a> : percent(value)}</td>
          })}
        </tr>)}
      </Table>
    </Panel>
  </>}</ResourceView>
}
