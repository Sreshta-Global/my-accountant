import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Loader2, Store, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { cn, money } from '@/lib/utils'

type CheckT = {
  upload_id?: number; filename: string; fits: boolean; message?: string; layout?: string; layout_key?: string; eco?: string
  invoices?: number; credit_notes?: number; invoice_total?: string; credit_total?: string; from?: string | null; to?: string | null
  tabs?: { tab: string; rows: number; used: number; ignored: number }[]; unknown_events?: Record<string, number>; unread_sheets?: string[]
}
type SettingsT = { b2c: string; choices: Record<string, string>; fields: Record<string, string> }
const EV_LABEL: Record<string, string> = { sale: 'Sale (invoice)', return: 'Return (credit note)', ignore: 'Not booked' }
const OK = ['.csv', '.xlsx', '.xlsm', '.txt']

export function EcoUpload({ clientId, orgId, canPrepare }: { clientId: number; orgId: number; canPrepare: boolean }) {
  const nav = useNavigate()
  const { data: settings } = useQuery<SettingsT>({ queryKey: ['eco-settings', clientId], queryFn: () => api(`/api/clients/${clientId}/eco-settings`) })
  const [b2c, setB2c] = useState('')
  const [checks, setChecks] = useState<CheckT[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [name, setName] = useState('')
  const [mapping, setMapping] = useState<CheckT | null>(null)
  const choice = b2c || settings?.b2c || 'per_eco'

  async function add(files: File[]) {
    const good = files.filter((f) => OK.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.'))
    if (!good.length) { setErr('Upload the marketplace reports as CSV or Excel (.xlsx).'); return }
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      good.forEach((f) => form.append('files', f))
      const r = await api<CheckT[]>(`/api/clients/${clientId}/eco-files`, { form })
      setChecks((c) => [...c, ...r])
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  const dz = useDropzone({ multiple: true, onDrop: add })
  const recheck = async (id: number) => {
    const r = await api<CheckT>(`/api/clients/${clientId}/eco-files/${id}/check`, { body: {} })
    setChecks((cs) => cs.map((c) => (c.upload_id === id ? r : c)))
  }
  const ready = checks.filter((c) => c.fits && c.upload_id)

  async function read() {
    setBusy(true)
    setErr('')
    try {
      const b = await api<any>(`/api/clients/${clientId}/sales-batches/eco`, { body: { org_id: orgId, name, upload_ids: ready.map((c) => c.upload_id), b2c: choice } })
      nav(`/sales/${b.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardHeader><CardTitle>Marketplace sales reports</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <div {...dz.getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center',
          dz.isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
          <input {...dz.getInputProps()} aria-label="Marketplace reports" />
          {busy ? <Loader2 className="h-7 w-7 animate-spin text-muted-foreground" /> : <Store className="h-7 w-7 text-muted-foreground" />}
          <div className="text-sm font-medium">Drop the marketplaces' sales reports here, or click to pick them</div>
          <div className="text-xs text-muted-foreground">Amazon MTR (B2C / B2B), Flipkart sales report (all tabs), Myntra sales report, or any other marketplace once its columns are mapped. Several at once is fine.</div>
        </div>
        {checks.length > 0 && (
          <div className="divide-y divide-border rounded-md border border-border">
            {checks.map((c, i) => (
              <div key={`${c.upload_id ?? c.filename}-${i}`} className="space-y-1.5 px-3 py-2 text-sm">
                <div className="flex items-center gap-2">
                  {c.fits ? <CheckCircle2 className="h-4 w-4 shrink-0 text-success" /> : <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />}
                  <span className="min-w-0 flex-1 truncate font-medium">{c.filename}</span>
                  {c.fits && <span className="text-xs text-muted-foreground">{c.layout}</span>}
                  {c.upload_id && canPrepare && (
                    <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setMapping(c)}>{c.fits ? 'Change columns' : 'Map columns'}</button>
                  )}
                  <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Remove ${c.filename}`} onClick={() => setChecks(checks.filter((_, j) => j !== i))}><X className="h-3.5 w-3.5" /></button>
                </div>
                {c.fits ? (
                  <div className="pl-6 text-xs text-muted-foreground">
                    {c.invoices} invoice{c.invoices === 1 ? '' : 's'} ({money(c.invoice_total)}) · {c.credit_notes} credit note{c.credit_notes === 1 ? '' : 's'} ({money(c.credit_total)})
                    {c.from && ` · ${c.from} to ${c.to}`}
                    {c.tabs?.map((t) => <div key={t.tab}>{t.tab}: {t.used} rows booked{t.ignored ? `, ${t.ignored} not booked (cancelled, free replacement…)` : ''}</div>)}
                    {(c.unread_sheets?.length ?? 0) > 0 && <div>Sheets not read: {c.unread_sheets!.join(', ')}</div>}
                  </div>
                ) : <div className="pl-6 text-xs text-[oklch(0.45_0.1_70)]">{c.message}</div>}
                {c.fits && Object.keys(c.unknown_events ?? {}).length > 0 && c.layout_key && (
                  <UnknownEvents clientId={clientId} check={c} onSaved={() => recheck(c.upload_id!)} />
                )}
              </div>
            ))}
          </div>
        )}
        {settings && (
          <div>
            <Label hint="saved for this client; change it any time">Sales to consumers (no GSTIN) go to</Label>
            <div className="space-y-1">
              {Object.entries(settings.choices).map(([k, v]) => (
                <label key={k} className="flex cursor-pointer items-center gap-2 text-sm">
                  <input type="radio" name="b2c" checked={choice === k} onChange={() => setB2c(k)} /> {v}
                </label>
              ))}
            </div>
            <p className="mt-1 text-xs text-muted-foreground">Business buyers with a GSTIN always get their own customer. Missing customers are created in Zoho only when you confirm, on the next screen.</p>
          </div>
        )}
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
          <li>Each marketplace invoice becomes a Zoho invoice with its own number; returns and cash-back become credit notes applied to the original invoice.</li>
          <li>Cancelled orders and free replacements are not booked. A row type the app doesn't know is asked about, never guessed.</li>
          <li>Invoices and credit notes Zoho already has are set aside. TCS, TDS and the payout come from the settlement report (next step).</li>
        </ul>
        <div className="max-w-sm">
          <Label>Batch name</Label>
          <Input value={name} placeholder="e.g. Marketplace sales Apr 2026" onChange={(e) => setName(e.target.value)} />
        </div>
        {err && <p className="text-sm text-danger">{err}</p>}
        <div className="flex justify-end">
          <Button disabled={busy || !ready.length || !canPrepare || ready.length !== checks.filter((c) => c.upload_id).length} onClick={read}>
            {busy ? 'Working…' : ready.length && ready.length !== checks.filter((c) => c.upload_id).length ? 'Map or remove the files not read' : `Read ${ready.length || ''} report${ready.length === 1 ? '' : 's'}`}
          </Button>
        </div>
      </CardContent>
      {mapping && <EcoMapColumns clientId={clientId} check={mapping} fields={settings?.fields ?? {}} onClose={() => setMapping(null)}
        onSaved={() => { const id = mapping.upload_id!; setMapping(null); recheck(id) }} />}
    </Card>
  )
}

