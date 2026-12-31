import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ChevronDown, ChevronRight, UploadCloud, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime } from '@/lib/utils'

type BooksFileT = { id: number; kind: string; label: string; filename: string; date_from: string | null; date_to: string | null; count: number
  lines: boolean; gaps: string[]; skipped: Record<string, number>; warnings: string[]; created_at: string }
type BooksListT = { files: BooksFileT[]; covered: Record<string, { from: string; to: string }[]>; zoho_linked: boolean; tally?: boolean }
type IssueT = { level: 'warn' | 'info'; text: string }
type CheckItemT = { upload_id: number; filename: string; kind: string; label: string; count: number; lines: boolean; date_from: string | null
  date_to: string | null; issues: IssueT[]; take: boolean }
type CheckResT = { items: CheckItemT[]; skipped: { filename: string; reason: string }[] }

// The Zoho Books exports, in the order the upload screen explains them (how: when it isn't a module list's ⋯ › Export).
const STEPS: { kind: string; label: string; where: string; range: string; why: string; how?: string }[] = [
  { kind: 'invoice', label: 'Invoices', where: 'Sales › Invoices', range: 'the financial year (for Rule 96A on exports, the year before too)',
    why: 'Outward supplies, nil-rated and exempt sales, LUT, exports' },
  { kind: 'creditnote', label: 'Credit notes', where: 'Sales › Credit Notes', range: 'the financial year', why: 'Returns vs books (GSTR-1 notes)' },
  { kind: 'customerpayment', label: 'Payments received', where: 'Sales › Payments Received', range: 'the same range as invoices',
    why: 'Receipt dates for Rule 96A' },
  { kind: 'bill', label: 'Bills', where: 'Purchases › Bills', range: 'from 18 months before the year starts to the year end',
    why: 'ITC, Rule 37, blocked credit, import of services' },
  { kind: 'expense', label: 'Expenses', where: 'Purchases › Expenses', range: 'the financial year', why: 'ITC and blocked credit on expenses' },
  { kind: 'vendorcredit', label: 'Vendor credits', where: 'Purchases › Vendor Credits', range: 'the financial year', why: 'ITC reduced by debit notes' },
  { kind: 'vendorpayment', label: 'Payments made', where: 'Purchases › Payments Made', range: 'the same range as bills',
    why: 'Payment dates for Rule 37' },
  { kind: 'itcledger', label: 'ITC ledgers', where: '', range: 'the financial year',
    how: 'Reports › Account Transactions: pick the Input CGST, SGST, IGST and Cess accounts, then Export › XLSX (from Tally: Ledger Vouchers of each input tax ledger)',
    why: "GSTR-3B vs Books: the books' net ITC as the ledgers show it, reversals booked by journal included" },
]
const EXT = ['.xlsx', '.xlsm', '.csv']

function Issue({ i }: { i: IssueT }) {
  return <div className={cn('flex items-start gap-1 text-xs', i.level === 'warn' ? 'text-[oklch(0.45_0.12_60)]' : 'text-muted-foreground')}>
    {i.level === 'warn' && <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />}<span>{i.text}</span></div>
}

const span = (a: string | null, b: string | null) => (a && b ? `${fmtDate(a)} to ${fmtDate(b)}` : 'dates not known')

