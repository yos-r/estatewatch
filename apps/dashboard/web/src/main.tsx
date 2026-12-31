import { StrictMode, useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import { Activity, CalendarClock, ChevronDown, Clock3, Database, ExternalLink, FileText, Gauge, Layers3, Network,
  ScanLine, Server, SquareTerminal, Workflow } from 'lucide-react'
import { Listings } from './Listings'
import { Jobs, Logs, Proxies, Quality, Queues } from './Operations'
import { Overview } from './Overview'
import { Scheduler, Sources } from './Sources'
import './styles.css'

const NAV = [
  { id: 'overview', name: 'Overview', icon: Gauge, description: 'Collection activity, execution outcomes and source health.' },
  { id: 'sources', name: 'Sources', icon: Layers3, description: 'Collection scopes, source health and manual jobs.' },
  { id: 'listings', name: 'Listings', icon: Database, description: 'Search and export normalized records from MySQL.' },
  { id: 'jobs', name: 'Jobs', icon: Workflow, description: 'Publication, execution attempts and failed-job recovery.' },
  { id: 'scheduler', name: 'Scheduler', icon: CalendarClock, description: 'Cron configuration and observed scheduling outcomes.' },
  { id: 'broker', name: 'Workers & queues', icon: Server, description: 'Queue depth and active consumers from RabbitMQ.' },
  { id: 'proxies', name: 'Proxies', icon: Network, description: 'Connectivity checks for configured proxy routes.' },
  { id: 'logs', name: 'Logs', icon: FileText, description: 'Structured events from persisted runs and attempts.' },
  { id: 'quality', name: 'Data quality', icon: ScanLine, description: 'Field completeness, anomalous runs and observed changes.' },
] as const

function route() {
  const [id, q = ''] = window.location.hash.slice(1).split('?')
  return { id: NAV.find(item => item.id === id)?.id ?? 'overview', params: new URLSearchParams(q) }
}

function App() {
  const [current, setCurrent] = useState(route)
  const [hours, setHours] = useState(() => {
    const saved = Number(sessionStorage.getItem('estatewatch-hours') ?? '168')
    return [24, 168, 720, 2160, 0].includes(saved) ? saved : 168
  })
  useEffect(() => {
    function changed() { setCurrent(route()) }
    window.addEventListener('hashchange', changed)
    return () => window.removeEventListener('hashchange', changed)
  }, [])
  useEffect(() => { window.scrollTo(0, 0) }, [current.id])
  const active = NAV.find(item => item.id === current.id)!
  const hasRange = ['overview', 'sources', 'jobs', 'logs', 'quality'].includes(current.id)

  function navigation(items: typeof NAV[number][]) {
    return items.map(({ id, name, icon: Icon }) => <a key={id} href={`#${id}`} aria-current={active.id === id ? 'page' : undefined}>
      <Icon size={17} strokeWidth={1.7} /><span>{name}</span>
    </a>)
  }

  return <div className="shell">
    <aside className="sidebar">
      <a href="#overview" className="brand">
        <span className="brand-icon"><Activity size={20} strokeWidth={2.3} /></span>
        <span><strong>EstateWatch</strong><small>OPERATIONS</small></span>
      </a>
      <nav aria-label="Operations">
        <div className="nav-group"><span>COLLECTION</span>{navigation(NAV.slice(0, 4))}</div>
        <div className="nav-group"><span>INFRASTRUCTURE</span>{navigation(NAV.slice(4, 7))}</div>
        <div className="nav-group"><span>DIAGNOSTICS</span>{navigation(NAV.slice(7))}</div>
      </nav>
      <a className="sidebar-footer" href="/api/openapi.json" target="_blank" rel="noreferrer"><SquareTerminal size={16} /> API reference <ExternalLink size={13} /></a>
    </aside>
    <div className="workspace">
      <header className="topbar">
        <div className="breadcrumb"><span>Operations</span><span>/</span><strong>{active.name}</strong></div>
        <div className="top-controls">
          <span className="utc mono">UTC</span>
          {hasRange && <label className="range"><Clock3 size={15} /><select aria-label="Global time range" value={hours}
            onChange={event => { const value = Number(event.currentTarget.value); setHours(value); sessionStorage.setItem('estatewatch-hours', String(value)) }}>
            <option value={24}>Last 24 hours</option><option value={168}>Last 7 days</option><option value={720}>Last 30 days</option>
            <option value={2160}>Last 90 days</option><option value={0}>All time</option>
          </select><ChevronDown size={13} /></label>}
        </div>
      </header>
      <main className="content">
        <div className="page-title"><h1>{active.name}</h1><p>{active.description}</p></div>
        {current.id === 'overview' && <Overview hours={hours} />}
        {current.id === 'sources' && <Sources hours={hours} params={current.params} />}
        {current.id === 'listings' && <Listings params={current.params} />}
        {current.id === 'jobs' && <Jobs hours={hours} params={current.params} />}
        {current.id === 'scheduler' && <Scheduler params={current.params} />}
        {current.id === 'broker' && <Queues />}
        {current.id === 'proxies' && <Proxies />}
        {current.id === 'logs' && <Logs params={current.params} hours={hours} />}
        {current.id === 'quality' && <Quality hours={hours} />}
      </main>
    </div>
  </div>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App /></StrictMode>)
