import { Activity, ArrowRight, Clock3, Database, Layers3, ListChecks, Radio, Server, TriangleAlert } from 'lucide-react'
import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import type { Bucket, RunEvent, Overview as OverviewData } from './types'
import { Badge, Empty, Notice, Panel, ResourceView, SOURCE_NAMES, Table, ms, number, percent, timestamp, useResource } from './ui'

export function ChartFrame({ children }: { children: React.ReactElement }) {
  return <div className="chart"><ResponsiveContainer width="100%" height="100%" minWidth={0} minHeight={0}>{children}</ResponsiveContainer></div>
}

const tick = { fill: '#959d97', fontSize: 10, fontFamily: 'var(--mono)' }
export const chartTooltip = { background: '#151b18', border: '1px solid #3b463e', fontFamily: 'var(--mono)', fontSize: 12, color: '#edf2ed' }

function CollectionChart({ activity, hours, observedAt }: { activity: Bucket[]; hours: number; observedAt: string }) {
  if (!activity.length) return <Empty>No collections in this time range.</Empty>
  const points = activity.map(point => ({ ...point, time: new Date(point.bucket).getTime() }))
  const size = hours === 24 ? 3_600_000 : hours === 0 ? 604_800_000 : 86_400_000
  const chart = []
  const lookup = new Map(points.map(point => [point.time, point]))
  const now = new Date(observedAt).getTime()
  const start = hours ? Math.floor((now - hours * 3_600_000) / size) * size : points[0].time
  const end = hours ? Math.floor(now / size) * size : points[points.length - 1].time
  for (let time = start; time <= end; time += size) {
    chart.push(lookup.get(time) ?? { time, bucket: new Date(time).toISOString(), inserted: 0, updated: 0, runs: 0 })
  }
  const dateLabel = (value: number) => {
    const iso = new Date(value).toISOString()
    return hours === 24 ? `${iso.slice(11, 16)}` : `${iso.slice(5, 10)}`
  }
  return <ChartFrame><LineChart data={chart} margin={{ top: 14, right: 18, bottom: 4, left: 0 }}>
    <CartesianGrid vertical={false} stroke="#2a342d" strokeDasharray="3 4" />
    <XAxis dataKey="time" tickFormatter={dateLabel} minTickGap={24} tick={tick} axisLine={false} tickLine={false} />
    <YAxis width={38} allowDecimals={false} tick={tick} axisLine={false} tickLine={false} />
    <Tooltip labelFormatter={value => timestamp(new Date(Number(value)).toISOString()) + ' UTC'} contentStyle={chartTooltip} />
    <Line type="linear" name="Inserted" dataKey="inserted" stroke="#c6f661" strokeWidth={2} dot={chart.length < 8} isAnimationActive={false} />
    <Line type="linear" name="Updated" dataKey="updated" stroke="#6acac2" strokeWidth={2} dot={chart.length < 8} isAnimationActive={false} />
    <Line type="linear" name="Runs" dataKey="runs" stroke="#9f9abf" strokeDasharray="5 4" dot={chart.length < 8} isAnimationActive={false} />
  </LineChart></ChartFrame>
}

function DurationSparkline({ durations }: { durations: number[] }) {
  if (!durations.length) return <span className="mono muted">—</span>
  const points = durations.map(duration => ({ duration }))
  const description = `Latest run durations: ${durations.map(ms).join(', ')}`
  return <span className="sparkline" role="img" aria-label={description} title={description}>
    <LineChart width={58} height={17} data={points} margin={{ top: 2, right: 3, bottom: 2, left: 3 }} accessibilityLayer={false}>
      <YAxis hide domain={['dataMin', 'dataMax']} />
      <Line dataKey="duration" stroke="#9dbd77" strokeWidth={1.3} dot={points.length === 1} isAnimationActive={false} />
    </LineChart>
  </span>
}

function FailureList({ failures }: { failures: RunEvent[] }) {
  if (!failures.length) return <Empty>No failed, blocked or partial runs in this range.</Empty>
  return <div className="failure-list">{failures.slice(0, 5).map(run => <a className="failure-item" key={run.id}
    href={run.job_id ? `#jobs?id=${run.job_id}` : `#logs?correlation_id=${run.correlation_id ?? ''}&source=${run.source_code}`}>
    <TriangleAlert size={15} /><div><strong>{SOURCE_NAMES[run.source_code]}</strong>
      <span>{run.category?.replaceAll('_', ' ') ?? run.status}</span></div>
    <time className="mono">{timestamp(run.started_at).slice(5, 16)}</time></a>)}</div>
}

