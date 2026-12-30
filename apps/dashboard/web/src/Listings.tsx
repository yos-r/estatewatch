import { useMemo, useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowDown, ArrowLeft, ArrowUp, ArrowUpDown, Download, Search } from 'lucide-react'
import { CartesianGrid, Line, LineChart, Tooltip, XAxis, YAxis } from 'recharts'
import type { Listing, ListingDetail, Page } from './types'
import { ChartFrame, chartTooltip } from './Overview'
import { Empty, External, Fields, Json, Pager, Panel, ResourceView, SOURCE_NAMES, SourceSelect, Table, decimal, label, number, query, timestamp, useResource } from './ui'

const TYPES = ['apartment', 'house', 'villa', 'duplex', 'triplex', 'penthouse', 'land', 'office', 'commercial_space', 'warehouse', 'industrial_property', 'building', 'farm', 'other', 'unknown']
const TRANSACTIONS = ['sale', 'rent', 'short_term_rent', 'unknown']
const FILTERS = ['q', 'location', 'source', 'transaction', 'property_type', 'price_min', 'price_max', 'area_min', 'area_max', 'seen_from', 'seen_to', 'missing', 'price_changed', 'price_change_hours']

function ListingFilters({ filters, onApply }: { filters: Record<string, string>; onApply: (filters: Record<string, string>) => void }) {
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const values = Object.fromEntries([...new FormData(event.currentTarget)].map(([key, value]) => [key, String(value)]))
    onApply({ ...filters, ...values })
  }
  return <form className="filters" onSubmit={submit}>
    <div className="filter-grid">
      <label className="span-2">Search<input type="search" name="q" placeholder="Title, reference or external ID" defaultValue={filters.q} maxLength={120} /></label>
      <label>Source<SourceSelect name="source" defaultValue={filters.source ?? ''} /></label>
      <label>Transaction<select name="transaction" defaultValue={filters.transaction ?? ''}><option value="">Any transaction</option>{TRANSACTIONS.map(item => <option key={item} value={item}>{label(item)}</option>)}</select></label>
      <label>Property<select name="property_type" defaultValue={filters.property_type ?? ''}><option value="">Any property</option>{TYPES.map(item => <option key={item} value={item}>{label(item)}</option>)}</select></label>
      <label>Location<input name="location" placeholder="Governorate or locality" defaultValue={filters.location} maxLength={120} /></label>
      {([['price_min', 'Min. price'], ['price_max', 'Max. price'], ['area_min', 'Min. area m²'], ['area_max', 'Max. area m²']] as const).map(([key, title]) =>
        <label key={key}>{title}<input name={key} type="number" min="0" step=".001" placeholder="Any" defaultValue={filters[key]} /></label>)}
      <label>Seen from · UTC<input name="seen_from" type="date" defaultValue={filters.seen_from} /></label>
      <label>Seen through · UTC<input name="seen_to" type="date" defaultValue={filters.seen_to} /></label>
    </div>
    <div className="form-row"><button type="submit" className="primary"><Search size={15} />Apply filters</button>
      <a href="#listings" className="button">Reset</a>
      {filters.missing && <span className="filter-tag">Missing {label(filters.missing)}</span>}
      {filters.price_changed && <span className="filter-tag">Has observed price changes</span>}</div>
  </form>
}

export function Listings({ params }: { params: URLSearchParams }) {
  const id = params.get('id')
  const values = Object.fromEntries(FILTERS.flatMap(key => params.has(key) ? [[key, params.get(key)!]] : []))
  const sort = params.get('sort') ?? 'last_seen'
  const direction = params.get('direction') ?? 'desc'
  const offset = params.get('offset') ?? '0'
  const base = { ...values, sort, direction, offset }
  if (id) return <ListingView key={id} id={id} back={`#listings${query(base)}`} />
  return <ListingTable values={values} sort={sort} direction={direction} offset={offset} />
}

function ListingTable({ values, sort, direction, offset }: { values: Record<string, string>; sort: string; direction: string; offset: string }) {
  const base = { ...values, sort, direction, offset }
  const suffix = query(base)
  const response = useResource<Page<Listing>>('/api/listings' + suffix)
  const filtersKey = query(values)
  const head = (name: string, key: string) => {
    const selected = sort === key
    const Icon = selected ? (direction === 'desc' ? ArrowDown : ArrowUp) : ArrowUpDown
    return <a className={`sort ${selected ? 'sort-active' : ''}`}
      href={`#listings${query({ ...base, sort: key, direction: selected && direction === 'asc' ? 'desc' : 'asc', offset: 0 })}`}>
      {name}<Icon size={12} /></a>
  }
  return <>
    <Panel title="Listing filters"><ListingFilters key={filtersKey} filters={values}
      onApply={filters => { window.location.hash = `listings${query({ ...filters, sort, direction })}` }} /></Panel>
    <Panel title="Collected listings" actions={<div className="actions"><a className="button" href={`/api/listings/export/csv${suffix}`}><Download size={14} />CSV</a>
      <a className="button" href={`/api/listings/export/json${suffix}`}><Download size={14} />JSON</a></div>}>
      <ResourceView value={response}>{data => <>
        {data.items.length ? <Table columns={[head('Listing', 'title'), head('Source', 'source'), 'Transaction', 'Location', head('Price', 'price'), head('Area m²', 'area'), head('Last seen · UTC', 'last_seen')]}>
          {data.items.map(item => <tr key={item.id}>
            <td><a className="listing-name" href={`#listings${query({ ...base, id: item.id })}`}>{item.title}</a>
              <small className="mono muted">{item.reference ?? item.external_id ?? `#${item.id}`}</small></td>
            <td>{SOURCE_NAMES[item.source_code]}</td><td>{item.transaction_type ? label(item.transaction_type) : '—'}<small className="muted">{item.property_type ? label(item.property_type) : '—'}</small></td>
            <td>{item.locality ?? item.governorate ?? '—'}</td><td className="mono">{decimal(item.amount, item.currency)}</td>
            <td className="mono">{number(item.total_area)}</td><td className="mono muted">{timestamp(item.last_seen_at)}</td>
          </tr>)}</Table> : <Empty />}
        <Pager page={data} onOffset={page => { window.location.hash = `listings${query({ ...base, offset: page })}` }} />
      </>}</ResourceView>
    </Panel>
  </>
}