export function useBooksFiles() {
  const { org } = useAuth()
  return useQuery<BooksListT>({ queryKey: ['books-files', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/books-files`), enabled: !!org })
}

/** Where a run reads the books: Zoho through the API, or the uploaded books files. Defaults to Zoho when the org is linked to it. */
export function BooksSource({ value, onChange }: { value: string; onChange: (v: string) => void }) {
  const q = useBooksFiles()
  const linked = q.data?.zoho_linked
  const files = q.data?.files.length ?? 0
  const v = sourceOf(value, q.data)
  return (
    <div>
      <Label>Books from</Label>
      <Select value={v} onChange={(e) => onChange(e.target.value)} aria-label="Books from">
        {linked && <option value="zoho">Zoho (read through the API)</option>}
        <option value="upload" disabled={!files}>Uploaded books files{files ? ` (${files})` : ': none yet'}</option>
      </Select>
    </div>
  )
}
// uploaded books files, once there are any, else Zoho when linked (a company with uploads chose them on purpose)
export const sourceOf = (value: string, list?: BooksListT) => value || (list?.files.length || !list?.zoho_linked ? 'upload' : 'zoho')

export function BooksFilesHome({ onNext }: { onNext?: (v: 'checks' | 'returns') => void } = {}) {
  const { client, org, can } = useAuth()
  const qc = useQueryClient()
  const list = useBooksFiles()
  const [review, setReview] = useState<CheckResT | null>(null)
  const [ticks, setTicks] = useState<Set<number>>(new Set())
  const [msg, setMsg] = useState<{ added: BooksFileT[]; skipped: { filename: string; reason: string }[] } | null>(null)
  const [err, setErr] = useState('')
  const [help, setHelp] = useState(true)
  const edit = can('compliance:prepare')
  const check = useMutation({
    mutationFn: (fs: File[]) => {
      const form = new FormData()
      form.append('org_id', String(org!.id))
      fs.forEach((f) => form.append('files', f))
      return api<CheckResT>(`/api/clients/${client!.id}/books-files/check`, { form })
    },
    onSuccess: (r) => {
      if (!r.items.length) { setMsg({ added: [], skipped: r.skipped }); return }
      setReview(r); setTicks(new Set(r.items.filter((x) => x.take).map((x) => x.upload_id)))
    },
    onError: (e: Error) => setErr(e.message),
  })
  const confirm = useMutation({
    mutationFn: () => api<{ added: BooksFileT[]; skipped: { filename: string; reason: string }[] }>(`/api/clients/${client!.id}/books-files/confirm`,
      { body: { org_id: org!.id, upload_ids: review!.items.filter((x) => ticks.has(x.upload_id)).map((x) => x.upload_id) } }),
    onSuccess: (r) => { setMsg({ added: r.added, skipped: [...(review?.skipped ?? []), ...r.skipped] }); setReview(null); qc.invalidateQueries({ queryKey: ['books-files', org?.id] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const remove = useMutation({
    mutationFn: (id: number) => api(`/api/books-files/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['books-files', org?.id] }),
  })
  const [again, setAgain] = useState<{ read: number; failed: { filename: string; reason: string }[] } | null>(null)
  const readAgain = useMutation({
    mutationFn: () => api<{ read: number; failed: { filename: string; reason: string }[] }>(`/api/orgs/${org!.id}/books-files/read-again`, { method: 'POST' }),
    onSuccess: (r) => { setAgain(r); qc.invalidateQueries({ queryKey: ['books-files', org?.id] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const send = (fs: File[]) => {
    const ok = fs.filter((f) => EXT.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.'))
    if (!ok.length) { setErr('No Excel (.xlsx) or CSV files in that selection. Export the lists as XLSX or CSV.'); return }
    setErr(''); setMsg(null); check.mutate(ok)
  }
  const dz = useDropzone({ multiple: true, onDrop: send, disabled: !edit })
  const files = list.data?.files ?? []

  return (
    <div className="space-y-4">
      {list.data?.tally && <TallyRead edit={edit} />}
      <Card>
        <CardHeader>
          <CardTitle>Books files</CardTitle>
          <span className="text-xs text-muted-foreground">{org?.name}{list.data?.zoho_linked ? ': for audits without reading Zoho through the API' : ': sales, purchases and payments from any software, in Excel'}</span>
        </CardHeader>
        <CardContent className="space-y-3">
          <button className="flex cursor-pointer items-center gap-1 text-sm font-medium" onClick={() => setHelp(!help)} aria-expanded={help}>
            {help ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />} How to export these from Zoho Books
          </button>
          {help && (
            <div className="space-y-2 rounded-md border border-border bg-muted/30 p-3 text-xs">
              <p>In each module below, open its list, click the <b>⋯</b> (More) icon at the top right and choose <b>Export</b>. In the window that opens pick
                <b> Status: All</b>, the <b>date range</b> shown, <b>no export template</b> (so every field comes out) and <b>XLSX</b>, then Export.
                Zoho exports at most 10,000 rows at a time: for a busy year, export quarter by quarter and upload all the files.</p>
              <table className="w-full">
                <thead className="text-left text-muted-foreground"><tr><th className="py-1 pr-2 font-medium">File</th><th className="py-1 pr-2 font-medium">In Zoho</th>
                  <th className="py-1 pr-2 font-medium">Date range</th><th className="py-1 font-medium">Used for</th></tr></thead>
                <tbody>
                  {STEPS.map((s) => {
                    const cov = list.data?.covered[s.kind] ?? []
                    return (
                      <tr key={s.kind} className="border-t border-border align-top">
                        <td className="py-1 pr-2 font-medium">{s.label}
                          <div className={cn('font-normal', cov.length ? 'text-[oklch(0.42_0.12_150)]' : 'text-muted-foreground')}>
                            {cov.length ? cov.map((c) => span(c.from, c.to)).join('; ') : 'not uploaded'}</div></td>
                        <td className="py-1 pr-2">{s.how ?? `${s.where} › ⋯ › Export`}</td>
                        <td className="py-1 pr-2">{s.range}</td>
                        <td className="py-1 text-muted-foreground">{s.why}</td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
              <p className="text-muted-foreground">Upload the files as they come from Zoho: what each holds is read from its columns, so the file names don't matter.
                A later file replaces what earlier files had for the months it covers, so after corrections in Zoho, export those months again and upload them.
                Zoho's Invoice Details and Bill Details reports are taken too, but they have no items or payment dates, so fewer checks can be made.</p>
            </div>
          )}
          <div {...dz.getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center',
            dz.isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
            <input {...dz.getInputProps()} aria-label="Books files" />
            <UploadCloud className="h-7 w-7 text-muted-foreground" />
            <div className="text-sm font-medium">{check.isPending ? 'Reading the files…' : 'Drop the Zoho exports here, or click to choose them'}</div>
            <div className="text-xs text-muted-foreground">Excel (.xlsx) or CSV. Any of the files above, any months, several at once.</div>
          </div>
          {err && <p className="text-sm text-danger">{err}</p>}
          {msg && (
            <div className="space-y-1 text-xs">
              <div>Kept {msg.added.length} file{msg.added.length === 1 ? '' : 's'}{msg.added.length ? ': ' + msg.added.map((f) => `${f.label} ${span(f.date_from, f.date_to)} (${f.count})`).join(', ') : ''}.</div>
              {msg.skipped.map((s) => <div key={s.filename} className="text-danger">{s.filename}: {s.reason}</div>)}
            </div>
          )}
          {edit && files.length > 0 && (
            <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
              <Button size="sm" variant="outline" disabled={readAgain.isPending} onClick={() => { setAgain(null); readAgain.mutate() }}>
                {readAgain.isPending ? 'Reading again…' : 'Read Zoho files again'}</Button>
              <span>Reads the kept Zoho files again with the app's latest reading, without uploading them. Runs also do this by themselves after an update.</span>
              {again && <span className="text-foreground">Read {again.read} file{again.read === 1 ? '' : 's'} again.</span>}
              {again?.failed.map((f) => <span key={f.filename} className="text-danger">{f.filename}: {f.reason}</span>)}
            </div>
          )}
          {onNext && (list.data?.files.length ?? 0) > 0 && (
            <div className="flex flex-wrap items-center gap-2 rounded-md border border-primary/30 bg-primary/5 px-3 py-2 text-sm">
              <span>Next: run the audit on these files (Books from: Uploaded books files).</span>
              <Button size="sm" onClick={() => onNext('checks')}>Run GST checks</Button>
              <Button size="sm" variant="outline" onClick={() => onNext('returns')}>Returns vs books</Button>
            </div>
          )}
        </CardContent>
      </Card>

      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr><th className="px-4 py-2 font-medium">File</th><th className="px-4 py-2 font-medium">Holds</th><th className="px-4 py-2 font-medium">Period</th>
              <th className="px-4 py-2 text-right font-medium">Count</th><th className="px-4 py-2 font-medium">Uploaded</th><th /></tr>
          </thead>
          <tbody>
            {files.length === 0 && <tr><td colSpan={6} className="px-4 py-6 text-muted-foreground">No books files uploaded for {org?.name} yet.</td></tr>}
            {files.map((f) => (
              <tr key={f.id} className="border-t border-border align-top">
                <td className="px-4 py-2">{f.filename}
                  {[...f.warnings, ...f.gaps].map((g) => <div key={g} className="text-xs text-muted-foreground">{g}</div>)}</td>
                <td className="px-4 py-2">{f.label}<div className="text-xs text-muted-foreground">{f.lines ? 'item by item' : 'one row per document'}</div></td>
                <td className="whitespace-nowrap px-4 py-2 text-xs">{span(f.date_from, f.date_to)}</td>
                <td className="px-4 py-2 text-right tabular-nums">{f.count}</td>
                <td className="whitespace-nowrap px-4 py-2 text-xs text-muted-foreground">{fmtDateTime(f.created_at)}</td>
                <td className="px-2 py-2">{edit && <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Remove ${f.filename}`}
                  onClick={() => { if (confirm_(`Remove ${f.filename}? The next run won't use it.`)) remove.mutate(f.id) }}><X className="h-4 w-4" /></button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {review && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label="Files read">
          <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-lg border border-border bg-card shadow-xl">
            <div className="flex items-center justify-between border-b border-border px-4 py-3">
              <h2 className="text-base font-semibold">What the files hold</h2>
              <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Close" onClick={() => setReview(null)}><X className="h-4 w-4" /></button>
            </div>
            <div className="flex-1 space-y-2 overflow-y-auto px-4 py-3 text-sm">
              {review.items.map((x) => (
                <label key={x.upload_id} className="flex items-start gap-2 rounded border border-border p-2">
                  <input type="checkbox" className="mt-1" checked={ticks.has(x.upload_id)}
                    onChange={(e) => { const t = new Set(ticks); e.target.checked ? t.add(x.upload_id) : t.delete(x.upload_id); setTicks(t) }} />
                  <div className="space-y-0.5">
                    <div><b>{x.label}</b>, {span(x.date_from, x.date_to)}: {x.count} {x.kind.endsWith('payment') ? 'payments' : 'documents'}
                      {x.kind.endsWith('payment') ? '' : x.lines ? ', item by item' : ', one row per document'}</div>
                    <div className="text-xs text-muted-foreground">{x.filename}</div>
                    {x.issues.map((i) => <Issue key={i.text} i={i} />)}
                  </div>
                </label>
              ))}
              {review.skipped.map((s) => <div key={s.filename} className="text-xs text-danger">{s.filename}: {s.reason}</div>)}
            </div>
            <div className="flex justify-end gap-2 border-t border-border px-4 py-3">
              <Button variant="outline" onClick={() => setReview(null)}>Cancel</Button>
              <Button disabled={!ticks.size || confirm.isPending} onClick={() => confirm.mutate()}>{confirm.isPending ? 'Keeping…' : `Keep ${ticks.size} file${ticks.size === 1 ? '' : 's'}`}</Button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

function confirm_(text: string) { return window.confirm(text) }

type TallyMonthT = { id: number; from: string; to: string; status: string; error: string | null; vouchers: number | null
  kept: Record<string, number> | null; unclassified: number | null; by_type: Record<string, number> | null
  not_taken: { type: string; number: string; date: string; party: string; entries: { ledger: string; group: string; amount: number }[] }[] | null }
type TallyStT = { connector: string | null; connector_online: boolean; tally_ok: boolean; company_open: boolean; tally_company: string | null
  pending: boolean; vouchers: TallyMonthT[] }

const KEPT_LABEL: Record<string, string> = { bill: 'bills', invoice: 'invoices', creditnote: 'credit notes', vendorcredit: 'debit notes', voucher: 'entries for the TDS check',
  expense: 'expenses', vendorpayment: 'payments made', customerpayment: 'receipts', itcledger: 'ITC ledger entries' }

function fyDefault(): [string, string] {
  const t = new Date(); const y = t.getMonth() >= 3 ? t.getFullYear() - 1 : t.getFullYear() - 2
  return [`${y}-04-01`, `${y + 1}-03-31`]
}

/** For a company whose books are in Tally: read its vouchers through the Tally connector into books files, a month at a time. */
function TallyRead({ edit }: { edit: boolean }) {
  const { org } = useAuth()
  const qc = useQueryClient()
  const [[from, to], setRange] = useState<[string, string]>(fyDefault())
  const [err, setErr] = useState('')
  const st = useQuery<TallyStT>({ queryKey: ['tally', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/tally`), enabled: !!org,
    refetchInterval: (q) => ((q.state.data as TallyStT | undefined)?.pending ? 4000 : false) })
  const go = useMutation({
    mutationFn: () => api<TallyStT>(`/api/orgs/${org!.id}/tally/vouchers`, { body: { date_from: from, date_to: to } }),
    onSuccess: () => { setErr(''); qc.invalidateQueries({ queryKey: ['tally', org?.id] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const s = st.data
  const months = s?.vouchers ?? []
  const wasPending = months.some((m) => m.status === 'queued' || m.status === 'running')
  useEffect(() => { if (!wasPending && months.length) qc.invalidateQueries({ queryKey: ['books-files', org?.id] }) }, [wasPending, months.length, org?.id, qc])
  const ready = s?.connector_online && s?.tally_ok && s?.company_open
  return (
    <Card>
      <CardHeader>
        <CardTitle>Read from Tally</CardTitle>
        <span className="text-xs text-muted-foreground">{s?.tally_company ?? org?.name}: purchases, sales, credit and debit notes, payments, receipts and the input tax ledgers, read through the Tally connector a month at a time and kept below as books files. Read only: nothing changes in Tally.</span>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {s && !ready && <p className="text-xs text-warning">{!s.connector_online ? 'The Tally connector is offline: check the office server is on.' : !s.tally_ok ? "The connector can't reach Tally: open TallyPrime on the office server." : `Open ${s.tally_company} in Tally (on the server or the PC of the person who works on it) before reading.`}</p>}
        <div className="flex flex-wrap items-end gap-2">
          <div><Label>From</Label><input type="date" className="h-9 rounded-md border border-border bg-card px-2 text-sm" value={from} onChange={(e) => setRange([e.target.value, to])} /></div>
          <div><Label>To</Label><input type="date" className="h-9 rounded-md border border-border bg-card px-2 text-sm" value={to} onChange={(e) => setRange([from, e.target.value])} /></div>
          <Button disabled={!edit || !ready || go.isPending || !!s?.pending} onClick={() => go.mutate()}>{s?.pending ? 'Reading…' : 'Read vouchers from Tally'}</Button>
        </div>
        <p className="text-xs text-muted-foreground">For Rule 37, read bills from 18 months before the year starts. Reading a month again replaces what was read for it before.</p>
        {err && <p className="text-xs text-destructive">{err}</p>}
        {months.length > 0 && (
          <div className="divide-y divide-border rounded-md border border-border text-xs">
            {months.map((m) => (
              <div key={m.id} className="flex flex-wrap gap-2 px-3 py-1.5">
                <span className="w-24 font-medium">{fmtDate(m.from).slice(3)}</span>
                {m.status === 'done' && m.by_type && <span className="basis-full pl-[6.5rem] text-muted-foreground">By voucher type: {Object.entries(m.by_type).map(([k, n]) => `${k || '(none)'} ${n}`).join(', ')}</span>}
                <span className={cn(m.status === 'failed' && 'text-destructive')}>
                  {m.status === 'done' ? `${m.vouchers ?? 0} vouchers: ` + Object.entries(m.kept ?? {}).filter(([, n]) => n).map(([k, n]) => `${n} ${KEPT_LABEL[k] ?? k}`).join(', ')
                    : m.status === 'failed' ? `Failed: ${m.error}` : m.status === 'running' ? 'Reading from Tally…' : 'Waiting'}
                </span>
                {m.status === 'done' && (m.not_taken?.length ?? 0) > 0 && (
                  <details className="basis-full pl-[6.5rem] text-muted-foreground">
                    <summary className="cursor-pointer">Examples of vouchers not used for GST (journals such as salary, depreciation or provisions are expected here)</summary>
                    {m.not_taken!.map((x, i) => (
                      <div key={i} className="mt-1">{x.type} {x.number} · {x.date ? fmtDate(x.date) : ''}{x.party ? ` · ${x.party}` : ''}: {x.entries.map((e) => `${e.ledger} (${e.group}) ${e.amount < 0 ? 'Dr' : 'Cr'} ${Math.abs(e.amount).toLocaleString('en-IN')}`).join('; ')}</div>
                    ))}
                  </details>
                )}
              </div>
            ))}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
