import { useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowRight, ChevronRight, Play, Save } from 'lucide-react'
import type { Receipt, Schedule, Scheduler as SchedulerData, Source } from './types'
import { Badge, Empty, External, Fields, Notice, Panel, ResourceView, SOURCE_NAMES, Table, ms, number, percent, request, timestamp, useResource } from './ui'

function SourceControls({ source, onSaved }: { source: Source; onSaved: () => void }) {
  const hasPools = source.proxy_pools.length > 0
  const hasFixturePools = source.fixture_proxy_pools.length > 0
  const [pages, setPages] = useState(Math.min(1, source.max_pages))
  const [listings, setListings] = useState(Math.min(5, source.max_listings))
  const [pool, setPool] = useState('')
  const [fault, setFault] = useState('')
  const selectedPool = source.proxy_pools.includes(pool) ? pool : ''
  const faultReady = Boolean(selectedPool && source.toxiproxy_ready)
  const [receipt, setReceipt] = useState<Receipt>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setError('')
    setReceipt(undefined)
    try {
      setReceipt(await request<Receipt>(`/api/sources/${source.code}/jobs`, 'POST', {
        max_pages: pages, max_listings: listings, ...(selectedPool && { proxy_pool: selectedPool }),
        ...(fault && { proxy_fault: fault }),
      }))
      onSaved()
    } catch (failure) {
      setError((failure as Error).message)
    } finally { setBusy(false) }
  }
  return <form className="stack" onSubmit={submit}>
    <div className="form-row">
      <label>Page limit<input type="number" min={1} max={source.max_pages} value={pages} required onChange={event => setPages(event.currentTarget.valueAsNumber)} /></label>
      <label>Listing limit<input type="number" min={1} max={source.max_listings} value={listings} required onChange={event => setListings(event.currentTarget.valueAsNumber)} /></label>
      <label>Proxy pool<select value={selectedPool} disabled={!hasPools && !hasFixturePools}
        aria-describedby={hasPools ? undefined : 'proxy-pool-note'} onChange={event => {
          setPool(event.target.value)
          if (!event.target.value) setFault('')
        }}>
        <option value="">Worker default</option>
        {source.proxy_pools.map(id => <option key={id} value={id}>{id}</option>)}
        {source.fixture_proxy_pools.map(id => <option key={id} value={id} disabled>{id} (fixtures only)</option>)}
      </select></label>
      <label>Toxiproxy fault<select value={fault} disabled={!faultReady && !fault}
        aria-describedby={faultReady ? undefined : 'proxy-fault-note'} onChange={event => setFault(event.target.value)}>
        <option value="">None</option>
        {source.proxy_faults.map(option => <option key={option.id} value={option.id} disabled={!faultReady}>{option.label}</option>)}
        {fault && !source.proxy_faults.some(option => option.id === fault) &&
          <option value={fault} disabled>{fault}</option>}
      </select></label>
      <button className="primary" type="submit" disabled={busy || !source.enabled || source.implementation_status !== 'verified'}><Play size={14} />{busy ? 'Publishing…' : 'Publish manual job'}</button>
    </div>
    {!faultReady && <p className="note" id="proxy-fault-note">
      {selectedPool ? <>Start Toxiproxy with <code>make fault-up</code> to enable fault injection.</>
        : 'Select a proxy pool to enable fault injection.'}
    </p>}
    {!hasPools && <p className="note" id="proxy-pool-note">
      {hasFixturePools
        ? 'Local fixture pools are listed in Proxies. Live jobs require a deployment pool.'
        : 'Configure a pool in Proxies to enable per-job fixture routing.'}
    </p>}
    <p className="note">Maximum {source.max_pages} pages and {source.max_listings} listings. Execution is handled by the queue worker.</p>
    {receipt && <div className="notice"><Badge value={receipt.outcome} /><a className="mono" href={`#jobs?id=${receipt.job_id}`}>{receipt.job_id}</a></div>}
    {error && <Notice error>{error}</Notice>}
  </form>
}

