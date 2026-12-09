import { useQuery } from '@tanstack/react-query'
import { Loader2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { ProfileT } from '@/lib/types'
import { cn } from '@/lib/utils'

export type LayoutKind = 'billing' | 'statement'
type FieldsT = { modes: string[]; kinds: Record<LayoutKind, { field: string; label: string; required: boolean }[]> }
type ColumnsT = { header_row: number; columns: string[]; preview: any[][] }
type PreviewT = { count: number; invoices: number | null; total: string; by_mode: Record<string, string>; sample: any[] }

const KIND_TEXT: Record<LayoutKind, string> = {
  billing: 'Billing sheet: one row per invoice, with the amount received in each payment mode',
  statement: 'Payment statement: one row per payment (UPI, card, gateway or bank)',
}

// First guesses from the column names; the user checks every one.
const GUESS: Record<string, RegExp> = {
  date: /date|\bdt\b|\bdt\.?$/i,
  reference: /inv(oice)?\s*(no|num|#)|bill\s*(no|num|#)|voucher\s*no/i,
  invoice_total: /total|invoice\s*(amt|amount|value)|bill\s*(amt|amount|value)|net\s*amt/i,
  counterparty: /customer|party|payer|name/i,
  payment_ref: /payment\s*ref|txn\s*id|transaction\s*id|card\s*(no|last)/i,
  description: /remark|narration|description|comment/i,
}
const GUESS_STMT: Record<string, RegExp> = {
  date: /date|\bdt\b/i,
  amount: /amount|amt|credit|deposit/i,
  reference: /utr|rrn|txn\s*id|transaction\s*id|reference|ref\s*no|order\s*id|payment\s*id/i,
  counterparty: /payer|customer|name|card|vpa|from/i,
  description: /narration|remark|description|particular/i,
}
const MODE_GUESS: [RegExp, string][] = [
  [/upi|gpay|google\s*pay|phone\s*pe|paytm|bhim|qr/i, 'UPI'],
  [/card|swipe|pos|edc/i, 'Card'],
  [/cash/i, 'Cash'],
  [/neft|rtgs|imps|bank|transfer/i, 'Bank Transfer'],
  [/cheque|chq/i, 'Cheque'],
  [/razorpay|payu|cashfree|gateway/i, 'Payment Gateway'],
  [/emi|bajaj|finance/i, 'EMI'],
]

function guess(kind: LayoutKind, cols: string[], fields: FieldsT) {
  const used = new Set<string>()
  const pick = (rx: RegExp) => {
    const c = cols.find((x) => x && !used.has(x) && rx.test(x))
    if (c) used.add(c)
    return c ?? ''
  }
  const map: Record<string, string> = {}
  const rx = kind === 'billing' ? GUESS : GUESS_STMT
  // the reference and amount first, so "Invoice No" isn't taken as a date or name
  for (const f of ['reference', 'invoice_total', 'amount', 'date', 'counterparty', 'payment_ref', 'description']) {
    if (fields.kinds[kind].some((x) => x.field === f) && rx[f]) map[f] = pick(rx[f])
  }
  const modes: Record<string, string> = {}
  if (kind === 'billing') {
    for (const c of cols) {
      if (!c || used.has(c)) continue
      const m = MODE_GUESS.find(([r]) => r.test(c))
      if (m) modes[c] = m[1]
    }
  }
  return { map, modes }
}

export function MapColumns({ clientId, uploadId, filename, kinds, initialKind, editing, onClose, onSaved }: {
  clientId: number
  uploadId: number
  filename: string
  kinds: LayoutKind[]
  initialKind: LayoutKind
  editing?: ProfileT | null
  onClose: () => void
  onSaved: (profileId: number, kind: LayoutKind) => void
}) {
  const { data: fields } = useQuery<FieldsT>({ queryKey: ['layout-fields'], queryFn: () => api('/api/layout-fields') })
  const { data: file, error: fileErr } = useQuery<ColumnsT>({ queryKey: ['upload-columns', uploadId], queryFn: () => api(`/api/uploads/${uploadId}/columns`) })
  const saved = editing?.config?.mapping as { kind: LayoutKind; columns: Record<string, string>; mode_columns: Record<string, string>; skip: { column: string; contains: string } | null } | undefined
  const [kind, setKind] = useState<LayoutKind>(saved?.kind ?? initialKind)
  const [map, setMap] = useState<Record<string, string>>({})
  const [modes, setModes] = useState<Record<string, string>>({})
  const [skip, setSkip] = useState({ column: '', contains: '' })
  const [name, setName] = useState(editing?.name ?? '')
  const [ready, setReady] = useState(false)
  const [preview, setPreview] = useState<PreviewT | null>(null)
  const [perr, setPerr] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const cols = useMemo(() => (file?.columns ?? []).filter((c) => c), [file])

  // Fill in the editing layout's choices (where the file has those columns), else first guesses.
  const fill = (k: LayoutKind) => {
    if (!file || !fields) return
    if (saved && saved.kind === k) {
      const has = (c: string) => cols.includes(c)
      setMap(Object.fromEntries(Object.entries(saved.columns).filter(([, c]) => has(c))))
      setModes(Object.fromEntries(Object.entries(saved.mode_columns ?? {}).filter(([c]) => has(c))))
      setSkip(saved.skip && has(saved.skip.column) ? saved.skip : { column: '', contains: '' })
    } else {
      const g = guess(k, cols, fields)
      setMap(g.map)
      setModes(g.modes)
      setSkip({ column: '', contains: '' })
    }
    setReady(true)
  }
  useEffect(() => { if (!ready) fill(kind) }, [file, fields]) // eslint-disable-line react-hooks/exhaustive-deps

  const body = { upload_id: uploadId, kind, columns: map, mode_columns: kind === 'billing' ? modes : {}, skip: skip.column && skip.contains ? skip : null }
  const bodyKey = JSON.stringify(body)
  useEffect(() => {
    if (!ready) return
    const t = setTimeout(async () => {
      try {
        setPreview(await api<PreviewT>(`/api/clients/${clientId}/layouts/preview`, { body }))
        setPerr('')
      } catch (e: any) {
        setPreview(null)
        setPerr(e.message)
      }
    }, 350)
    return () => clearTimeout(t)
  }, [bodyKey, ready]) // eslint-disable-line react-hooks/exhaustive-deps

  const usedByField = new Set(Object.values(map).filter(Boolean))
  const modeCandidates = cols.filter((c) => !usedByField.has(c))

  async function save() {
    setErr('')
    setBusy(true)
    try {
      const r = await api<{ id: number }>(`/api/clients/${clientId}/layouts`, { body: { ...body, name, profile_id: editing?.id ?? null } })
      onSaved(r.id, kind)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Map columns">
      <div className="flex max-h-[90vh] w-full max-w-5xl flex-col rounded-lg border border-border bg-card shadow-xl">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <div>
            <h2 className="text-base font-semibold">{editing ? `Change layout: ${editing.name}` : 'Map columns'}</h2>
            <p className="text-xs text-muted-foreground">{filename}. Say once which column holds what; files of this layout are then read on their own.</p>
          </div>
          <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3 text-sm">
          {fileErr ? <p className="text-danger">{(fileErr as Error).message}</p> : !file || !fields ? (
            <div className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Reading the file…</div>
          ) : (
            <>
              {kinds.length > 1 && (
                <div className="grid gap-2 md:grid-cols-2">
                  {kinds.map((k) => (
                    <button key={k} onClick={() => { setKind(k); fill(k) }}
                      className={cn('rounded-lg border p-2.5 text-left text-xs transition-colors cursor-pointer', kind === k ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-border hover:bg-muted')}>
                      {KIND_TEXT[k]}
                    </button>
                  ))}
                </div>
              )}

              <div>
                <div className="mb-1 text-xs text-muted-foreground">The file, from its heading row (row {file.header_row})</div>
                <div className="overflow-x-auto rounded border border-border">
                  <table className="text-xs">
                    <thead className="bg-muted/60"><tr>{file.columns.map((c, j) => <th key={j} className="whitespace-nowrap px-2 py-1 text-left font-medium">{c || <span className="text-muted-foreground">(blank)</span>}</th>)}</tr></thead>
                    <tbody>
                      {file.preview.slice(0, 5).map((r, i) => (
                        <tr key={i} className="border-t border-border">{file.columns.map((_, j) => <td key={j} className="whitespace-nowrap px-2 py-1">{fmt(r[j])}</td>)}</tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="grid gap-3 md:grid-cols-3">
                {fields.kinds[kind].map((f) => (
                  <div key={f.field}>
                    <Label hint={f.required ? 'required' : 'optional'}>{f.label}</Label>
                    <Select className={cn('h-8 text-xs', f.required && !map[f.field] && 'border-danger')} value={map[f.field] ?? ''}
                      onChange={(e) => { const v = e.target.value; setMap({ ...map, [f.field]: v }); if (v) { const m = { ...modes }; delete m[v]; setModes(m) } }}>
                      <option value="">{f.required ? 'Choose the column…' : '(not in this file)'}</option>
                      {cols.map((c) => <option key={c} value={c} disabled={usedByField.has(c) && map[f.field] !== c}>{c}</option>)}
                    </Select>
                  </div>
                ))}
              </div>

              {kind === 'billing' && (
                <div>
                  <Label>Payment columns: which columns hold an amount received, and by what mode</Label>
                  <div className="grid gap-2 md:grid-cols-3">
                    {modeCandidates.map((c) => (
                      <div key={c} className={cn('flex items-center gap-2 rounded border px-2 py-1', modes[c] ? 'border-primary bg-primary/5' : 'border-border')}>
                        <span className="min-w-0 flex-1 truncate text-xs" title={c}>{c}</span>
                        <Select className="h-7 w-36 text-xs" value={modes[c] ?? ''} onChange={(e) => {
                          const m = { ...modes }
                          if (e.target.value) m[c] = e.target.value
                          else delete m[c]
                          setModes(m)
                        }}>
                          <option value="">not a payment</option>
                          {fields.modes.map((m) => <option key={m} value={m}>{m}</option>)}
                        </Select>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              <div className="grid gap-3 md:grid-cols-3">
                <div>
                  <Label hint="optional">Leave out rows where column</Label>
                  <Select className="h-8 text-xs" value={skip.column} onChange={(e) => setSkip({ ...skip, column: e.target.value })}>
                    <option value="">(none)</option>
                    {cols.map((c) => <option key={c} value={c}>{c}</option>)}
                  </Select>
                </div>
                <div>
                  <Label>contains</Label>
                  <Input className="h-8 text-xs" placeholder="e.g. cancelled, refund, failed" value={skip.contains} onChange={(e) => setSkip({ ...skip, contains: e.target.value })} />
                </div>
              </div>

              <div className="rounded-lg border border-border bg-muted/30 p-3">
                {perr ? <p className="text-xs text-danger">{perr}</p> : !preview ? <p className="text-xs text-muted-foreground">Checking…</p> : (
                  <>
                    <p className="text-xs">
                      Reads <b>{preview.count}</b> {kind === 'billing' ? `amounts from ${preview.invoices} invoices` : 'payments'}, total <b>₹{inr(preview.total)}</b>
                      {kind === 'billing' && Object.keys(preview.by_mode).length > 0 && ` (${Object.entries(preview.by_mode).map(([m, v]) => `${m} ₹${inr(v)}`).join(', ')})`}.
                      {' '}Check this against the file before saving.
                    </p>
                    <table className="mt-2 text-xs">
                      <thead className="text-muted-foreground"><tr>
                        <th className="pr-3 text-left font-medium">Row</th><th className="pr-3 text-left font-medium">Date</th>
                        <th className="pr-3 text-left font-medium">{kind === 'billing' ? 'Invoice' : 'Reference'}</th>
                        {kind === 'billing' && <th className="pr-3 text-left font-medium">Mode</th>}
                        <th className="pr-3 text-right font-medium">Amount</th>
                        {kind === 'billing' && <th className="pr-3 text-right font-medium">Invoice total</th>}
                        <th className="text-left font-medium">{kind === 'billing' ? 'Customer' : 'Payer'}</th>
                      </tr></thead>
                      <tbody>
                        {preview.sample.slice(0, 8).map((r, i) => (
                          <tr key={i}>
                            <td className="pr-3">{r.row}</td><td className="pr-3">{r.date ?? '—'}</td><td className="pr-3">{r.reference ?? '—'}</td>
                            {kind === 'billing' && <td className="pr-3">{r.mode}</td>}
                            <td className="pr-3 text-right tabular-nums">{inr(r.amount)}</td>
                            {kind === 'billing' && <td className="pr-3 text-right tabular-nums">{r.invoice_total ? inr(r.invoice_total) : '—'}</td>}
                            <td>{r.counterparty ?? ''}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </>
                )}
              </div>
            </>
          )}
        </div>
        <div className="flex items-end justify-end gap-2 border-t border-border px-4 py-3">
          {err && <p className="mr-auto self-center text-xs text-danger">{err}</p>}
          <div className="w-72">
            <Label>Save this layout for the client as</Label>
            <Input className="h-9 text-sm" placeholder={kind === 'billing' ? 'e.g. Daily sales register' : 'e.g. HDFC UPI settlement'} value={name} onChange={(e) => setName(e.target.value)} />
          </div>
          <Button variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={busy || !preview || !preview.count || !name.trim()} onClick={save}>{busy ? 'Saving…' : editing ? 'Save changes' : 'Save layout'}</Button>
        </div>
      </div>
    </div>
  )
}

function fmt(v: any) {
  if (v === null || v === undefined) return ''
  if (typeof v === 'string' && /^\d{4}-\d{2}-\d{2}T00:00:00$/.test(v)) return v.slice(0, 10)
  return String(v)
}

function inr(v: string | number) {
  return Number(v).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
}