function ListingView({ id, back }: { id: string; back: string }) {
  const [offset, setOffset] = useState(0)
  const response = useResource<ListingDetail>(`/api/listings/${encodeURIComponent(id)}?offset=${offset}`)
  return <>
    <div><a className="button" href={back}><ArrowLeft size={15} /> Back to listings</a></div>
    <ResourceView value={response}>{data => <ListingRecord data={data} setOffset={setOffset} />}</ResourceView>
  </>
}

function ListingRecord({ data, setOffset }: { data: ListingDetail; setOffset: (offset: number) => void }) {
  const record = data.record
  const images = useMemo(() => [...new Set([record.media.cover_image_url, ...record.media.image_urls])].filter((url): url is string => !!url), [record.media])
  const [broken, setBroken] = useState<string[]>([])
  const points = [...data.snapshots.items].reverse().map(item => ({ date: item.seen_at, price: item.amount == null ? null : Number(item.amount), exact: item.amount }))
  const facts = Object.entries({ ...record.location, ...record.dimensions, ...record.composition, ...record.characteristics })
    .filter(([key, value]) => value !== null && value !== '' && !['raw_location', 'address'].includes(key))
    .map(([key, value]): [string, string] => [label(key), String(value)])
  return <>
    <Panel title={data.title} actions={data.url ? <External href={data.url}>Original source</External> : undefined}>
      <div className="panel-body stack">
        <Fields items={[
          ['Source', SOURCE_NAMES[data.source_code]], ['Reference', <span className="mono">{data.reference ?? data.external_id ?? '—'}</span>],
          ['Price', <span className="mono accent">{decimal(data.amount, data.currency)}</span>],
          ['Transaction', data.transaction_type && label(data.transaction_type)], ['Property', data.property_type && label(data.property_type)],
          ['Usage', record.usage_type && label(record.usage_type)],
          ['First seen · UTC', <span className="mono">{timestamp(data.first_seen_at)}</span>],
          ['Last seen · UTC', <span className="mono">{timestamp(data.last_seen_at)}</span>], ...facts,
          ['Amenities', record.amenities.length ? record.amenities.map(label).join(', ') : null],
        ]} />
        {record.description && <p className="description">{record.description}</p>}
      </div>
    </Panel>
    <div className="split">
      <Panel title="Images">{images.length ? <div className="images">{images.map(url =>
        <a key={url} href={url} target="_blank" rel="noreferrer noopener">
          {broken.includes(url) ? <span>Image unavailable</span> : <img src={url} alt={data.title} loading="lazy" referrerPolicy="no-referrer"
            onError={() => setBroken(old => [...old, url])} />}</a>)}</div> : <Empty>No image URLs were collected.</Empty>}</Panel>
      <Panel title="Price history" actions={<span className="muted mono">{data.currency} · displayed snapshot page</span>}>
        {points.some(item => item.price != null) ? <ChartFrame>
          <LineChart data={points} margin={{ top: 15, right: 24, bottom: 5, left: 10 }}>
            <CartesianGrid vertical={false} stroke="#313a32" strokeDasharray="3 4" />
            <XAxis dataKey="date" tickFormatter={value => String(value).slice(5, 10)} minTickGap={25} />
            <YAxis width={65} domain={['auto', 'auto']} />
            <Tooltip contentStyle={chartTooltip} labelFormatter={value => timestamp(String(value))}
              formatter={(_, __, item) => [decimal(item.payload.exact, data.currency), 'Observed price']} />
            <Line name="Price" dataKey="price" stroke="#c6f661" strokeWidth={2} dot isAnimationActive={false} />
          </LineChart>
        </ChartFrame> : <Empty>No numeric price observations on this page.</Empty>}
      </Panel>
    </div>
    <Panel title="Validation warnings">
      {record.metadata.validation_warnings.length ? <ul className="warning-list">{record.metadata.validation_warnings.map((warning, index) =>
        <li key={index}>{warning}</li>)}</ul> : <Empty>No validation warnings were stored.</Empty>}
    </Panel>
    <Panel title="Historical snapshots">
      {data.snapshots.items.length ? <Table columns={['Seen · UTC', 'Price', 'Content hash', 'Snapshot']}>
        {data.snapshots.items.map(snapshot => <tr key={snapshot.id}><td className="mono">{timestamp(snapshot.seen_at)}</td>
          <td className="mono">{decimal(snapshot.amount, data.currency)}</td><td className="mono" title={snapshot.content_hash}>{snapshot.content_hash.slice(0, 16)}</td>
          <td><details><summary>Canonical JSON</summary><Json value={snapshot.record} /></details></td></tr>)}
      </Table> : <Empty>No snapshots are available.</Empty>}
      <Pager page={data.snapshots} onOffset={setOffset} />
    </Panel>
    <Panel title="Canonical record"><details className="panel-body"><summary>Expand canonical JSON</summary><Json value={record} /></details></Panel>
  </>
}