function ScheduleForm({ schedule, caps, onSaved, compact = false }: {
  schedule: Schedule; caps?: { max_pages: number; max_listings: number }; onSaved: () => void; compact?: boolean
}) {
  const [enabled, setEnabled] = useState(schedule.enabled)
  const [cron, setCron] = useState(schedule.cron)
  const [pages, setPages] = useState(schedule.max_pages)
  const [listings, setListings] = useState(schedule.max_listings)
  const [busy, setBusy] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  async function submit(event: FormEvent) {
    event.preventDefault()
    setBusy(true)
    setMessage('')
    setError('')
    try {
      const changes = compact ? { enabled } : { enabled, cron, max_pages: pages, max_listings: listings }
      await request<Schedule>(`/api/scheduler/${schedule.source_code}`, compact ? 'PATCH' : 'PUT', changes)
      setMessage('Schedule saved. Cron reads it on the next tick.')
      onSaved()
    } catch (failure) {
      setError((failure as Error).message)
    } finally { setBusy(false) }
  }
  return <form className="stack" onSubmit={submit}>
    <div className="form-row">
      <label className="checkbox"><input type="checkbox" checked={enabled} onChange={event => setEnabled(event.currentTarget.checked)} />Scheduling enabled</label>
      {!compact && <>
        <label>Cron · {schedule.timezone}<input className="mono cron-input" value={cron} minLength={9} maxLength={160} required onChange={event => setCron(event.currentTarget.value)} /></label>
        <label>Page limit<input type="number" min={1} max={caps?.max_pages} required value={pages} onChange={event => setPages(event.currentTarget.valueAsNumber)} /></label>
        <label>Listing limit<input type="number" min={1} max={caps?.max_listings} required value={listings} onChange={event => setListings(event.currentTarget.valueAsNumber)} /></label>
      </>}
      <button type="submit" disabled={busy}><Save size={14} />{busy ? 'Saving…' : 'Save schedule'}</button>
    </div>
    {error && <Notice error>{error}</Notice>}{message && <p role="status" className="accent note">{message}</p>}
  </form>
}

export function Sources({ hours, params }: { hours: number; params: URLSearchParams }) {
  const response = useResource<Source[]>(`/api/sources?hours=${hours}`, 20000)
  return <ResourceView value={response}>{sources => {
    const selected = sources.find(source => source.code === params.get('source')) ?? sources[0]
    return <>
      <Panel title="Source registry">
        <Table columns={['Source', 'Runtime', 'Verification', 'Latest run · UTC', 'Last success · UTC', 'Listings', 'Success rate', 'Avg. run', 'Schedule']}>
          {sources.map(source => <tr className={source.code === selected?.code ? 'selected-row' : ''} key={source.code}>
            <td><a className="row-link" href={`#sources?source=${source.code}`}>{SOURCE_NAMES[source.code]} <ChevronRight size={13} /></a></td>
            <td><span className="mono">{source.worker_language.toUpperCase()}</span> / {source.technology}</td>
            <td><Badge value={source.enabled ? source.implementation_status : 'disabled'} /></td>
            <td><div className="stack-sm"><Badge value={source.last_status} /><span className="mono muted">{timestamp(source.last_run_at)}</span></div></td>
            <td className="mono">{timestamp(source.last_success_at)}</td><td className="mono">{number(source.listing_count)}</td>
            <td className="mono">{percent(source.success_rate)}</td><td className="mono">{ms(source.average_duration_ms)}</td>
            <td><Badge value={source.schedule.enabled ? 'enabled' : 'disabled'} /></td>
          </tr>)}
        </Table>
      </Panel>
      {selected && <div className="split">
        <Panel title={`${SOURCE_NAMES[selected.code]} configuration`} actions={<a href={`#scheduler?source=${selected.code}`}>Edit cron <ArrowRight size={14} /></a>}>
          <div className="panel-body stack">
            <Fields items={[
              ['Entry URL', <External href={selected.entry_point}>{selected.entry_point}</External>],
              ['Extraction strategy', `${selected.extraction_strategy.replaceAll('_', ' ')} · ${selected.technology}`],
              ['Latest execution duration', <span className="mono">{ms(selected.last_duration_ms)}</span>],
              ['Schedule', selected.schedule.description],
              ['Next configured slot · UTC', <span className="mono">{timestamp(selected.schedule.next_slot)}</span>],
            ]} />
            <ScheduleForm key={selected.code} schedule={selected.schedule} compact onSaved={response.refresh} />
          </div>
        </Panel>
        <Panel title="Bounded collection"><div className="panel-body"><SourceControls key={selected.code} source={selected} onSaved={response.refresh} /></div></Panel>
      </div>}
      {selected && <Panel title={`${SOURCE_NAMES[selected.code]} recent errors`}>
        {selected.recent_errors.length ? <Table columns={['Run ID', 'Status', 'Message', 'Started · UTC']}>
          {selected.recent_errors.map(run => <tr key={run.id}><td className="mono"><a href={`#logs?correlation_id=${run.correlation_id ?? ''}&source=${run.source_code}`}>{run.id}</a></td>
            <td><Badge value={run.status} /></td><td>{run.message}</td><td className="mono">{timestamp(run.started_at)}</td></tr>)}
        </Table> : <Empty>No partial, blocked or failed runs for this source in the selected range.</Empty>}
      </Panel>}
    </>
  }}</ResourceView>
}

