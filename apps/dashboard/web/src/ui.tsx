import { useCallback, useEffect, useState } from 'react'
import type { ComponentProps, ReactNode } from 'react'
import { AlertTriangle, ChevronLeft, ChevronRight, CircleHelp, Database, ExternalLink, RefreshCw } from 'lucide-react'
import type { Page } from './types'

export const SOURCE_NAMES = { vinci: 'Vinci', immoland: 'Immoland', century21: 'Century 21', remax: 'RE/MAX', tecnocasa: 'Tecnocasa', mubawab: 'Mubawab' }
export const label = (value: string) => value.replaceAll('_', ' ')
export const number = (value: number | null | undefined) => value == null ? '—' : new Intl.NumberFormat('en-US').format(value)
export const percent = (value: number | null) => value == null ? '—' : `${value.toFixed(1)}%`
export const ms = (value: number | null | undefined) => value == null ? '—' : value < 1000 ? `${Math.round(value)} ms` : `${(value / 1000).toFixed(2)} s`
export const timestamp = (value: string | null | undefined) => value ? `${value.slice(0, 10)} ${value.slice(11, 19)}` : '—'
export const decimal = (value: string | null, currency = 'TND') => value == null ? '—' : `${value.replace(/\B(?=(\d{3})+\.)/g, ',')} ${currency}`

export function query(values: Record<string, string | number | boolean | null | undefined>) {
  const entries = Object.entries(values).filter(([, value]) => value !== '' && value != null)
  const encoded = new URLSearchParams(entries.map(([key, value]) => [key, String(value)])).toString()
  return encoded ? '?' + encoded : ''
}

export async function request<T>(url: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(url, { method, signal, ...(body !== undefined || method !== 'GET'
    ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body ?? {}) } : {}) })
  if (!response.ok) {
    const issue = await response.json().catch(() => null)
    const context = issue?.issues?.map((item: { field: string; message: string }) => `${item.field.split('.').at(-1)}: ${item.message}`).join(' · ')
    throw new Error(context || issue?.detail || `Request failed (${response.status})`)
  }
  return response.json()
}

type Resource<T> = { key: string; data?: T; error?: string; updated?: number; loading?: boolean }

export function useResource<T>(url: string, interval = 0) {
  const [state, setState] = useState<Resource<T>>({ key: url })
  const [revision, setRevision] = useState(0)
  const refresh = useCallback(() => setRevision(value => value + 1), [])
  useEffect(() => {
    let active = true
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    async function load() {
      setState(previous => previous.key === url ? { ...previous, loading: true } : { key: url, loading: true })
      try {
        const data = await request<T>(url, 'GET', undefined, controller.signal)
        if (active) setState({ key: url, data, updated: Date.now(), loading: false })
      } catch (error) {
        if (active) setState(previous => ({ ...(previous.key === url ? previous : { key: url }),
          error: String(error instanceof Error ? error.message : error), loading: false }))
      } finally {
        if (active && interval) timer = setTimeout(load, interval)
      }
    }
    void load()
    return () => { active = false; controller.abort(); clearTimeout(timer) }
  }, [url, interval, revision])
  return { ...(state.key === url ? state : { key: url, loading: true }), refresh }
}

export function ResourceView<T>({ value, children }: {
  value: ReturnType<typeof useResource<T>>; children: (data: T) => ReactNode
}) {
  if (value.data === undefined) return value.error
    ? <Notice error action={value.refresh}>{value.error}</Notice>
    : <div className="notice" role="status"><RefreshCw size={15} /> Loading operational data…</div>
  return <>{value.error && <Notice error action={value.refresh}>Stale data · last read {timestamp(value.updated ? new Date(value.updated).toISOString() : null)} UTC. {value.error}</Notice>}{children(value.data)}</>
}

export function Notice({ children, error = false, action }: { children: ReactNode; error?: boolean; action?: () => void }) {
  const Icon = error ? AlertTriangle : CircleHelp
  return <div className={`notice ${error ? 'notice-error' : ''}`} role={error ? 'alert' : 'status'}>
    <Icon size={16} /><div>{children}</div>{action && <button type="button" onClick={action}>Try again</button>}</div>
}

export function Empty({ children = 'No records match the current filters.' }: { children?: ReactNode }) {
  return <div className="empty"><Database size={17} />{children}</div>
}

const tones: Record<string, string> = {
  success: 'good', succeeded: 'good', healthy: 'good', verified: 'good', running: 'good', accepted: 'good',
  live: 'good', connected: 'good', confirmed_and_routed: 'good', already_confirmed: 'good', enabled: 'good',
  failed: 'bad', blocked: 'bad', dead_lettered: 'bad', unreachable: 'bad', authentication_failed: 'bad',
  rejected: 'bad', interrupted: 'bad', error: 'bad', unhealthy: 'bad',
  partial: 'warn', retry_scheduled: 'warn', warning: 'warn', stale: 'warn', required: 'warn',
  skipped_source_busy: 'warn', skipped_source_pending: 'warn', invalid_schedule: 'bad',
  queued: 'info', created: 'info', fixture: 'info',
}
export function Badge({ value }: { value: string | null }) {
  const key = value ?? 'unavailable'
  return <span className={`badge ${tones[key] ?? 'neutral'}`}><i />{label(key)}</span>
}

export function Panel({ title, actions, children, className = '' }: {
  title: ReactNode; actions?: ReactNode; children: ReactNode; className?: string
}) {
  return <section className={`panel ${className}`}><div className="panel-header"><h2>{title}</h2>{actions}</div>{children}</section>
}

export function Table({ columns, children }: { columns: ReactNode[]; children: ReactNode }) {
  return <div className="table-wrap"><table><thead><tr>{columns.map((column, index) =>
    <th key={index} scope="col">{column}</th>)}</tr></thead><tbody>{children}</tbody></table></div>
}

export function Pager<T>({ page, onOffset }: { page: Page<T>; onOffset: (value: number) => void }) {
  return <div className="pagination"><span className="mono">
    {page.total && page.items.length ? number(page.offset + 1) : '0'}–{number(Math.min(page.offset + page.items.length, page.total))} of {number(page.total)}
  </span><div>
    <button type="button" aria-label="Previous page" disabled={!page.offset} onClick={() => onOffset(Math.max(0, page.offset - page.limit))}><ChevronLeft size={16} /></button>
    <button type="button" aria-label="Next page" disabled={page.offset + page.limit >= page.total} onClick={() => onOffset(page.offset + page.limit)}><ChevronRight size={16} /></button>
  </div></div>
}

export function External({ href, children }: { href: string; children: ReactNode }) {
  return <a className="external" href={href} target="_blank" rel="noreferrer noopener">{children}<ExternalLink size={13} /></a>
}

export function Json({ value }: { value: unknown }) {
  return <pre className="json">{JSON.stringify(value, null, 2)}</pre>
}

export function SourceSelect(props: ComponentProps<'select'>) {
  return <select {...props} aria-label={props['aria-label'] ?? 'Source'}><option value="">All sources</option>
    {Object.entries(SOURCE_NAMES).map(([code, name]) => <option key={code} value={code}>{name}</option>)}</select>
}

export function Fields({ items }: { items: [string, ReactNode][] }) {
  return <dl className="fields">{items.map(([key, value]) =>
    <div key={key}><dt>{key}</dt><dd>{value ?? '—'}</dd></div>)}</dl>
}
