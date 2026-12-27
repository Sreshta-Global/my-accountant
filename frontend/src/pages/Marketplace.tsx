import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Download, FileSpreadsheet, Settings2, Trash2, UploadCloud } from 'lucide-react'
import { Fragment, useEffect, useMemo, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { PostToZoho } from '@/components/Zoho'
import { TallyPost } from '@/components/TallyPost'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { PageTabs } from '@/components/PageTabs'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDateTime, money } from '@/lib/utils'

type Kind = 'sales' | 'settlement'
type Field = [string, string, boolean]
type Table = { file: string; sheet: string; header_row: number; columns: string[] }
type Inspect = {
  upload_ids: number[]; files: string[]; formats: { key: string; name: string; marketplace: string | null; saved: boolean }[]
  format_key: string | null; format_name?: string; marketplace?: string; summary?: Record<string, any>; error?: string
  missing?: string[]; tables?: Table[]; fields: Field[]
}
const EXT = ['.csv', '.xlsx', '.xlsm', '.txt', '.tsv']
const MARKETS = ['Amazon', 'Flipkart', 'Myntra', 'Meesho', 'JioMart', 'Nykaa', 'Website', 'Direct']

// ---- upload a report: the format is found, or the columns are mapped once ---------------------------------
export function EcoUpload({ kind, onReady }: { kind: Kind; onReady: (x: { upload_ids: number[]; format_key: string; marketplace: string; summary: Record<string, any> }) => void }) {
  const { client, org, can } = useAuth()
  const [files, setFiles] = useState<File[]>([])
  const [ins, setIns] = useState<Inspect | null>(null)
  const [key, setKey] = useState('')
  const [mp, setMp] = useState('')
  const [summary, setSummary] = useState<Record<string, any> | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const add = (list: File[]) => {
    const good = list.filter((f) => EXT.some((e) => f.name.toLowerCase().endsWith(e)))
    if (good.length < list.length) setErr('Upload the report as downloaded: Excel (.xlsx) or CSV.')
    setFiles((fs) => [...fs, ...good])
    setIns(null)
    setSummary(null)
  }
  const dz = useDropzone({ multiple: true, onDrop: add })

  async function inspect() {
    if (!client || !org || !files.length) return
    setBusy(true)
    setErr('')
    try {
      const form = new FormData()
      form.append('org_id', String(org.id))
      form.append('kind', kind)
      files.forEach((f) => form.append('files', f))
      const r = await api<Inspect>(`/api/clients/${client.id}/eco/inspect`, { form })
      setIns(r)
      setKey(r.format_key ?? '')
      setMp(r.marketplace ?? '')
      setSummary(r.summary ?? null)
      if (r.error && r.format_key === null && !r.tables?.length) setErr(r.error)
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  async function tryFormat(k: string) {
    if (!client || !ins) return
    setKey(k)
    setSummary(null)
    if (!k) return
    setMp(ins.formats.find((f) => f.key === k)?.marketplace ?? mp)
    try {
      setSummary(await api(`/api/clients/${client.id}/eco/preview`, { body: { kind, upload_ids: ins.upload_ids, format_key: k, org_id: org?.id } }))
      setErr('')
    } catch (e: any) {
      setErr(e.message)
    }
  }

  return (
    <div className="space-y-3">
      <div {...dz.getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-7 text-center',
        dz.isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
        <input {...dz.getInputProps()} aria-label={kind === 'sales' ? 'Marketplace sales report' : 'Settlement report'} />
        <UploadCloud className="h-7 w-7 text-muted-foreground" />
        <div className="text-sm font-medium">{files.length ? files.map((f) => f.name).join(', ') : kind === 'sales' ? 'Drop the sales report here (Amazon MTR, Flipkart Sales Report, Myntra, or the template)' : 'Drop the settlement / payment report here'}</div>
        <div className="text-xs text-muted-foreground">{kind === 'sales' ? 'Excel or CSV as downloaded from the seller panel. Invoices and credit notes are read together.' : 'Amazon: the transaction report (both Electronic and COD files together). Flipkart: Settled transactions. Myntra: settlement report. Or the template\'s Payments tab.'}</div>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" disabled={!files.length || busy || !can('sales:prepare')} onClick={inspect}><FileSpreadsheet className="h-4 w-4" /> {busy ? 'Reading…' : 'Read the report'}</Button>
        {files.length > 0 && <button className="cursor-pointer text-xs text-muted-foreground hover:underline" onClick={() => { setFiles([]); setIns(null); setSummary(null); setErr('') }}>Clear</button>}
        <button className="ml-auto inline-flex cursor-pointer items-center gap-1 text-xs text-primary hover:underline" onClick={() => download('/api/eco-template', 'Sales upload template.xlsx')}>
          <Download className="h-3.5 w-3.5" /> Template for direct / other sales</button>
      </div>
      {ins && (
        <div className="grid gap-3 sm:grid-cols-2">
          <div><Label>Format</Label>
            <Select value={key} onChange={(e) => tryFormat(e.target.value)} aria-label="Format">
              <option value="">{ins.format_key ? 'Pick the format' : 'Not recognised: map the columns below'}</option>
              {ins.formats.map((f) => <option key={f.key} value={f.key}>{f.name}{f.saved ? ' (saved for this client)' : ''}</option>)}
            </Select></div>
          <div><Label>Marketplace</Label>
            <Input list="eco-markets" value={mp} onChange={(e) => setMp(e.target.value)} placeholder="Amazon, Flipkart …" aria-label="Marketplace" />
            <datalist id="eco-markets">{MARKETS.map((m) => <option key={m} value={m} />)}</datalist></div>
        </div>
      )}
      {ins && !key && ins.tables && ins.tables.length > 0 && (
        <MapReport kind={kind} ins={ins} marketplace={mp} onSaved={(k, s) => { setIns({ ...ins, formats: [{ key: k, name: 'Saved mapping', marketplace: mp, saved: true }, ...ins.formats] }); setKey(k); setSummary(s) }} />
      )}
      {summary && <Summary kind={kind} s={summary} />}
      {err && <p className="text-sm text-danger">{err}</p>}
      {ins && key && summary && (
        <div className="flex justify-end">
          <Button disabled={!mp.trim() || foreignOnly(summary)} onClick={() => onReady({ upload_ids: ins.upload_ids, format_key: key, marketplace: mp.trim(), summary })}>
            {kind === 'sales' ? `Create the sales batch (${summary.invoices} invoices, ${summary.credit_notes} credit notes)` : `Read ${summary.payouts} payouts`}</Button>
        </div>
      )}
    </div>
  )
}

const foreignOnly = (s: Record<string, any>) => {
  const v = Object.values(s.sellers ?? {}) as { problem: string | null }[]
  return v.length > 0 && v.every((x) => x.problem)
}

function Summary({ kind, s }: { kind: Kind; s: Record<string, any> }) {
  const cell = (k: string, v: any) => <div className="rounded-md border border-border px-3 py-2"><div className="text-xs text-muted-foreground">{k}</div><div className="font-medium tabular-nums">{v}</div></div>
  return (
    <div className="space-y-2">
      {kind === 'sales' ? (
        <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
          {cell('Invoices', `${s.invoices} · ${money(s.invoice_total)}`)}
          {cell('Credit notes', `${s.credit_notes} · ${money(s.credit_total)}`)}
          {cell('TCS · TDS', `${money(s.tcs)} · ${money(s.tds)}`)}
          {cell('Warnings', s.warnings)}
        </div>
      ) : null}
      {kind === 'sales' && Object.entries(s.sellers ?? {}).some(([, v]: any) => v.problem) && (
        <div className="space-y-1 rounded-md border border-danger/40 bg-danger/10 px-3 py-2 text-xs text-danger">
          {Object.entries(s.sellers).filter(([, v]: any) => v.problem).map(([g, v]: any) => (
            <div key={g}><span className="font-mono">{g}</span> · {v.documents} document{v.documents === 1 ? '' : 's'}: {v.problem}</div>))}
          <div className="text-muted-foreground">{foreignOnly(s) ? 'Nothing in this report was sold under this company\'s GSTIN, so no batch can be made from it.'
            : 'These documents are read but held back: they can\'t be approved or posted until the GSTIN is sorted out.'}</div>
        </div>
      )}
      {kind === 'sales' && Object.keys(s.info?.unknown_types ?? {}).length > 0 && (
        <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <div>Rows of a type the app doesn't know were left out: {Object.entries(s.info.unknown_types).map(([w, n]) => `${w} (${n})`).join(', ')}.
            Use Map columns to say whether each is a sale, a credit note or not booked.</div>
        </div>
      )}
      {kind === 'sales' ? null : (

        <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
          {cell('Payouts', `${s.payouts}${s.with_problems ? ` (${s.with_problems} to check)` : ''}`)}
          {cell('Reached the bank', money(s.bank))}
          {cell('Sales · refunds', `${money(s.sales)} · ${money(s.refunds)}`)}
          {cell('TCS · TDS · charges', `${money(s.tcs)} · ${money(s.tds)} · ${money(s.charges)}`)}
        </div>
      )}
      {s.sample?.length > 0 && (
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full text-xs">
            <thead className="bg-muted/60 text-left text-muted-foreground"><tr>{Object.keys(s.sample[0]).map((k) => <th key={k} className="px-2 py-1 font-medium">{k}</th>)}</tr></thead>
            <tbody>{s.sample.map((r: any, i: number) => <tr key={i} className="border-t border-border">{Object.values(r).map((v: any, j) => <td key={j} className="px-2 py-1 tabular-nums">{v ?? '—'}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
    </div>
  )
}

// ---- map a report's columns once; kept for the client -------------------------------------------------
function MapReport({ kind, ins, marketplace, onSaved }: { kind: Kind; ins: Inspect; marketplace: string; onSaved: (key: string, summary: Record<string, any>) => void }) {
  const { client, org } = useAuth()
  const [t, setT] = useState(0)
  const table = ins.tables![t]
  const [map, setMap] = useState<Record<string, string>>({})
  const [typeCol, setTypeCol] = useState('')
  const [cnValues, setCnValues] = useState('')
  const [saleValues, setSaleValues] = useState('')
  const [skipValues, setSkipValues] = useState('')
  const [pendingValues, setPendingValues] = useState('')
  const [dnValues, setDnValues] = useState('')
  const [name, setName] = useState('')
  const [summary, setSummary] = useState<Record<string, any> | null>(null)
  const [err, setErr] = useState('')
  useEffect(() => {  // guess: a column whose name is the field's label
    const g: Record<string, string> = {}
    for (const [k, label] of ins.fields) {
      const c = table.columns.find((c) => c.toLowerCase().replace(/[^a-z]/g, '') === label.toLowerCase().replace(/[^a-z]/g, ''))
      if (c) g[k] = c
    }
    setMap(g)
  }, [t]) // eslint-disable-line react-hooks/exhaustive-deps
  const config = useMemo(() => {
    const fields = Object.fromEntries(Object.entries(map).filter(([, v]) => v))
    const req = ins.fields.filter(([k, , r]) => r && fields[k]).map(([k]) => k)
    const part: Record<string, any> = { label: table.sheet, fields, required: req }
    if ((ins.tables?.length ?? 0) > 1) part.sheet = table.sheet
    if (kind === 'sales') {
      part.doc_type = typeCol
        ? { column: typeCol, map: Object.fromEntries(([[saleValues, 'invoice'], [cnValues, 'credit_note'], [skipValues, 'skip'], [pendingValues, 'pending'], [dnValues, 'debit_note']] as const)
          .flatMap(([vals, kind]) => vals.split(',').map((v) => v.trim()).filter(Boolean).map((v) => [v, kind]))) }
        : { fixed: 'invoice' }
    } else part.need = ['payout_ref']
    return { parts: [part] }
  }, [map, typeCol, cnValues, saleValues, skipValues, pendingValues, dnValues, t]) // eslint-disable-line react-hooks/exhaustive-deps
  async function tryIt() {
    try {
      setSummary(await api(`/api/clients/${client!.id}/eco/preview`, { body: { kind, upload_ids: ins.upload_ids, config, org_id: org?.id } }))
      setErr('')
    } catch (e: any) {
      setErr(e.message)
      setSummary(null)
    }
  }
  async function save() {
    try {
      const r = await api<{ key: string; summary: Record<string, any> }>(`/api/clients/${client!.id}/eco/formats`,
        { body: { kind, upload_ids: ins.upload_ids, config, name: name.trim(), marketplace: marketplace.trim() } })
      onSaved(r.key, r.summary)
    } catch (e: any) {
      setErr(e.message)
    }
  }
  return (
    <Card>
      <CardHeader><CardTitle>Map the columns</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p className="text-xs text-muted-foreground">{ins.error} Pick the column for each item; leave out what the report doesn't have. {kind === 'settlement' && 'The marketplace\'s charges are worked out as sale value − TCS − TDS − amount paid, so fee columns are not needed.'}</p>
        {(ins.tables?.length ?? 0) > 1 && (
          <div className="max-w-sm"><Label>Table</Label>
            <Select value={t} onChange={(e) => setT(Number(e.target.value))} aria-label="Table">
              {ins.tables!.map((x, i) => <option key={i} value={i}>{x.file} · {x.sheet} ({x.columns.length} columns)</option>)}
            </Select></div>
        )}
        <div className="grid gap-2 sm:grid-cols-2">
          {ins.fields.map(([k, label, req]) => (
            <div key={k} className="flex items-center gap-2">
              <span className="w-48 shrink-0 text-xs">{label}{req && <span className="text-danger"> *</span>}</span>
              <Select className="h-8 text-xs" value={map[k] ?? ''} onChange={(e) => setMap({ ...map, [k]: e.target.value })} aria-label={label}>
                <option value="">—</option>
                {table.columns.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select>
            </div>
          ))}
        </div>
        {kind === 'sales' && (
          <div className="grid gap-2 sm:grid-cols-2">
            <div><Label hint="Leave empty if every row is an invoice">Column telling invoice from return</Label>
              <Select className="h-8 text-xs" value={typeCol} onChange={(e) => setTypeCol(e.target.value)} aria-label="Document type column">
                <option value="">Every row is an invoice</option>
                {table.columns.map((c) => <option key={c} value={c}>{c}</option>)}
              </Select></div>
            {typeCol && <div><Label hint="Comma separated, e.g. Sale, Shipment">Values that mean a sale (invoice)</Label>
              <Input className="h-8 text-xs" value={saleValues} onChange={(e) => setSaleValues(e.target.value)} aria-label="Sale values" /></div>}
            {typeCol && <div><Label hint="Comma separated, e.g. Return, Refund">Values that mean a credit note</Label>
              <Input className="h-8 text-xs" value={cnValues} onChange={(e) => setCnValues(e.target.value)} aria-label="Credit note values" /></div>}
            {typeCol && <div><Label hint="Comma separated, e.g. Cancel, FreeReplacement">Values not to book</Label>
              <Input className="h-8 text-xs" value={skipValues} onChange={(e) => setSkipValues(e.target.value)} aria-label="Values not booked" /></div>}
            {typeCol && <div><Label hint="Comma separated, e.g. Shipped, In Transit">Values that mean still in transit (pending)</Label>
              <Input className="h-8 text-xs" value={pendingValues} onChange={(e) => setPendingValues(e.target.value)} aria-label="In transit values" /></div>}
            {typeCol && <div><Label hint="Comma separated, e.g. Debit Note">Values that mean a debit note (reverses a cash back)</Label>
              <Input className="h-8 text-xs" value={dnValues} onChange={(e) => setDnValues(e.target.value)} aria-label="Debit note values" /></div>}
            {typeCol && <p className="text-xs text-muted-foreground sm:col-span-2">Rows with any other value are left out and listed, never guessed.</p>}
          </div>
        )}
        <div className="flex flex-wrap items-end gap-2">
          <Button size="sm" variant="outline" onClick={tryIt}>Try it</Button>
          <div className="min-w-56 flex-1"><Label>Save as</Label><Input className="h-8 text-xs" value={name} placeholder="e.g. Meesho sales report" onChange={(e) => setName(e.target.value)} aria-label="Format name" /></div>
          <Button size="sm" disabled={!summary || !name.trim() || !marketplace.trim()} onClick={save}>Save the mapping</Button>
        </div>
        {!marketplace.trim() && <p className="text-xs text-muted-foreground">Name the marketplace above to save.</p>}
        {summary && <Summary kind={kind} s={summary} />}
        {err && <p className="text-sm text-danger">{err}</p>}
      </CardContent>
    </Card>
  )
}

// ---- the marketplace tab of New sales batch -------------------------------------------------------------
export function EcoSalesNew() {
  const { client, org } = useAuth()
  const books = org?.provider === 'tally' ? 'Tally' : 'Zoho'
  const nav = useNavigate()
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const { data: st } = useQuery<any>({ queryKey: ['eco-settings', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/eco-settings`), enabled: !!org })
  async function go(x: { upload_ids: number[]; format_key: string; marketplace: string }) {
    try {
      const b = await api<any>(`/api/clients/${client!.id}/eco/sales-batches`, { body: { org_id: org!.id, name, ...x } })
      nav(`/sales/${b.id}`)
    } catch (e: any) {
      setErr(e.message)
    }
  }
  const modeText: Record<string, string> = { marketplace: 'one B2C customer per marketplace', common: `one B2C customer for every marketplace (${st?.settings?.common_name})`, individual: 'the buyer\'s own name where the report gives one' }
  return (
    <Card>
      <CardHeader><CardTitle>Marketplace sales</CardTitle></CardHeader>
      <CardContent className="space-y-3">
        {st && (
          <div className="flex items-start gap-2 rounded-md border border-border bg-muted/40 px-3 py-2 text-xs">
            <Settings2 className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />
            <div className="flex-1">{st.settings.configured ? 'B2C sales are billed to ' : 'Not set yet: B2C sales will be billed to '}{modeText[st.settings.customer_mode]}. B2B sales (with the buyer\'s GSTIN) go to that buyer.
              {' '}<Link to="/sales/marketplaces" className="text-primary hover:underline">Change in Marketplace settings</Link></div>
          </div>
        )}
        <EcoUpload kind="sales" onReady={go} />
        <div className="max-w-sm"><Label>Batch name</Label><Input value={name} placeholder="e.g. Amazon April 2026" onChange={(e) => setName(e.target.value)} /></div>
        {err && <p className="text-sm text-danger">{err}</p>}
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
          <li>Invoices and credit notes (returns, refunds, cash back) are read together and reviewed like other sales, then posted to {books} as invoices and credit notes.</li>
          <li>A cancelled order whose invoice is in the same report is dropped with it. Invoices {books} already has are set aside.</li>
          <li>Payments come from the settlement report: <Link to="/sales/settlements" className="text-primary hover:underline">Settlements</Link>.</li>
        </ul>
      </CardContent>
    </Card>
  )
}

// ---- settings -------------------------------------------------------------------------------------------
export function MarketplaceSettingsPage() {
  const { org, can } = useAuth()
  const books = org?.provider === 'tally' ? 'Tally' : 'Zoho'
  const qc = useQueryClient()
  const { data } = useQuery<any>({ queryKey: ['eco-settings', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/eco-settings`), enabled: !!org })
  const [f, setF] = useState<any>(null)
  const [msg, setMsg] = useState('')
  useEffect(() => { if (data) setF({ ...data.settings, gst_locations: data.gst_locations ?? {} }) }, [data])
  const save = useMutation({
    mutationFn: () => api(`/api/orgs/${org!.id}/eco-settings`, { method: 'PUT', body: f }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['eco-settings', org?.id] }); setMsg('Saved.') },
    onError: (e: Error) => setMsg(e.message),
  })
  if (!org) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!data || !f) return <p className="text-sm text-muted-foreground">Loading…</p>
  const assets = data.accounts.filter((a: any) => /asset|receivable/i.test(a.account_type ?? '') || /tcs|tds/i.test(a.name))
  return (
    <div className="mx-auto max-w-6xl space-y-4 [&>*:not(nav)]:max-w-3xl">
      <div><h1 className="text-xl font-semibold">Sales</h1><p className="text-sm text-muted-foreground">How marketplace sales and payouts of {org.name} are booked.</p></div>
      <PageTabs />
      <Card>
        <CardHeader><CardTitle>HSN codes</CardTitle></CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p className="text-xs text-muted-foreground">Zoho needs 6 digits or more. Reports that give a short HSN are posted with the full code set here; one without a full code is held. One per line: report HSN = full code.</p>
          <textarea className="h-24 w-full max-w-sm rounded-md border border-border bg-background p-2 font-mono text-xs" aria-label="HSN codes"
            defaultValue={Object.entries(f.hsn_map ?? {}).map(([k, v]) => `${k} = ${v}`).join('\n')}
            onChange={(e) => setF({ ...f, hsn_map: Object.fromEntries(e.target.value.split('\n').map((l) => l.split('=').map((x) => x.trim())).filter((p) => p[0] && p[1])) })} />
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Items</CardTitle></CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p className="text-xs text-muted-foreground">Each line goes to Zoho with an item: the Zoho item mapped to the report's SKU here, else the Zoho item with that SKU or name, else the default item. The report's product description goes on the line.</p>
          <Label>Default item (its Zoho name)</Label>
          <Input className="max-w-sm" value={f.default_item ?? ''} placeholder="the item named like the income account, e.g. Sales" onChange={(e) => setF({ ...f, default_item: e.target.value })} />
          <Label>SKU = Zoho item name, one per line</Label>
          <textarea className="h-24 w-full max-w-lg rounded-md border border-border bg-background p-2 font-mono text-xs" aria-label="SKU items"
            defaultValue={Object.entries(f.item_map ?? {}).map(([k, v]) => `${k} = ${v}`).join('\n')}
            onChange={(e) => setF({ ...f, item_map: Object.fromEntries(e.target.value.split('\n').map((l) => { const i = l.indexOf('='); return i < 0 ? ['', ''] : [l.slice(0, i).trim(), l.slice(i + 1).trim()] }).filter((p) => p[0] && p[1])) })} />
        </CardContent>
      </Card>
      <RuleSettings f={f} setF={setF} data={data} orgId={org.id} onLoaded={() => { qc.invalidateQueries({ queryKey: ['eco-settings', org?.id] }); setMsg('Settings file loaded.') }} onMsg={setMsg} />
      <GstRegistrations gstins={f.gstins ?? []} main={data.company_gstin} onChange={(g) => setF({ ...f, gstins: g })}
        zohoGstins={(data.registrations ?? []).filter((g: string) => g !== data.company_gstin && !(f.gstins ?? []).includes(g))}
        locations={data.locations ?? []} tied={f.gst_locations ?? {}} onTie={(g, id) => setF({ ...f, gst_locations: { ...(f.gst_locations ?? {}), [g]: id || null } })} />
      <Card>
        <CardHeader><CardTitle>Who B2C sales are billed to</CardTitle></CardHeader>
        <CardContent className="space-y-2 text-sm">
          {[['marketplace', 'One customer per marketplace', 'Amazon B2C, Flipkart B2C …'], ['common', 'One customer for all marketplaces', 'Every marketplace\'s B2C sales to one account'],
            ['individual', 'The buyer\'s own name', 'Where the report gives a real name; otherwise the marketplace\'s B2C customer']].map(([v, l, h]) => (
            <label key={v} className="flex cursor-pointer items-start gap-2"><input type="radio" className="mt-1" checked={f.customer_mode === v} onChange={() => setF({ ...f, customer_mode: v })} />
              <span><span className="font-medium">{l}</span><span className="block text-xs text-muted-foreground">{h}</span></span></label>
          ))}
          {f.customer_mode === 'common'
            ? <div className="max-w-sm"><Label>Customer name in {books}</Label><Input value={f.common_name} onChange={(e) => setF({ ...f, common_name: e.target.value })} /></div>
            : <div className="grid gap-2 sm:grid-cols-3">{data.marketplaces.map((m: string) => (
              <div key={m}><Label>{m}</Label><Input value={f.names?.[m] ?? ''} onChange={(e) => setF({ ...f, names: { ...f.names, [m]: e.target.value } })} aria-label={`${m} B2C customer`} /></div>))}</div>}
          <p className="text-xs text-muted-foreground">Sales with the buyer's GSTIN (B2B) always go to that buyer's own customer. Status in {books}: {data.marketplaces.map((m: string) => `${data.b2c[m].name} ${data.b2c[m].in_zoho ? '✓' : `(not in ${books} yet)`}`).join(' · ')}. A missing one can be created from the sales review.</p>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Payouts</CardTitle></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p className="text-xs text-muted-foreground">The marketplace's commission, fees, shipping and ads are not booked as expenses here: they are paid to the marketplace (its vendor account) from the same bank the payout reached, and set against its open bills (fee invoices) or left open to knock off later.</p>
          <div className="grid gap-2 sm:grid-cols-3">{data.marketplaces.map((m: string) => (
            <div key={m}><Label>{m} as a vendor</Label>
              <Select value={f.vendors?.[m] ?? ''} onChange={(e) => setF({ ...f, vendors: { ...f.vendors, [m]: e.target.value ? Number(e.target.value) : null } })} aria-label={`${m} vendor`}>
                <option value="">—</option>{data.vendors.map((v: any) => <option key={v.id} value={v.id}>{v.name}</option>)}
              </Select></div>))}</div>
          <label className="flex items-center gap-2 text-xs"><input type="checkbox" checked={f.apply_bills} onChange={(e) => setF({ ...f, apply_bills: e.target.checked })} /> Set the charges against the vendor's open bills, oldest first</label>
          <div className="grid gap-2 sm:grid-cols-2">
            {[['tcs_account_id', 'TCS receivable account'], ['tds_account_id', 'TDS receivable account (194-O)']].map(([k, l]) => (
              <div key={k}><Label>{l}</Label>
                <Select value={f[k] ?? ''} onChange={(e) => setF({ ...f, [k]: e.target.value ? Number(e.target.value) : null })} aria-label={l}>
                  <option value="">—</option>{(assets.length ? assets : data.accounts).map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
                </Select></div>))}
            <div><Label>Reimbursements credited back to</Label>
              <Select value={f.reimburse_account_id ?? ''} onChange={(e) => setF({ ...f, reimburse_account_id: e.target.value ? Number(e.target.value) : null })} aria-label="Reimbursements credited back to">
                <option value="">—</option>{data.accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </Select>
              <p className="mt-1 text-xs text-muted-foreground">Money the marketplace pays back for lost or damaged stock: credited to this account (where the loss was booked), not to income.</p></div>
            <div><Label>Charges account for vendor credits</Label>
              <Select value={f.fee_refund_account_id ?? ''} onChange={(e) => setF({ ...f, fee_refund_account_id: e.target.value ? Number(e.target.value) : null })} aria-label="Charges account for vendor credits">
                <option value="">—</option>{data.accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </Select>
              <p className="mt-1 text-xs text-muted-foreground">A reimbursement of the marketplace's own charges goes in as a vendor credit to its vendor, crediting this account, and refunded into the payout's bank.</p></div>
            <div className="sm:col-span-2"><Label>Reimbursements: text in the line = account or vendor credit, one per line</Label>
              <textarea className="h-28 w-full rounded-md border border-border bg-background p-2 font-mono text-xs" aria-label="Reimbursement rules"
                defaultValue={(f.reimbursement_rules ?? []).map((r: any) => `${r.match} = ${r.to}`).join('\n')}
                onChange={(e) => setF({ ...f, reimbursement_rules: e.target.value.split('\n').map((l) => { const i = l.lastIndexOf('='); return i < 0 ? null : { match: l.slice(0, i).trim(), to: l.slice(i + 1).trim().toLowerCase() } }).filter((r) => r && r.match && (r.to === 'account' || r.to === 'vendor credit')) })} />
              <p className="mt-1 text-xs text-muted-foreground">"account": credited back to the reimbursements account above. "vendor credit": a refund of the marketplace's charges. A reimbursement no line matches is held and asked about.</p></div>
          </div>
        </CardContent>
      </Card>
      <div className="flex items-center justify-end gap-3">
        {msg && <span className="text-sm text-muted-foreground">{msg}</span>}
        <Button disabled={!can('sales:approve') || save.isPending} onClick={() => save.mutate()}>Save</Button>
      </div>
    </div>
  )
}

function lines(o: Record<string, any> | undefined) { return Object.entries(o ?? {}).map(([k, v]) => `${k} = ${v}`).join('\n') }
function parseLines(t: string) {
  return Object.fromEntries(t.split('\n').map((l) => { const i = l.indexOf('='); return i < 0 ? ['', ''] : [l.slice(0, i).trim(), l.slice(i + 1).trim()] }).filter((p) => p[0] && p[1]))
}

/** Numbering, TDS/TCS rates, settlement accounts, warehouses, state spellings, books-locked date, and the settings file. */
function RuleSettings({ f, setF, data, orgId, onLoaded, onMsg }: { f: any; setF: (x: any) => void; data: any; orgId: number; onLoaded: () => void; onMsg: (m: string) => void }) {
  const { org } = useAuth()
  const books = org?.provider === 'tally' ? 'Tally' : 'Zoho'
  const num = (m: string) => f.numbering?.[m] ?? {}
  const setNum = (m: string, k: string, v: string) => setF({ ...f, numbering: { ...(f.numbering ?? {}), [m]: { when: 'clash', ...num(m), [k]: v } } })
  const rate = (m: string, k: string) => f.rates?.[m]?.[k] ?? ''
  const setRate = (m: string, k: string, v: string) => setF({ ...f, rates: { ...(f.rates ?? {}), [m]: { ...(f.rates?.[m] ?? {}), [k]: v === '' ? null : v } } })
  const preview = (m: string) => { const n = num(m); return n.prefix || n.suffix ? `${n.prefix ?? ''}BLR8-12345${n.suffix ?? ''}` : '' }
  async function load(file: File) {
    try {
      const j = JSON.parse(await file.text())
      await api(`/api/orgs/${orgId}/eco-settings/file`, { body: { marketplace_settings: j.marketplace_settings ?? j } })
      onLoaded()
    } catch (e: any) { onMsg(e.message ?? String(e)) }
  }
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2"><CardTitle>Rules per marketplace</CardTitle>
        <span className="flex gap-2">
          <Button size="sm" variant="outline" onClick={() => download(`/api/orgs/${orgId}/eco-settings/file`, 'Marketplace settings.json').catch((e) => onMsg(e.message))}><Download className="h-3.5 w-3.5" /> Settings file</Button>
          <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-border px-2.5 py-1 text-xs hover:bg-muted"><UploadCloud className="h-3.5 w-3.5" /> Load a file
            <input type="file" accept=".json,application/json" className="hidden" onChange={(e) => { const x = e.target.files?.[0]; if (x) load(x); e.target.value = '' }} /></label>
        </span>
      </CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-xs">
            <thead className="text-left text-muted-foreground"><tr>
              <th className="py-1 pr-2 font-medium">Marketplace</th><th className="pr-2 font-medium">Number prefix</th><th className="pr-2 font-medium">Suffix</th>
              <th className="pr-2 font-medium">Apply</th><th className="pr-2 font-medium">Looks like</th><th className="pr-2 font-medium">TDS %</th><th className="pr-2 font-medium">TCS %</th><th className="font-medium">Settlement account</th></tr></thead>
            <tbody>{data.marketplaces.map((m: string) => (
              <tr key={m} className="border-t border-border">
                <td className="py-1.5 pr-2 font-medium">{m}</td>
                <td className="pr-2"><Input className="h-7 w-20 text-xs" value={num(m).prefix ?? ''} onChange={(e) => setNum(m, 'prefix', e.target.value)} placeholder="AMZ-" aria-label={`${m} prefix`} /></td>
                <td className="pr-2"><Input className="h-7 w-20 text-xs" value={num(m).suffix ?? ''} onChange={(e) => setNum(m, 'suffix', e.target.value)} placeholder="/26-27" aria-label={`${m} suffix`} /></td>
                <td className="pr-2"><Select className="h-7 text-xs" value={num(m).when ?? 'clash'} onChange={(e) => setNum(m, 'when', e.target.value)} aria-label={`${m} apply prefix`}>
                  <option value="clash">Only if {books} has the number</option><option value="always">Always</option><option value="sequence">Own running number</option></Select></td>
                <td className="pr-2 font-mono text-muted-foreground">{preview(m)}</td>
                <td className="pr-2"><Input className="h-7 w-16 text-xs" inputMode="decimal" value={rate(m, 'tds')} placeholder="0.1" onChange={(e) => setRate(m, 'tds', e.target.value)} aria-label={`${m} TDS rate`} /></td>
                <td className="pr-2"><Input className="h-7 w-16 text-xs" inputMode="decimal" value={rate(m, 'tcs')} placeholder="0.5" onChange={(e) => setRate(m, 'tcs', e.target.value)} aria-label={`${m} TCS rate`} /></td>
                <td><Select className="h-7 text-xs" value={f.settlement_accounts?.[m] ?? ''} onChange={(e) => setF({ ...f, settlement_accounts: { ...(f.settlement_accounts ?? {}), [m]: e.target.value ? Number(e.target.value) : null } })} aria-label={`${m} settlement account`}>
                  <option value="">—</option>{data.banks.map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select></td>
              </tr>))}</tbody>
          </table>
          <table className="mt-3 w-full text-xs">
            <thead className="text-left text-muted-foreground"><tr>
              <th className="py-1 pr-2 font-medium">Reading the report</th><th className="pr-2 font-medium">Prices include GST</th>
              <th className="pr-2 font-medium">Invoice date column</th><th className="pr-2 font-medium">Rows repeat the total</th>
              <th className="pr-2 font-medium">Tolerance ₹</th><th className="pr-2 font-medium">First number</th>
              <th className="pr-2 font-medium">E-commerce operator per GSTIN</th><th className="pr-2 font-medium">COD account</th><th className="font-medium">Fee account</th></tr></thead>
            <tbody>{data.marketplaces.map((m: string) => { const c = f.channels?.[m] ?? {}; const set = (k: string, v: any) => setF({ ...f, channels: { ...(f.channels ?? {}), [m]: { ...c, [k]: v } } })
              return (
              <tr key={m} className="border-t border-border">
                <td className="py-1.5 pr-2 font-medium">{m}</td>
                <td className="pr-2"><Select className="h-7 text-xs" value={c.inclusive == null ? '' : c.inclusive ? 'yes' : 'no'} onChange={(e) => set('inclusive', e.target.value === '' ? null : e.target.value === 'yes')} aria-label={`${m} inclusive`}>
                  <option value="">Company default</option><option value="yes">Yes</option><option value="no">No</option></Select></td>
                <td className="pr-2"><Input className="h-7 w-32 text-xs" value={c.date_column ?? ''} placeholder="as built in" onChange={(e) => set('date_column', e.target.value)} aria-label={`${m} date column`} /></td>
                <td className="pr-2"><Select className="h-7 text-xs" value={c.repeated_total ?? 'auto'} onChange={(e) => set('repeated_total', e.target.value === 'auto' ? null : e.target.value)} aria-label={`${m} repeated total`}>
                  <option value="auto">Find out</option><option value="yes">Yes</option><option value="no">No</option></Select></td>
                <td className="pr-2"><Input className="h-7 w-14 text-xs" inputMode="decimal" value={c.tolerance ?? ''} placeholder={String(f.tolerance ?? 1)} onChange={(e) => set('tolerance', e.target.value === '' ? null : e.target.value)} aria-label={`${m} tolerance`} /></td>
                <td className="pr-2"><Input className="h-7 w-16 text-xs" inputMode="numeric" value={c.start_seq ?? ''} placeholder="1" onChange={(e) => set('start_seq', e.target.value === '' ? null : e.target.value)} aria-label={`${m} first number`} /></td>
                <td className="pr-2"><Input className="h-7 w-48 text-xs" defaultValue={Object.entries(c.operators ?? {}).map(([g, v]) => `${g}=${v}`).join('; ')} placeholder="29ABC…=Amazon-KA; *=Amazon" onChange={(e) => set('operators', parseLines(e.target.value.replace(/;/g, '\n')))} aria-label={`${m} operators`} /></td>
                <td className="pr-2"><Select className="h-7 text-xs" value={c.cod_account_id ?? ''} onChange={(e) => set('cod_account_id', e.target.value ? Number(e.target.value) : null)} aria-label={`${m} COD account`}>
                  <option value="">—</option>{data.banks.map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select></td>
                <td><Select className="h-7 text-xs" value={c.fee_account_id ?? ''} onChange={(e) => set('fee_account_id', e.target.value ? Number(e.target.value) : null)} aria-label={`${m} fee account`}>
                  <option value="">—</option>{data.accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></td>
              </tr>) })}</tbody>
          </table>
          <div className="mt-2 flex flex-wrap items-center gap-4 text-xs">
            <label className="flex items-center gap-1"><input type="checkbox" checked={f.inclusive_default !== false} onChange={(e) => setF({ ...f, inclusive_default: e.target.checked })} /> Company default: prices include GST</label>
            <label className="flex items-center gap-1">A debit note reversing an earlier month's credit
              <Select className="h-7 text-xs" value={f.debit_note_earlier ?? 'net'} onChange={(e) => setF({ ...f, debit_note_earlier: e.target.value })} aria-label="Earlier month debit note">
                <option value="net">Net into the order's next credit note</option><option value="debit_note">Post a debit note</option></Select></label>
            <label className="flex items-center gap-1">Tolerance ₹ <Input className="h-7 w-14 text-xs" inputMode="decimal" value={f.tolerance ?? 1} onChange={(e) => setF({ ...f, tolerance: e.target.value })} aria-label="Tolerance" /></label>
            <span className="text-muted-foreground">Invoice date column: a column name in the report to take the invoice date from. Operators: the Zoho e-commerce operator for each GSTIN (* = any); blank = found from Zoho by the marketplace's name and state. First number: with "Own running number", invoices get prefix + number + suffix, the report's number kept beside it.</span>
          </div>
          <table className="mt-3 w-full text-xs">
            <thead className="text-left text-muted-foreground"><tr>
              <th className="py-1 pr-2 font-medium">Web-store payments</th><th className="pr-2 font-medium">Payment gateway → account it is received into</th>
              <th className="font-medium">Your own words for a payment method</th></tr></thead>
            <tbody>{data.marketplaces.map((m: string) => { const c = f.channels?.[m] ?? {}; const acc: Record<string, any> = c.accounts ?? {}
              const setAcc = (a: Record<string, any>) => setF({ ...f, channels: { ...(f.channels ?? {}), [m]: { ...c, accounts: a } } })
              return (
              <tr key={m} className="border-t border-border align-top">
                <td className="py-1.5 pr-2 font-medium">{m}</td>
                <td className="py-1 pr-2"><div className="flex flex-col gap-1">
                  {Object.entries(acc).map(([meth, aid]) => (
                    <div key={meth} className="flex items-center gap-1"><span className="w-28 truncate">{meth}</span>
                      <Select className="h-7 text-xs" value={aid ?? ''} onChange={(e) => setAcc({ ...acc, [meth]: e.target.value ? Number(e.target.value) : null })} aria-label={`${m} ${meth} account`}>
                        <option value="">—</option>{data.banks.map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select>
                      <button type="button" className="text-muted-foreground hover:text-foreground" onClick={() => { const a = { ...acc }; delete a[meth]; setAcc(a) }} aria-label={`Remove ${meth}`}>×</button></div>))}
                  <Input className="h-7 w-40 text-xs" placeholder="Add gateway, e.g. Razorpay" aria-label={`${m} add gateway`}
                    onKeyDown={(e) => { const v = (e.target as HTMLInputElement).value.trim(); if (e.key === 'Enter' && v) { e.preventDefault(); setAcc({ ...acc, [v]: null }); (e.target as HTMLInputElement).value = '' } }} /></div></td>
                <td className="py-1"><Input className="h-7 w-64 text-xs" defaultValue={Object.entries(c.methods ?? {}).map(([t, v]) => `${t}=${v}`).join('; ')}
                  placeholder="gift card=store_credit; Manual=cod" onChange={(e) => setF({ ...f, channels: { ...(f.channels ?? {}), [m]: { ...c, methods: parseLines(e.target.value.replace(/;/g, '\n')) } } })} aria-label={`${m} payment words`} /></td>
              </tr>) })}</tbody>
          </table>
          <div className="mt-2 flex flex-wrap items-center gap-4 text-xs">
            <label className="flex items-center gap-1">Store credit, gift cards, loyalty points
              <Select className="h-7 text-xs" value={f.store_credit?.mode ?? 'credit_note'} onChange={(e) => setF({ ...f, store_credit: { ...(f.store_credit ?? {}), mode: e.target.value } })} aria-label="Store credit booked as">
                <option value="credit_note">Credit note to Sales Discount (no GST)</option><option value="liability">Receipt from a liability account</option></Select></label>
            {f.store_credit?.mode === 'liability' && <label className="flex items-center gap-1">Liability account
              <Select className="h-7 text-xs" value={f.store_credit?.account_id ?? ''} onChange={(e) => setF({ ...f, store_credit: { ...(f.store_credit ?? {}), account_id: e.target.value ? Number(e.target.value) : null } })} aria-label="Store credit liability account">
                <option value="">—</option>{data.banks.map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select></label>}
            <span className="text-muted-foreground">For your own website: upload its transactions export (Shopify › Orders › Export transactions) under Settlements. Each order's money is split by how it was paid: each gateway into its account (type the gateway's name as the export shows it, press Enter, then pick the account), cash on delivery into the COD account above, store credit as chosen here. Receipts only reach open invoices, never an advance; refunds go out of the same account against the refund's credit note. Methods are guessed from the words (store credit, gift card, COD); add your own words if the export uses others.</span>
          </div>
          <table className="mt-3 w-full text-xs">
            <thead className="text-left text-muted-foreground"><tr>
              <th className="py-1 pr-2 font-medium">Settlement account entries</th><th className="pr-2 font-medium">Receipts</th><th className="pr-2 font-medium">Payouts as transfers to</th>
              <th className="pr-2 font-medium">Pay its bills from the settlement account</th><th className="font-medium">Monthly TDS / TCS to receivables</th></tr></thead>
            <tbody>{data.marketplaces.map((m: string) => { const r = f.settlement?.[m] ?? {}; const set = (k: string, v: any) => setF({ ...f, settlement: { ...(f.settlement ?? {}), [m]: { ...r, [k]: v, ...(k === 'payout_bank_id' ? { transfers: !!v } : {}) } } })
              return (
              <tr key={m} className="border-t border-border">
                <td className="py-1.5 pr-2 font-medium">{m}</td>
                <td className="pr-2"><Select className="h-7 text-xs" value={f.channels?.[m]?.receipts ?? 'payout'} onChange={(e) => setF({ ...f, channels: { ...(f.channels ?? {}), [m]: { ...(f.channels?.[m] ?? {}), receipts: e.target.value === 'day' ? 'day' : null } } })} aria-label={`${m} receipts`}>
                  <option value="payout">One per payout / settlement ID</option><option value="day">One per invoice date</option></Select></td>
                <td className="pr-2"><Select className="h-7 text-xs" value={r.transfers ? r.payout_bank_id ?? '' : ''} onChange={(e) => set('payout_bank_id', e.target.value ? Number(e.target.value) : null)} aria-label={`${m} payout bank`}>
                  <option value="">Off (I book them)</option>{data.banks.filter((b: any) => b.id !== f.settlement_accounts?.[m]).map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}</Select></td>
                <td className="pr-2"><input type="checkbox" checked={!!r.fee_bills} onChange={(e) => set('fee_bills', e.target.checked)} aria-label={`${m} pay bills`} /></td>
                <td><Select className="h-7 text-xs" value={r.tds_tcs ? r.tds_tcs_entry ?? 'transfer' : ''} onChange={(e) => setF({ ...f, settlement: { ...(f.settlement ?? {}), [m]: { ...r, tds_tcs: !!e.target.value, tds_tcs_entry: e.target.value || 'transfer' } } })} aria-label={`${m} TDS TCS`}>
                  <option value="">Off (I book them)</option><option value="transfer">As transfers</option><option value="journal">As journals</option></Select></td>
              </tr>) })}</tbody>
          </table>
          <p className="mt-1 text-xs text-muted-foreground">All off unless you switch them on, so nothing you already book by hand is doubled. Receipts always go into the settlement account picked for the upload. Transfers move each payout from it to the bank. Bills: the marketplace's open bills dated up to the settlement's last payout are paid from it on each bill's date. TDS / TCS: each ended month at the rates above on net taxable value (sales less credit notes), per GSTIN, with the report's own figures beside them to check against 26AS and GSTR-2B. If Zoho refuses a transfer into a receivable account, choose journals.</p>
          <p className="mt-1 text-xs text-muted-foreground">Marketplaces restart their invoice numbers each year. An invoice whose number {books} already has for another order is posted with the prefix / suffix (or every invoice, with "Always"); the review shows the number it goes in under. TDS and TCS rates are a percent of net taxable value (sales less credit notes), shown beside the report's own figures.</p>
        </div>
        <div className="grid gap-3 sm:grid-cols-2">
          <div><Label>Warehouses: code = seller GSTIN, one per line</Label>
            <textarea className="h-24 w-full rounded-md border border-border bg-background p-2 font-mono text-xs" aria-label="Warehouses"
              defaultValue={(f.warehouses ?? []).map((w: any) => `${w.code} = ${w.gstin}`).join('\n')}
              onChange={(e) => setF({ ...f, warehouses: Object.entries(parseLines(e.target.value)).map(([code, gstin]) => ({ code, gstin })) })} />
            <p className="mt-1 text-xs text-muted-foreground">A warehouse or fulfilment-centre code (e.g. HYD8), or the start of the invoice number, to the GSTIN it ships under ({(data.registrations ?? []).join(', ') || 'set the company GSTIN first'}). With several GSTINs, a document with no seller GSTIN and no mapped warehouse is held.</p></div>
          <div><Label>More state spellings: name = Zoho code</Label>
            <textarea className="h-24 w-full rounded-md border border-border bg-background p-2 font-mono text-xs" aria-label="States"
              defaultValue={lines(f.states)} onChange={(e) => setF({ ...f, states: parseLines(e.target.value) })} />
            <p className="mt-1 text-xs text-muted-foreground">On top of the built-in list (which knows AD, OD, TS, CH, MN, AR …). E.g. Keralam = KL. A ship-to state neither list knows is held.</p></div>
          <div className="sm:col-span-2"><Label>Product master: SKU or product name = Zoho item | HSN | GST rate, one per line</Label>
            <textarea className="h-28 w-full rounded-md border border-border bg-background p-2 font-mono text-xs" aria-label="Product master"
              defaultValue={(f.products ?? []).map((p: any) => `${p.key} = ${p.item ?? ''} | ${p.hsn ?? ''} | ${p.rate ?? ''}`).join('\n')}
              onChange={(e) => setF({ ...f, products: e.target.value.split('\n').map((l) => { const i = l.indexOf('='); if (i < 0) return null
                const [item, hsn, rate] = l.slice(i + 1).split('|').map((x) => x.trim()); return { key: l.slice(0, i).trim(), item: item || null, hsn: hsn || null, rate: rate || null } }).filter((x: any) => x && x.key) })} />
            <p className="mt-1 text-xs text-muted-foreground">E.g. <span className="font-mono">KEBOSHPO127156255 = Bond Repair Shampoo | 33051090 | 18</span>. The GST rate of each line comes from here, not from the report (a web store may mark a product not taxable by mistake); a different report rate is posted at the master's rate and listed. 0% is allowed only for products marked <span className="font-mono">exempt</span>, <span className="font-mono">nil</span> or 0 here. Leave the item or HSN empty to keep the report's.</p></div>
          <div><Label>Books locked up to</Label>
            <Input type="date" className="max-w-48" value={f.lock_date ?? ''} onChange={(e) => setF({ ...f, lock_date: e.target.value || null })} aria-label="Books locked up to" />
            <p className="mt-1 text-xs text-muted-foreground">Nothing dated on or before it is posted; such documents and payouts are listed to handle by hand.</p></div>
          <div><Label>Sales Discount account</Label>
            <Select value={f.discount_account_id ?? ''} onChange={(e) => setF({ ...f, discount_account_id: e.target.value ? Number(e.target.value) : null })} aria-label="Sales Discount account">
              <option value="">—</option>{data.accounts.map((a: any) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select>
            <p className="mt-1 text-xs text-muted-foreground">For store credit a customer uses on your own website.</p></div>
        </div>
      </CardContent>
    </Card>
  )
}

// ---- settlements ------------------------------------------------------------------------------------------
export function SettlementsPage() {
  const { client, org, can } = useAuth()
  const nav = useNavigate()
  const [open, setOpen] = useState(false)
  const [bank, setBank] = useState('')
  const [err, setErr] = useState('')
  const { data = [] } = useQuery<any[]>({ queryKey: ['eco-settlements', client?.id], queryFn: () => api(`/api/clients/${client!.id}/eco/settlements`), enabled: !!client })
  const { data: st } = useQuery<any>({ queryKey: ['eco-settings', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/eco-settings`), enabled: !!org })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  async function go(x: { upload_ids: number[]; format_key: string; marketplace: string }) {
    try {
      const s = await api<any>(`/api/clients/${client!.id}/eco/settlements`, { body: { org_id: org!.id, bank_account_id: bank ? Number(bank) : null, ...x } })
      nav(`/sales/settlements/${s.id}`)
    } catch (e: any) {
      setErr(e.message)
    }
  }
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div><h1 className="text-xl font-semibold">Sales</h1>
          <p className="text-sm text-muted-foreground">Each payout becomes a receipt against its invoices, the refunds' credit notes set off, a TCS / TDS entry, and a payment of the marketplace's charges, all from the bank it reached.</p></div>
        <div className="flex gap-2">
          {can('sales:prepare') && <Button onClick={() => setOpen(!open)}><UploadCloud className="h-4 w-4" /> Upload a settlement</Button>}
        </div>
      </div>
      <PageTabs />
      {open && (
        <Card><CardContent className="space-y-3 pt-4">
          <div className="max-w-sm"><Label>Bank account the payouts reached</Label>
            <Select value={bank} onChange={(e) => setBank(e.target.value)} aria-label="Bank account">
              <option value="">Pick later</option>{(st?.banks ?? []).map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </Select></div>
          <EcoUpload kind="settlement" onReady={go} />
          {err && <p className="text-sm text-danger">{err}</p>}
        </CardContent></Card>
      )}
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground"><tr>
            <th className="px-4 py-2 font-medium">Settlement</th><th className="px-4 py-2 text-right font-medium">Payouts</th>
            <th className="px-4 py-2 text-right font-medium">To bank</th><th className="px-4 py-2 text-right font-medium">Charges</th>
            <th className="px-4 py-2 text-right font-medium">In Zoho</th><th className="px-4 py-2 font-medium">Created</th></tr></thead>
          <tbody>
            {data.length === 0 && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={6}>No settlements yet.</td></tr>}
            {data.map((s) => (
              <tr key={s.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-2.5 font-medium"><Link className="hover:underline" to={`/sales/settlements/${s.id}`}>{s.name}</Link>
                  <div className="text-xs font-normal text-muted-foreground">{s.marketplace} · {s.bank_name ?? 'no bank picked'}</div></td>
                <td className="px-4 py-2.5 text-right tabular-nums">{s.stats.payouts ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{money(s.stats.bank)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{money(s.stats.charges)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{s.stats.posted ?? 0}</td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(s.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

export function SettlementReviewPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [msg, setMsg] = useState('')
  const [tab, setTab] = useState<'payouts' | 'zoho'>('payouts')
  const [open, setOpen] = useState<number | null>(null)
  const key = ['eco-settlement', id]
  const { data } = useQuery<any>({ queryKey: key, queryFn: () => api(`/api/eco-settlements/${id}`) })
  const refresh = () => { qc.invalidateQueries({ queryKey: key }); qc.invalidateQueries({ queryKey: ['eco-zoho', id] }) }
  const act = useMutation({
    mutationFn: ({ path, body, method }: { path: string; body?: any; method?: string }) => api<any>(`/api/eco-settlements/${id}${path}`, { body, method }),
    onSuccess: (r: any) => { refresh(); if (r?.approved !== undefined) setMsg(`Approved ${r.approved}${r.need_fixing ? `; ${r.need_fixing} still need fixing` : ''}.`) },
    onError: (e: Error) => setMsg(e.message),
  })
  if (!data) return <p className="text-sm text-muted-foreground">Loading…</p>
  const s = data.settlement
  const tone = (st: string) => (st === 'posted' || st === 'approved' ? 'high' : st === 'skipped' ? 'neutral' : 'medium') as any
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h1 className="text-xl font-semibold">{s.name}</h1>
          <p className="text-sm text-muted-foreground">{s.marketplace} · {s.org_name} · {(s.stats.files ?? []).join(', ')}</p></div>
        <div className="flex items-end gap-2">
          <div><Label>Bank account</Label>
            <Select value={s.bank_account_id ?? ''} disabled={!can('sales:prepare')} aria-label="Bank account"
              onChange={(e) => act.mutate({ path: '', method: 'PUT', body: { bank_account_id: e.target.value ? Number(e.target.value) : null } })}>
              <option value="">Pick the bank</option>{data.banks.map((b: any) => <option key={b.id} value={b.id}>{b.name}</option>)}
            </Select></div>
          {can('sales:prepare') && !s.stats.posted && <Button variant="outline" title="Reads the uploaded files again; approved payouts stay approved"
            onClick={async () => { if (confirm('Read the settlement files again?')) { try { await api(`/api/eco-settlements/${id}/read-again`, { body: {} }); refresh() } catch (e: any) { alert(e.message) } } }}>Read files again</Button>}
          {can('sales:prepare') && !s.stats.posted && <Button variant="outline" onClick={async () => { if (confirm('Delete this settlement upload?')) { await api(`/api/eco-settlements/${id}`, { method: 'DELETE' }); nav('/sales/settlements') } }}><Trash2 className="h-4 w-4" /></Button>}
        </div>
      </div>
      <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-6">
        {[['Reached the bank', s.stats.bank], ['Sales', s.stats.sales], ['Refunds', s.stats.refunds], ['TCS', s.stats.tcs], ['TDS', s.stats.tds], ['Charges', s.stats.charges]].map(([k, v]) => (
          <div key={k} className="rounded-md border border-border px-3 py-2"><div className="text-xs text-muted-foreground">{k}</div><div className="font-medium tabular-nums">{money(v)}</div></div>))}
      </div>
      <ToFix id={id ?? ""} onFixed={refresh} canFix={can('sales:approve')} />
      {data.payouts.some((p: any) => p.status === 'approved') && <Unmatched id={id ?? ""} canSet={can('sales:approve')} onSet={refresh} />}
      {s.stats.posted > 0 && <AdvanceFifo id={id ?? ""} canPost={can('sales:approve')} />}
      {(s.stats.not_paid_out ?? []).length > 0 && <p className="text-xs text-muted-foreground">Not paid out in this file (they will be in a later one): {s.stats.not_paid_out.length} settlement group(s).</p>}
      <div className="flex items-center gap-2">
        <div className="inline-flex rounded-md border border-border p-0.5 text-sm" role="tablist">
          {([['payouts', `Payouts (${data.payouts.length})`], ['zoho', s.provider === 'tally' ? 'Post to Tally' : 'Post to Zoho']] as const).map(([v, l]) => (
            <button key={v} role="tab" aria-selected={tab === v} onClick={() => setTab(v)}
              className={cn('cursor-pointer rounded px-3 py-1', tab === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>{l}</button>))}
        </div>
        {tab === 'payouts' && can('sales:approve') && <Button size="sm" className="ml-auto" disabled={act.isPending} onClick={() => act.mutate({ path: '/approve', body: { ids: [] } })}>Approve all ready</Button>}
      </div>
      {msg && <p className="text-sm text-muted-foreground">{msg}</p>}
      {tab === 'payouts' ? (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-left text-xs text-muted-foreground"><tr>
              <th className="px-3 py-2 font-medium">Payout</th><th className="px-3 py-2 font-medium">Date</th>
              <th className="px-3 py-2 text-right font-medium">To bank</th><th className="px-3 py-2 text-right font-medium">Sales</th>
              <th className="px-3 py-2 text-right font-medium">Refunds</th><th className="px-3 py-2 text-right font-medium">TCS · TDS</th>
              <th className="px-3 py-2 text-right font-medium">Charges</th><th className="px-3 py-2 font-medium">Invoices found</th>
              <th className="px-3 py-2 font-medium">Status</th><th className="px-3 py-2"></th></tr></thead>
            <tbody>
              {data.payouts.map((p: any) => (
                <Fragment key={p.id}>
                  <tr className="cursor-pointer border-t border-border hover:bg-muted/40" onClick={() => setOpen(open === p.id ? null : p.id)}>
                    <td className="px-3 py-2 font-mono text-xs">{p.ref}</td><td className="px-3 py-2 text-xs">{p.date}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{money(p.bank)}</td><td className="px-3 py-2 text-right tabular-nums">{money(p.sales)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{money(p.refunds)}</td><td className="px-3 py-2 text-right tabular-nums">{money(p.tcs)} · {money(p.tds)}</td>
                    <td className="px-3 py-2 text-right tabular-nums">{money(p.charges)}</td>
                    <td className="px-3 py-2 text-xs">{p.orders_found ?? 0}{p.orders_missing ? <span className="text-danger"> · {p.orders_missing} not uploaded</span> : ''}</td>
                    <td className="px-3 py-2">{p.status === 'draft' && p.problems.length ? <Badge tone="medium">{p.problems.length} to fix</Badge> : <Badge tone={tone(p.status)}>{p.status === 'posted' ? 'in Zoho' : p.status === 'draft' ? 'ready' : p.status}</Badge>}</td>
                    <td className="px-3 py-2 text-right text-xs" onClick={(e) => e.stopPropagation()}>
                      {p.status === 'draft' && can('sales:prepare') && <button className="cursor-pointer text-muted-foreground hover:underline" onClick={() => act.mutate({ path: '/skip', body: { ids: [p.id] } })}>Set aside</button>}
                      {(p.status === 'approved' || (p.status === 'skipped' && !p.duplicate_of)) && can('sales:approve') && <button className="cursor-pointer text-muted-foreground hover:underline" onClick={() => act.mutate({ path: '/reopen', body: { ids: [p.id] } })}>Reopen</button>}
                    </td>
                  </tr>
                  {open === p.id && (
                    <tr className="bg-muted/20"><td colSpan={10} className="space-y-2 px-3 py-2 text-xs">
                      {[...p.problems, ...p.notes].map((x: string) => <div key={x} className="text-[oklch(0.45_0.1_70)]">{x}</div>)}
                      {p.missing?.length > 0 && <div>Not in any uploaded sales report: {p.missing.join(', ')}. Upload that period's sales report first, or the receipt stays partly as an advance.</div>}
                      <div className="grid gap-1 sm:grid-cols-2">
                        <div><div className="font-medium">Orders ({p.orders.length})</div>
                          {p.orders.slice(0, 30).map((o: any, i: number) => <div key={i} className="flex gap-2 tabular-nums"><span className="flex-1 truncate font-mono">{o.doc_no ?? o.order_id}</span><span>{money(o.value)}</span><span className="text-muted-foreground">net {money(o.net)}</span></div>)}
                          {p.orders.length > 30 && <div className="text-muted-foreground">and {p.orders.length - 30} more</div>}</div>
                        <div><div className="font-medium">Other lines</div>
                          {p.others.map((o: any, i: number) => <div key={i} className="flex gap-2 tabular-nums"><span className="flex-1 truncate">{o.what}</span><span>{money(o.net)}</span></div>)}
                          {!p.others.length && <div className="text-muted-foreground">none</div>}</div>
                      </div>
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </Card>
      ) : s.provider === 'tally' ? (
        <TallyPost kind="settlement" bid={id!} orgId={s.org_id} canPost={can('sales:post')} canPrepare={can('sales:prepare')} onPosted={refresh} />
      ) : (
        <PostToZoho previewUrl={`/api/eco-settlements/${id}/zoho-preview`} postUrl={`/api/eco-settlements/${id}/zoho-post`} queryKey={['eco-zoho', id]}
          canPost={can('sales:post')} onPosted={refresh}
          intro={`Each approved payout is posted as a customer payment into ${s.bank_name ?? 'the settlement account'} at the full invoice value, applied to its invoices (invoices already paid in Zoho are left out), and its credit notes applied to the invoices they reduce. What else goes in (the payout's transfer to the bank, the marketplace's bills paid from the settlement account, each ended month's TDS / TCS) is switched on per marketplace in Sales › Marketplaces › Rules; anything not switched on stays in the settlement account for you to book.`} />
      )}
    </div>
  )
}

type Loc = { location_id: string; name: string; is_primary: boolean; gstin: string | null }
function GstRegistrations({ gstins, main, onChange, zohoGstins, locations, tied, onTie }: {
  gstins: string[]; main: string | null; onChange: (g: string[]) => void; zohoGstins: string[]; locations: Loc[]
  tied: Record<string, string | null>; onTie: (gstin: string, locationId: string) => void
}) {
  const [add, setAdd] = useState('')
  const all = [...(main ? [main] : []), ...gstins, ...zohoGstins]
  const g = add.trim().toUpperCase()
  const bad = g && (g.length !== 15 || (main && g.slice(2, 12) !== main.slice(2, 12)))
  return (
    <Card>
      <CardHeader><CardTitle>GST registrations this Zoho org books</CardTitle></CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p className="text-xs text-muted-foreground">Each marketplace document is checked against these: one sold under any other GSTIN is shown as an error and can't be approved or posted. A company has one registration per state it sells from (for example a warehouse state); add the ones this Zoho org books. A registration kept in a separate Zoho org belongs in that org's settings.</p>
        <div className="flex flex-wrap gap-2">
          {main ? <Badge tone="info"><span className="font-mono">{main}</span>&nbsp;· company GSTIN</Badge> : <span className="text-xs text-danger">The company's GSTIN isn't set: set it in Admin first.</span>}
          {gstins.map((x) => <Badge key={x} tone="neutral"><span className="font-mono">{x}</span>
            <button className="ml-1 cursor-pointer hover:text-danger" aria-label={`Remove ${x}`} onClick={() => onChange(gstins.filter((y) => y !== x))}>×</button></Badge>)}
        </div>
        {main && <div className="flex items-end gap-2">
          <div className="max-w-xs flex-1"><Label hint="same PAN as the company">Add a registration</Label>
            <Input className="font-mono" value={add} placeholder={`27${main.slice(2, 12)}1Z…`} onChange={(e) => setAdd(e.target.value)} aria-label="GSTIN to add" /></div>
          <Button variant="outline" size="sm" disabled={!g || !!bad || gstins.includes(g) || g === main} onClick={() => { onChange([...gstins, g]); setAdd('') }}>Add</Button>
        </div>}
        {all.length > 0 && (
          <div className="space-y-1.5 border-t border-border pt-2">
            <div className="text-xs font-medium">Zoho location each GSTIN is posted under</div>
            {locations.length === 0 ? (
              <p className="text-xs text-muted-foreground">No Zoho locations read yet. If this Zoho org keeps its GSTINs as locations (head office plus other states), run Sync from Zoho in Admin; the locations then show here. Until then everything is posted under Zoho's default (head office), and documents sold under another GSTIN are held.</p>
            ) : all.map((g) => (
              <div key={g} className="flex flex-wrap items-center gap-2 text-xs">
                <span className="w-40 font-mono">{g}</span>
                <Select className="h-8 max-w-xs text-xs" value={tied[g] ?? ''} onChange={(e) => onTie(g, e.target.value)} aria-label={`Zoho location for ${g}`}>
                  <option value="">{g === main ? 'Zoho default (head office)' : 'Pick the location'}</option>
                  {locations.map((l) => <option key={l.location_id} value={l.location_id}>{l.name}{l.gstin ? ` · ${l.gstin}` : ''}{l.is_primary ? ' (head office)' : ''}</option>)}
                </Select>
                {zohoGstins.includes(g) && <span className="text-muted-foreground">from Zoho</span>}
                {tied[g] && locations.find((l) => l.location_id === tied[g])?.gstin && locations.find((l) => l.location_id === tied[g])?.gstin !== g &&
                  <span className="text-danger">that location shows another GSTIN in Zoho</span>}
              </div>
            ))}
          </div>
        )}
        {bad && <p className="text-xs text-danger">{g.length !== 15 ? 'A GSTIN has 15 characters.' : `This GSTIN's PAN isn't the company's (${main!.slice(2, 12)}): it is another business.`}</p>}
        <p className="text-xs text-muted-foreground">Save at the bottom of the page.</p>
      </CardContent>
    </Card>
  )
}


// What stops payouts from going to Zoho, each reason once, with its fix right here
function ToFix({ id, onFixed, canFix }: { id: string | number; onFixed: () => void; canFix: boolean }) {
  const qc = useQueryClient()
  const { data: f } = useQuery<any>({ queryKey: ['eco-tofix', id], queryFn: () => api(`/api/eco-settlements/${id}/to-fix`) })
  const { data: st } = useQuery<any>({ queryKey: ['eco-settings', f?.org_id], enabled: !!f?.org_id, queryFn: () => api(`/api/orgs/${f.org_id}/eco-settings`) })
  const [pick, setPick] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  if (!f) return null
  const save = async (body: any) => {
    setErr('')
    try {
      await api(`/api/orgs/${f.org_id}/eco-settings`, { method: 'PATCH', body })
      qc.invalidateQueries({ queryKey: ['eco-tofix', id] }); qc.invalidateQueries({ queryKey: ['eco-settings', f.org_id] }); onFixed()
    } catch (e: any) { setErr(e.message) }
  }
  const accounts = (st?.accounts ?? []) as any[]
  const acc = (k: string) => (
    <Select className="w-64" value={pick[k] ?? ''} onChange={(e) => setPick({ ...pick, [k]: e.target.value })} aria-label={k}>
      <option value="">Pick an account…</option>{accounts.map((a) => <option key={a.id} value={a.id}>{a.name} ({a.account_type})</option>)}
    </Select>)
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-4">
        {[['Payouts', f.payouts], ['To post', f.to_post], ['Set aside (no action needed)', f.set_aside], ['To fix', f.to_fix.length ? `${f.to_fix.length} thing${f.to_fix.length > 1 ? 's' : ''}` : 'nothing']].map(([k, v]) => (
          <div key={k} className="rounded-md border border-border px-3 py-2"><div className="text-xs text-muted-foreground">{k}</div><div className="font-medium">{v}</div></div>))}
      </div>
      <div className="rounded-md border border-border px-3 py-2 text-sm">
        <div className="flex items-center justify-between"><span className="font-medium">Left in the clearing account for you to book</span>
          <Button size="sm" variant="outline" onClick={() => download(`/api/eco-settlements/${id}/clearing.csv`, 'payouts.csv')}><Download className="h-4 w-4" />Per payout (CSV)</Button>
          <Button size="sm" variant="outline" title="Each invoice: order id, value, payout and receipt, amount matched, date, how; and what stayed as advance"
            onClick={() => download(`/api/eco-settlements/${id}/invoice-report.xlsx`, 'invoice-wise.xlsx').catch((e: any) => alert(e.message))}><Download className="h-4 w-4" />Invoice-wise report</Button></div>
        <table className="mt-1 text-sm"><tbody>
          {[['TCS (book from GSTR-2B)', f.left_for_you.tcs], ['TDS u/s 194-O (book from 26AS)', f.left_for_you.tds], ['Fees', f.left_for_you.fees]].map(([k, v]) => (
            <tr key={k}><td className="pr-6">{k}</td><td className="text-right tabular-nums">{money(v)}</td></tr>))}
          {f.left_for_you.fee_types.map((t: any) => <tr key={t.what} className="text-xs text-muted-foreground"><td className="pl-4 pr-6">{t.what}</td><td className="text-right tabular-nums">{money(t.amount)}</td></tr>)}
          <tr><td className="pr-6">Less: reimbursements and fee refunds</td><td className="text-right tabular-nums">−{money(f.left_for_you.reimbursements)}</td></tr>
          <tr className="font-medium"><td className="pr-6">Left in the clearing account</td><td className="text-right tabular-nums">{money(f.left_for_you.total)}</td></tr>
        </tbody></table>
        <p className="mt-1 text-xs text-muted-foreground">The app posts only the receipts (full invoice value) and credit notes. Everything above stays in the clearing account until you book it.</p>
      </div>
      {f.to_fix.length > 0 && <Card><CardHeader><CardTitle className="flex items-center gap-2 text-base"><AlertTriangle className="h-4 w-4 text-warning" />To fix (each fix applies to all payouts at once)</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          {f.to_fix.map((g: any) => (
            <div key={g.key} className="space-y-1 border-b border-border pb-3 last:border-0">
              <div className="text-sm font-medium">{g.text} <span className="text-muted-foreground">· {g.count} payout{g.count > 1 ? 's' : ''}</span></div>
              {canFix && g.kind === 'account' && g.key !== 'tcs_tds' && <div className="flex gap-2">{acc(g.key)}<Button size="sm" disabled={!pick[g.key]} onClick={() => save({ key: g.key, value: Number(pick[g.key]) })}>Save</Button></div>}
              {canFix && g.key === 'tcs_tds' && <div className="flex flex-wrap gap-2">TCS {acc('tcs_account_id')} TDS {acc('tds_account_id')}
                <Button size="sm" disabled={!pick.tcs_account_id || !pick.tds_account_id} onClick={async () => { await save({ key: 'tcs_account_id', value: Number(pick.tcs_account_id) }); await save({ key: 'tds_account_id', value: Number(pick.tds_account_id) }) }}>Save</Button></div>}
              {canFix && g.kind === 'vendor' && <div className="flex gap-2">
                <Select className="w-64" value={pick.vendor ?? ''} onChange={(e) => setPick({ ...pick, vendor: e.target.value })} aria-label="Vendor">
                  <option value="">Pick the vendor…</option>{(st?.vendors ?? []).map((v: any) => <option key={v.id} value={v.id}>{v.name}</option>)}
                </Select><Button size="sm" disabled={!pick.vendor} onClick={() => save({ key: 'vendor', value: Number(pick.vendor), marketplace: f.marketplace })}>Save</Button></div>}
              {canFix && g.kind === 'kind' && (g.whats ?? []).map((w: string) => (
                <div key={w} className="flex flex-wrap items-center gap-2 text-sm"><span>"{w}"</span>
                  <Button size="sm" variant="outline" onClick={() => save({ key: 'kind', match: w, to: 'account' })}>Back to an account</Button>
                  <Button size="sm" variant="outline" onClick={() => save({ key: 'kind', match: w, to: 'vendor credit' })}>Vendor credit (fees given back)</Button></div>))}
              {g.kind === 'none' && <ul className="list-disc pl-5 text-xs text-muted-foreground">{g.examples.map((e: string) => <li key={e}>{e}</li>)}</ul>}
            </div>))}
          {err && <p className="text-sm text-danger">{err}</p>}
        </CardContent></Card>}
      {f.no_action.length > 0 && <details className="rounded-md border border-border px-3 py-2 text-xs text-muted-foreground">
        <summary className="cursor-pointer">No action needed: {f.set_aside} payout{f.set_aside === 1 ? '' : 's'} set aside</summary>
        <ul className="mt-1 list-disc pl-5">{f.no_action.map((g: any) => <li key={g.text}>{g.count} × {g.text}</li>)}</ul>
        <p className="mt-1">These are outside the report's dates: their money is already in Zoho through your transfers. A report covering those dates brings them in.</p></details>}
    </div>)
}


function AdvanceFifo({ id, canPost }: { id: string | number; canPost: boolean }) {
  const [open, setOpen] = useState(false)
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  const { data, error, isFetching, refetch } = useQuery<any>({ queryKey: ['eco-fifo', id], enabled: open, retry: false,
    queryFn: () => api(`/api/eco-settlements/${id}/advance-fifo`) })
  const run = async (limit?: number) => {
    const n = data.items.filter((i: any) => !i.posted).length
    if (busy) return
    if (!confirm(`Apply ${limit ? 'the first ' + limit + ' of ' : ''}${n} amount(s) of the receipts' advance to open invoices in Zoho, oldest invoice first?`)) return
    setBusy(true)
    setMsg(`Applying in Zoho… about 2 seconds per invoice${limit ? '' : ` (${n} to do, so a few minutes)`}. Keep this page open and don't click again.`)
    try {
      const r = await api(`/api/eco-settlements/${id}/advance-fifo`, { body: limit ? { limit } : {} })
      setMsg(`Done: ${r.posted} applied in Zoho${r.failed ? `, ${r.failed} not applied (Zoho said: ` + [...new Set(r.results.filter((x: any) => x.result !== 'posted' && x.result !== 'skipped').map((x: any) => x.message))].slice(0, 2).join('; ') + '). Click Apply all again for those.' : '.'}`)
      refetch()
    } catch (e: any) { setMsg(e.message) } finally { setBusy(false) }
  }
  const sm = data?.summary
  return (
    <div className="rounded-md border border-border px-3 py-2 text-sm">
      <div className="flex items-center justify-between gap-2">
        <span className="font-medium">Receipts' advance: apply to open invoices, oldest first</span>
        <Button size="sm" variant="outline" onClick={() => { setOpen(true); if (open) refetch() }}>{isFetching ? 'Checking Zoho…' : 'Show what would be applied'}</Button>
      </div>
      {error && <p className="mt-1 text-xs text-destructive">{(error as any).message}</p>}
      {sm && <div className="mt-2 space-y-2">
        <p className="text-xs text-muted-foreground">{sm.receipts} receipt(s) with {money(sm.unused)} not applied. Would apply {money(sm.applied)} to {sm.invoices} invoice(s)
          {sm.oldest ? ` dated ${sm.oldest} to ${sm.newest}` : ''}; {money(sm.left)} stays as advance. An invoice dated after a receipt is never cleared by it.</p>
        {data.items.length > 0 && <div className="max-h-72 overflow-auto"><table className="w-full text-xs">
          <thead><tr className="text-left text-muted-foreground"><th>Receipt</th><th>Receipt date</th><th>Invoice</th><th>Invoice date</th><th className="text-right">Applied</th><th></th></tr></thead>
          <tbody>{data.items.map((i: any) => <tr key={i.action}><td>{i.payment}</td><td>{i.payment_date}</td><td>{i.invoice}</td><td>{i.invoice_date}</td>
            <td className="text-right tabular-nums">{money(i.amount)}</td><td>{i.posted ? "done" : ""}</td></tr>)}</tbody></table></div>}
        {canPost && data.items.some((i: any) => !i.posted) && <div className="flex gap-2">
          <Button size="sm" variant="outline" disabled={busy} onClick={() => run(1)}>Apply one first</Button>
          <Button size="sm" disabled={busy} onClick={() => run()}>{busy ? 'Applying…' : 'Apply all'}</Button></div>}
        {msg && <p className="text-xs">{msg}</p>}
      </div>}
    </div>)
}


function Unmatched({ id, canSet, onSet }: { id: string | number; canSet: boolean; onSet: () => void }) {
  const qc = useQueryClient()
  const { data: u, error } = useQuery<any>({ queryKey: ['eco-unmatched', id], retry: false, queryFn: () => api(`/api/eco-settlements/${id}/unmatched`) })
  const [pick, setPick] = useState<string>('')
  const [remember, setRemember] = useState(false)
  if (error) return <p className="text-xs text-destructive">{(error as any).message}</p>
  if (!u || Number(u.advance) <= 0) return null
  const choice = pick || u.choice || u.default || ''
  const save = async () => {
    await api(`/api/eco-settlements/${id}/unmatched`, { method: 'PUT', body: { to: choice, remember } })
    qc.invalidateQueries({ queryKey: ['eco-unmatched', id] }); onSet()
  }
  return (
    <div className="rounded-md border border-amber-400 px-3 py-2 text-sm">
      <div className="font-medium">{money(u.advance)} of the receipts to post isn't matched to an invoice. What should happen to it?</div>
      <div className="mt-1 flex flex-wrap gap-4 text-sm">
        <label className="flex items-center gap-1"><input type="radio" checked={choice === 'advance'} onChange={() => setPick('advance')} disabled={!canSet} /> Keep as advance</label>
        <label className="flex items-center gap-1"><input type="radio" checked={choice === 'fifo'} onChange={() => setPick('fifo')} disabled={!canSet} /> Clear open invoices, oldest first (FIFO)</label>
        <label className="flex items-center gap-1"><input type="radio" checked={choice === 'leave'} onChange={() => setPick('leave')} disabled={!canSet} /> Leave it in the settlement account (no advance)</label>
        <label className="flex items-center gap-1 text-xs text-muted-foreground"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Suggest this next time</label>
        {canSet && choice && choice !== u.choice && <Button size="sm" onClick={save}>Use this</Button>}
        {u.choice && <span className="text-xs text-muted-foreground">Chosen: {u.choice === 'fifo' ? 'oldest first' : u.choice === 'leave' ? 'left in the settlement account' : 'advance'}</span>}
      </div>
      {choice === 'fifo' && <div className="mt-2">
        <p className="text-xs text-muted-foreground">Oldest first would apply {money(u.fifo_applied)} to {u.fifo.length} invoice line(s); {money(u.fifo_left)} stays as advance. An invoice dated after a payout is never cleared by it.</p>
        {u.fifo.length > 0 && <div className="max-h-64 overflow-auto"><table className="w-full text-xs">
          <thead><tr className="text-left text-muted-foreground"><th>Payout</th><th>Payout date</th><th>Invoice</th><th>Invoice date</th><th className="text-right">Applied</th></tr></thead>
          <tbody>{u.fifo.map((x: any, k: number) => <tr key={k}><td>{x.payout}</td><td>{x.payout_date}</td><td>{x.invoice}</td><td>{x.date}</td><td className="text-right tabular-nums">{money(x.amount)}</td></tr>)}</tbody></table></div>}
      </div>}
      {!u.choice && <p className="mt-1 text-xs">Nothing is posted until you choose and then post from "Post to Zoho".</p>}
    </div>)
}