export function Scheduler({ params }: { params: URLSearchParams }) {
  const response = useResource<SchedulerData>('/api/scheduler', 20000)
  const registry = useResource<Source[]>('/api/sources')
  return <ResourceView value={response}>{data => {
    const current = data.schedules.find(item => item.source_code === params.get('source'))
    const source = registry.data?.find(item => item.code === current?.source_code)
    return <>
      <Panel title="Scheduler heartbeat" actions={<Badge value={data.stale ? 'stale' : data.mode} />}>
        <div className="panel-body">
          <p className="note">{data.observed_at ? `Last cron tick ${timestamp(data.observed_at)} UTC.` : 'No cron tick has been observed.'}
            {' '}Next slots reflect configured production cron rules. Publication also requires a live scheduler, an available source lock and an open slot.</p>
          {data.mode === 'fixture' && <p className="note">The scheduler currently uses fixture expressions.</p>}
        </div>
      </Panel>
      <Panel title="Source schedules">
        <Table columns={['Source', 'Schedule', 'Cron', 'Last scheduled slot · UTC', 'Last started · UTC', 'Next configured slot · UTC', 'Enabled']}>
          {data.schedules.map(item => <tr className={current?.source_code === item.source_code ? 'selected-row' : ''} key={item.source_code}>
            <td><a className="row-link" href={`#scheduler?source=${item.source_code}`}>{SOURCE_NAMES[item.source_code]} <ChevronRight size={13} /></a></td>
            <td>{item.description}</td><td className="mono">{item.cron}</td>
            <td className="mono">{timestamp(item.last_scheduled_at)}</td><td className="mono">{timestamp(item.last_scheduled_execution_at)}</td><td className="mono">{timestamp(item.next_slot)}</td>
            <td><Badge value={item.enabled ? 'enabled' : 'disabled'} /></td></tr>)}
        </Table>
      </Panel>
      {current && <Panel title={`Edit ${SOURCE_NAMES[current.source_code]} schedule`}>
        <div className="panel-body"><ScheduleForm key={current.source_code} schedule={current} caps={source} onSaved={response.refresh} /></div>
      </Panel>}
      <Panel title="Observed occurrences">{data.events.length
        ? <Table columns={['Source', 'Occurrence', 'Outcome', 'Observed · UTC']}>
          {data.events.map(item => <tr key={item.occurrence + item.outcome}><td>{SOURCE_NAMES[item.source_code]}</td>
            <td className="mono">{item.occurrence}</td><td><Badge value={item.outcome} /></td><td className="mono">{timestamp(item.observed_at)}</td></tr>)}
        </Table> : <Empty>No cron occurrences have been recorded for the dashboard.</Empty>}</Panel>
    </>
  }}</ResourceView>
}