function OverviewContent({ data, hours }: { data: OverviewData; hours: number }) {
  const stats = [
    { title: 'Collected listings', value: number(data.total_listings), caption: 'All stored source identities', icon: Database, accent: true },
    { title: 'New listings', value: number(data.inserted), caption: 'Inserted in selected range', icon: Layers3 },
    { title: 'Updated listings', value: number(data.updated), caption: 'Content updates in range', icon: ListChecks },
    { title: 'Average run time', value: ms(data.avg_duration_ms), caption: 'Completed collection runs', icon: Clock3 },
    { title: 'Worker consumers', value: number(data.broker.worker_consumers), caption: 'Current RabbitMQ subscriptions', icon: Server },
  ]
  const runs = [
    { label: 'Successful', value: data.success, color: 'var(--accent)' }, { label: 'Partial', value: data.partial, color: 'var(--amber)' },
    { label: 'Failed', value: data.failed, color: 'var(--red)' }, { label: 'Blocked', value: data.blocked, color: '#b783c7' },
  ]
  const runCount = runs.reduce((total, item) => total + item.value, 0)
  return <>
    {!data.broker.connected && <Notice>RabbitMQ management is unavailable. MySQL metrics are current.</Notice>}
    <div className="stats">{stats.map(({ title, value, caption, icon: Icon, accent }) => <section className="stat" key={title}>
      <div><span>{title}</span><Icon size={15} /></div><strong className={accent ? 'accent' : ''}>{value}</strong><small>{caption}</small>
    </section>)}</div>
    <div className="split overview-charts">
      <Panel title={<><Activity size={16} /> Collection activity</>}
        actions={<div className="legend"><span><i className="legend-inserted" />Inserted</span><span><i className="legend-updated" />Updated</span><span><i className="legend-runs" />Runs</span></div>}>
        <CollectionChart activity={data.activity} hours={hours} observedAt={data.observed_at} />
      </Panel>
      <Panel title="Run outcomes">
        <div className="outcomes"><div className="outcome-total"><strong>{number(runCount)}</strong><span>completed runs</span></div>
          <div className="run-meter" aria-hidden="true">{runs.filter(item => item.value).map(item =>
            <i key={item.label} style={{ flex: item.value, background: item.color }} />)}</div>
          <div className="outcome-rows">{runs.map(item => <div key={item.label}><span><i style={{ background: item.color }} />{item.label}</span><b className="mono">{number(item.value)}</b></div>)}</div></div>
      </Panel>
    </div>
    <Panel title={<><Radio size={16} /> Queue and execution</>} actions={<a className="subtle-link" href="#broker">Queue monitor <ArrowRight size={14} /></a>}>
      <div className="queue-strip">
        <div><span>Queued jobs</span><strong>{number(data.queued)}</strong></div><div><span>Running jobs</span><strong>{number(data.running)}</strong></div>
        <div><span>Retry scheduled</span><strong>{number(data.retry_scheduled)}</strong></div><div><span>Retry messages</span><strong>{number(data.broker.retry_messages)}</strong></div>
        <div><span>Dead-lettered jobs</span><strong>{number(data.dead_lettered)}</strong></div><div><span>Dead-letter messages</span><strong>{number(data.broker.dead_messages)}</strong></div>
      </div>
    </Panel>
    <div className="split overview-bottom">
      <Panel title="Source health" actions={<a className="subtle-link" href="#sources">Manage sources <ArrowRight size={14} /></a>}>
        <Table columns={['Source', 'Latest run', 'Listings', 'Success rate', 'Recent runtimes', 'Last success · UTC']}>
          {data.sources.map(source => <tr key={source.code}>
            <td><a href={`#sources?source=${source.code}`}>{SOURCE_NAMES[source.code]}</a></td>
            <td><Badge value={source.last_status} /></td><td className="mono">{number(source.listing_count)}</td>
            <td className="mono">{percent(source.success_rate)}</td><td><DurationSparkline durations={source.recent_durations_ms} /></td>
            <td className="mono muted">{timestamp(source.last_success_at)}</td>
          </tr>)}
        </Table>
      </Panel>
      <Panel title="Recent failures" actions={<a className="subtle-link" href="#logs?severity=error">View logs <ArrowRight size={14} /></a>}>
        <FailureList failures={data.failures} />
      </Panel>
    </div>
  </>
}

export function Overview({ hours }: { hours: number }) {
  const value = useResource<OverviewData>(`/api/overview?hours=${hours}`, 15000)
  return <ResourceView value={value}>{data => <OverviewContent data={data} hours={hours} />}</ResourceView>
}
