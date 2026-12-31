import { useState } from 'react'
import type { FormEvent } from 'react'
import { Plus } from 'lucide-react'
import type { ProxyPool } from './types'
import { Empty, Notice, Panel, ResourceView, Table, request, useResource } from './ui'

const LOCAL_ROUTES = ['proxy-a', 'proxy-b', 'proxy-c']
const ROUTE_LABELS = ['First route', 'Second route', 'Third route']
const NEW_POOL = { id: '', route_ids: LOCAL_ROUTES, fixture_only: true, revision: null }

export function ProxyPools() {
  const response = useResource<ProxyPool[]>('/api/proxy-pools')
  const [draft, setDraft] = useState<ProxyPool | null>(null)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const [saved, setSaved] = useState('')

  function edit(pool: ProxyPool) {
    setDraft(pool)
    setError('')
    setSaved('')
  }

  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!draft) return
    setSaving(true)
    setError('')
    try {
      const pool = await request<ProxyPool>(`/api/proxy-pools/${encodeURIComponent(draft.id)}`, 'PUT', {
        route_ids: draft.route_ids.filter(Boolean), revision: draft.revision,
      })
      setSaved(pool.id)
      setDraft(null)
      response.refresh()
    } catch (failure) {
      setError((failure as Error).message)
      response.refresh()
    } finally {
      setSaving(false)
    }
  }

  function changeRoute(index: number, value: string) {
    if (!draft) return
    const routeIds = [...draft.route_ids]
    routeIds[index] = value
    setDraft({ ...draft, route_ids: routeIds })
  }

  const chosen = draft?.route_ids.filter(Boolean) ?? []
  const distinct = new Set(chosen).size === chosen.length
  return <Panel title="Proxy pools" actions={<button type="button" onClick={() => edit(NEW_POOL)} disabled={saving}>
    <Plus size={14} />New pool
  </button>}>
    <ResourceView value={response}>{pools => pools.length > 0
      ? <Table columns={['Pool ID', 'Rotation order', 'Scope', 'Configuration']}>
        {pools.map(pool => <tr key={pool.id}>
          <td className="mono">{pool.id}</td>
          <td className="mono">{pool.route_ids.join(' → ')}</td>
          <td>{pool.fixture_only ? 'Local fixtures' : 'Configured sources'}</td>
          <td>{pool.revision === null ? 'Deployment' : <button type="button" onClick={() => edit(pool)} disabled={saving}>Edit {pool.id}</button>}</td>
        </tr>)}
      </Table>
      : <Empty>No proxy pools configured.</Empty>}</ResourceView>
    {saved && <Notice>Saved pool <span className="mono">{saved}</span>.</Notice>}
    {draft && <form className="panel-body stack" onSubmit={save}>
      <div className="form-row">
        <label>Pool ID<input value={draft.id} onChange={event => setDraft({ ...draft, id: event.target.value })}
          required pattern={'[a-z][a-z0-9_\\-]{0,39}'} placeholder="local-lab" readOnly={draft.revision !== null}
          disabled={saving} /></label>
        {ROUTE_LABELS.map((text, index) => <label key={text}>{text}
          <select value={draft.route_ids[index] ?? ''} onChange={event => changeRoute(index, event.target.value)} disabled={saving}>
            {index === 2 && <option value="">None</option>}
            {LOCAL_ROUTES.map(route => <option key={route} value={route}>{route}</option>)}
          </select>
        </label>)}
      </div>
      <p className="note">{draft.fixture_only
        ? 'Choose two or three routes in rotation order for local fixture jobs.'
        : 'Choose two or three routes in rotation order for eligible live sources.'}</p>
      {!distinct && <Notice error>Choose each route once.</Notice>}
      {error && <Notice error>{error}</Notice>}
      <div className="form-row">
        <button type="submit" className="primary" disabled={saving || !distinct}>{saving ? 'Saving…' : 'Save pool'}</button>
        <button type="button" disabled={saving} onClick={() => setDraft(null)}>Cancel</button>
      </div>
    </form>}
  </Panel>
}