function UnknownEvents({ clientId, check, onSaved }: { clientId: number; check: CheckT; onSaved: () => void }) {
  const words = Object.keys(check.unknown_events ?? {})
  const [pick, setPick] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const all = words.every((w) => pick[w])
  return (
    <div className="ml-6 space-y-1.5 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs">
      <div>{check.eco}'s report has row types the app doesn't know yet. Say what each is; it is remembered for this client.</div>
      {words.map((w) => (
        <div key={w} className="flex items-center gap-2">
          <span className="w-48 truncate font-medium">{w} <span className="text-muted-foreground">({check.unknown_events![w]} rows)</span></span>
          <Select className="h-7 w-48 text-xs" value={pick[w] ?? ''} onChange={(e) => setPick({ ...pick, [w]: e.target.value })}>
            <option value="">Choose…</option>
            {Object.entries(EV_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </Select>
        </div>
      ))}
      {err && <div className="text-danger">{err}</div>}
      <Button size="sm" disabled={!all} onClick={async () => {
        try {
          await api(`/api/clients/${clientId}/eco-layouts/events`, { body: { layout_key: check.layout_key, words: pick } })
          onSaved()
        } catch (e: any) { setErr(e.message) }
      }}>Save and read again</Button>
    </div>
  )
}

type SheetT = { sheet: string | null; header_row: number; columns: string[]; sample: string[][]; rows: number; values: Record<string, string[]> }
const MAIN = ['doc_no', 'doc_date', 'taxable', 'total', 'event', 'state']
const MORE = ['rate', 'tax', 'igst', 'cess', 'cn_no', 'cn_date', 'order_id', 'item_id', 'hsn', 'tcs', 'tds', 'buyer_gstin', 'buyer_name']
const SUMMED = new Set(['tax', 'igst', 'cess', 'rate', 'tcs', 'tds'])
const GUESS: Record<string, RegExp> = {
  doc_no: /invoice\s*(no|num|id)|bill\s*no|inv\s*no/i, doc_date: /invoice\s*date|bill\s*date|order\s*date/i, event: /event|transaction\s*type|document\s*type|type/i,
  state: /state/i, taxable: /taxable|tax\s*exclusive|net\s*value/i, total: /invoice\s*(amount|value)|total|gross/i, rate: /gst\s*%|rate/i,
  tax: /(igst|cgst|sgst|gst)\s*(amount|amt|tax)$/i, igst: /igst\s*(amount|amt|tax)/i, cn_no: /credit\s*note\s*(no|num|id)/i, cn_date: /credit\s*note\s*date/i,
  order_id: /order\s*(id|no)/i, item_id: /item\s*id|sub\s*order/i, hsn: /hsn|sac/i, tcs: /tcs/i, tds: /tds/i, buyer_gstin: /buyer.*gst|customer.*gst/i,
}

function EcoMapColumns({ clientId, check, fields, onClose, onSaved }: { clientId: number; check: CheckT; fields: Record<string, string>; onClose: () => void; onSaved: () => void }) {
  const { data, error } = useQuery<{ sheets: SheetT[] }>({ queryKey: ['eco-cols', check.upload_id], queryFn: () => api(`/api/clients/${clientId}/eco-files/${check.upload_id}/columns`) })
  const [si, setSi] = useState(0)
  const [eco, setEco] = useState(check.eco ?? '')
  const [lname, setLname] = useState(check.fits && check.layout ? `${check.layout} (changed)` : '')
  const [map, setMap] = useState<Record<string, string[]>>({})
  const [events, setEvents] = useState<Record<string, string>>({})
  const [allAre, setAllAre] = useState('sale')
  const [pv, setPv] = useState<any>(null)
  const [err, setErr] = useState('')
  const sheet = data?.sheets[si]
  const cols = useMemo(() => (sheet?.columns ?? []).filter(Boolean), [sheet])
  useEffect(() => {
    if (!sheet) return
    const used = new Set<string>()
    const m: Record<string, string[]> = {}
    for (const f of [...MAIN, ...MORE]) {
      if (!GUESS[f]) continue
      const hits = cols.filter((c) => !used.has(c) && GUESS[f].test(c) && !/rate/i.test(c) === (f !== 'rate'))
      const take = SUMMED.has(f) ? hits : hits.slice(0, 1)
      if (f !== 'rate' && f !== 'tax') take.forEach((c) => used.add(c))
      if (take.length) m[f] = take
    }
    setMap(m)
    setEvents({})
    setPv(null)
  }, [sheet, cols])
  const eventValues = map.event?.[0] ? sheet?.values[map.event[0]] ?? [] : []
  const body = { name: lname, eco, upload_id: check.upload_id, tabs: [{ sheet: sheet?.sheet ?? null, name: sheet?.sheet ?? 'Report', columns: map, events, all_are: allAre }] }

  async function preview() {
    setErr('')
    try { setPv(await api(`/api/clients/${clientId}/eco-layouts/preview`, { body })) } catch (e: any) { setErr(e.message); setPv(null) }
  }
  async function save() {
    setErr('')
    try { await api(`/api/clients/${clientId}/eco-layouts`, { body: { ...body, base_key: check.layout_key ?? null } }); onSaved() } catch (e: any) { setErr(e.message) }
  }
  const sel = (f: string) => (
    <div key={f}>
      <Label>{fields[f] ?? f}{SUMMED.has(f) ? ' (add up)' : ''}</Label>
      {SUMMED.has(f) ? (
        <select multiple className="h-16 w-full rounded-md border border-border bg-card px-1 text-xs" value={map[f] ?? []} aria-label={fields[f]}
          onChange={(e) => setMap({ ...map, [f]: Array.from(e.target.selectedOptions).map((o) => o.value) })}>
          {cols.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      ) : (
        <Select className="h-8 text-xs" value={map[f]?.[0] ?? ''} onChange={(e) => setMap({ ...map, [f]: e.target.value ? [e.target.value] : [] })}>
          <option value="">—</option>
          {cols.map((c) => <option key={c} value={c}>{c}</option>)}
        </Select>
      )}
    </div>
  )

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Map marketplace columns">
      <div className="flex max-h-[90vh] w-full max-w-5xl flex-col rounded-lg border border-border bg-card shadow-xl">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-base font-semibold">Map columns</h2>
            <p className="text-xs text-muted-foreground">{check.filename}. Say once which column holds what; this marketplace's reports are then read on their own.</p>
          </div>
          <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3 text-sm">
          {error ? <p className="text-danger">{(error as Error).message}</p> : !sheet ? <Loader2 className="h-5 w-5 animate-spin" /> : (
            <>
              <div className="grid gap-3 sm:grid-cols-3">
                <div><Label>Marketplace</Label><Input value={eco} placeholder="e.g. Meesho" onChange={(e) => setEco(e.target.value)} /></div>
                <div><Label>Save the layout as</Label><Input value={lname} placeholder="e.g. Meesho tax invoice report" onChange={(e) => setLname(e.target.value)} /></div>
                {(data?.sheets.length ?? 0) > 1 && (
                  <div><Label>Sheet</Label>
                    <Select value={si} onChange={(e) => setSi(Number(e.target.value))}>{data!.sheets.map((s, i) => <option key={i} value={i}>{s.sheet} ({s.rows} rows)</option>)}</Select>
                  </div>
                )}
              </div>
              <div className="overflow-x-auto rounded-md border border-border">
                <table className="text-xs">
                  <thead><tr>{sheet.columns.map((c, i) => <th key={i} className="whitespace-nowrap border-b border-border bg-muted/50 px-2 py-1 text-left font-medium">{c}</th>)}</tr></thead>
                  <tbody>{sheet.sample.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className="whitespace-nowrap px-2 py-0.5">{v}</td>)}</tr>)}</tbody>
                </table>
              </div>
              <div className="grid gap-3 sm:grid-cols-3">{MAIN.map(sel)}</div>
              {map.event?.[0] ? (
                <div className="space-y-1 rounded-md border border-border p-2 text-xs">
                  <div className="font-medium">What each value of {map.event[0]} means</div>
                  {eventValues.length === 0 && <div className="text-muted-foreground">This column has too many different values to list; pick another column or none.</div>}
                  {eventValues.map((w) => (
                    <div key={w} className="flex items-center gap-2">
                      <span className="w-48 truncate">{w}</span>
                      <Select className="h-7 w-48 text-xs" value={events[w] ?? ''} onChange={(e) => setEvents({ ...events, [w]: e.target.value })}>
                        <option value="">Choose…</option>
                        {Object.entries(EV_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                      </Select>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="flex items-center gap-2 text-xs">Every row of this sheet is a
                  <Select className="h-7 w-48 text-xs" value={allAre} onChange={(e) => setAllAre(e.target.value)}>
                    <option value="sale">Sale (invoice)</option><option value="return">Return (credit note)</option>
                  </Select>
                </div>
              )}
              <details>
                <summary className="cursor-pointer text-xs text-muted-foreground">More columns (rate, tax, credit note number, order IDs, TCS, TDS, buyer GSTIN)</summary>
                <div className="mt-2 grid gap-3 sm:grid-cols-3">{MORE.map(sel)}</div>
              </details>
              {pv && (
                <div className="rounded-lg border border-border bg-muted/30 p-3 text-xs">
                  <div className="font-medium">{pv.invoices} invoices · {pv.credit_notes} credit notes{Object.keys(pv.unknown_events ?? {}).length ? ` · left out: ${Object.keys(pv.unknown_events).join(', ')}` : ''}</div>
                  <table className="mt-1"><tbody>{pv.sample.map((d: any, i: number) => (
                    <tr key={i}><td className="pr-3">{d.type === 'credit_note' ? 'Credit note' : 'Invoice'}</td><td className="pr-3 font-mono">{d.number}</td><td className="pr-3">{d.date}</td>
                      <td className="pr-3">state {d.state ?? '?'}</td><td className="pr-3">taxable {money(d.taxable)}</td><td className="pr-3">GST {money(d.tax)} @ {d.rates.join(', ')}%</td><td>total {money(d.total)}</td></tr>
                  ))}</tbody></table>
                </div>
              )}
              {err && <p className="text-sm text-danger">{err}</p>}
            </>
          )}
        </div>
        <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button variant="outline" disabled={!sheet} onClick={preview}>Try it</Button>
          <Button disabled={!pv || !eco || !lname} onClick={save}>Save layout</Button>
        </div>
      </div>
    </div>
  )
}
