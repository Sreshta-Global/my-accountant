import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, ChevronLeft, Download, ChevronRight, Plus, RotateCcw, SkipForward, Trash2 } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import { TallyPost } from '@/components/TallyPost'
import { DocFrame, LayoutSwitch, useDocLayout } from '@/components/DocView'
import type { BillLineT, CustomerT, SalesBatchT, SalesInvoiceT, SalesReviewT } from '@/lib/types'
import { cn, money } from '@/lib/utils'
import { Stat } from './Review'
import { PostToZoho } from '@/components/Zoho'

type Tab = 'review' | 'done' | 'zoho'

/** The books this company keeps: Zoho or Tally (the current company's). */
function useBooks() { const { org } = useAuth(); return org?.provider === 'tally' ? 'Tally' : 'Zoho' }

function BatchLock({ b, onErr }: { b: SalesBatchT; onErr: (m: string) => void }) {
  const bk = useBooks()
  const { can } = useAuth()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [ask, setAsk] = useState(false)
  const run = async (path: string, method = 'POST') => {
    try {
      await api(`/api/sales-batches/${b.id}${path}`, { method, body: method === 'POST' ? {} : undefined })
      if (method === 'DELETE') { qc.invalidateQueries({ queryKey: ['sales-batches'] }); nav('/sales'); return }
      qc.invalidateQueries()
    } catch (e: any) { onErr(e.message); setAsk(false) }
  }
  const [checking, setChecking] = useState(false)
  const recheck = async () => {
    setChecking(true)
    try {
      const r = await api<any>(`/api/sales-batches/${b.id}/zoho-recheck`, { body: {} })
      const gone = (r.released ?? 0) + (r.released_elsewhere ?? 0)
      onErr('')
      alert(`Checked against ${bk}: ${r.stats.in_zoho ?? 0} already in ${bk}, ${r.stats.number_clash ?? 0} number clashes, ${r.stats.credit_notes_in_zoho ?? 0} credit notes already in ${bk}, ${r.stats.original_paid ?? 0} on paid invoices${gone ? `; ${gone} posted earlier were deleted in Zoho and let go` : ''}.`)
      qc.invalidateQueries()
    } catch (e: any) { onErr(e.message) } finally { setChecking(false) }
  }
  return (
    <>
      {b.source === 'eco' && !b.locked && can('sales:prepare') && <Button size="sm" variant="outline" disabled={checking} onClick={recheck}
        title="Step 2: compares the documents with the books (already there, number clashes, paid originals) without uploading the file again">{checking ? 'Comparing…' : b.stats?.compared ? `Compare with ${bk} again` : `Compare with ${bk}`}</Button>}
      {b.source === 'eco' && !b.locked && can('sales:prepare') && <Button size="sm" variant="outline" disabled={checking}
        onClick={async () => { if (!confirm('Read the uploaded files again? The documents are made again from them (approvals are cleared). Only possible while nothing in the batch is in Zoho.')) return
          try { await api(`/api/eco/sales-batches/${b.id}/read-again`, { body: {} }); onErr(''); qc.invalidateQueries() } catch (e: any) { onErr(e.message) } }}
        title="Reads every uploaded file again, without uploading them again">Read files again</Button>}
      {b.locked
        ? <span className="flex items-center gap-1 text-xs"><Badge tone="info">Locked by {b.locked.by} · {b.locked.at.slice(0, 10)}</Badge>
          {can('sales:approve') && <Button size="sm" variant="outline" onClick={() => run('/unlock')}>Unlock</Button>}</span>
        : can('sales:approve') && <Button size="sm" variant="outline" title="Finalise: nothing in it can be changed or deleted until it is unlocked; posting still works"
          onClick={() => run('/lock')}>Lock</Button>}
      {!b.locked && can('sales:prepare') && (ask
        ? <span className="flex items-center gap-1 text-xs">Delete the whole batch?
          <Button size="sm" variant="outline" onClick={() => setAsk(false)}>Cancel</Button>
          <Button size="sm" variant="danger" onClick={() => run('', 'DELETE')}>Yes, delete</Button></span>
        : <Button size="sm" variant="outline" title="Not possible once anything in it is in Zoho" onClick={() => setAsk(true)}><Trash2 className="h-4 w-4" /> Delete batch</Button>)}
    </>
  )
}

export function SalesReviewPage() {
  const none = useNoBooks()
  const bk = useBooks()
  const { id } = useParams()
  const qc = useQueryClient()
  const { can } = useAuth()
  const [tab, setTab] = useState<Tab>('review')
  const [sel, setSel] = useState<number | null>(null)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const { data, isLoading } = useQuery<SalesReviewT>({
    queryKey: ['sales-review', id],
    queryFn: () => api(`/api/sales-batches/${id}/review`),
    refetchInterval: (q) => (q.state.data?.batch.status === 'running' ? 1000 : false),
  })
  const bulk = useMutation({
    mutationFn: () => api<any>(`/api/sales-batches/${id}/approve-ready`, { body: {} }),
    onSuccess: (r) => { setMsg(`Approved ${r.approved}. ${r.need_fixing ? `${r.need_fixing} still need fixing.` : ''}`); qc.invalidateQueries({ queryKey: ['sales-review', id] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const [delAll, setDelAll] = useState(false)
  const skippedIds = useMemo(() => data?.invoices.filter((b) => b.status === 'skipped').map((b) => b.id) ?? [], [data])
  const delSkipped = useMutation({
    mutationFn: () => api<any>(`/api/sales-batches/${id}/delete`, { body: { ids: skippedIds } }),
    onSuccess: (r) => { setDelAll(false); setMsg(`Deleted ${r.deleted} skipped invoice${r.deleted === 1 ? '' : 's'}.`); qc.invalidateQueries({ queryKey: ['sales-review', id] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const drafts = useMemo(() => data?.invoices.filter((b) => b.status === 'draft') ?? [], [data])
  const done = useMemo(() => data?.invoices.filter((b) => b.status !== 'draft') ?? [], [data])
  const list = tab === 'review' ? drafts : done
  useEffect(() => {
    if (list.length && !list.some((b) => b.id === sel)) setSel(list[0].id)
  }, [list, sel])

  if (isLoading || !data) return <p className="text-sm text-muted-foreground">Loading…</p>
  const b = data.batch
  if (b.status === 'running')
    return (
      <Card className="mx-auto max-w-md"><CardContent className="space-y-3 p-6">
        <div className="text-sm font-medium">Reading {b.name}…</div>
        <div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${b.job?.progress ?? 5}%` }} /></div>
        <div className="text-xs text-muted-foreground">{b.job?.message}</div>
      </CardContent></Card>
    )
  if (b.status === 'failed')
    return <Card className="mx-auto max-w-xl"><CardContent className="space-y-2 p-6"><div className="font-medium text-danger">Reading the invoices failed</div><p className="text-sm">{b.job?.message ?? b.stats?.error}</p></CardContent></Card>

  const st = b.stats
  const ready = drafts.filter((x) => x.problems.length === 0).length
  const current = list.find((x) => x.id === sel) ?? null
  const idx = current ? list.indexOf(current) : -1
  const next = () => { if (idx >= 0 && idx < list.length - 1) setSel(list[idx + 1].id) }
  const skipped = skippedIds.length

  return (
    <div className="mx-auto max-w-[1500px] space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{b.name}</h1>
          <p className="text-xs text-muted-foreground">{b.org_name} · {none ? 'approved invoices are downloaded as Excel' : `each invoice goes to ${bk} as a sales invoice with its own number`}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" onClick={() => download(`/api/sales-batches/${b.id}/excel`, `${b.name}.xlsx`)}>
            <Download className="h-4 w-4" /> Download Excel</Button>
          <BatchLock b={b} onErr={setErr} />
          {tab === 'review' && can('sales:approve') && !b.locked && (
            <Button size="sm" disabled={!ready || bulk.isPending} onClick={() => bulk.mutate()}><Check className="h-4 w-4" /> Approve {ready} ready</Button>
          )}
        </div>
        {tab === 'done' && can('sales:prepare') && skipped > 0 && (delAll ? (
          <span className="flex items-center gap-1 text-xs">Delete the {skipped} skipped invoice{skipped === 1 ? '' : 's'}?
            <Button size="sm" variant="outline" onClick={() => setDelAll(false)}>Cancel</Button>
            <Button size="sm" variant="danger" disabled={delSkipped.isPending} onClick={() => delSkipped.mutate()}>Yes, delete</Button></span>
        ) : <Button size="sm" variant="outline" onClick={() => setDelAll(true)}><Trash2 className="h-4 w-4" /> Delete {skipped} skipped</Button>)}
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <Stat label="Invoices" value={st.invoices ?? 0} sub={money(st.total)} />
        {b.source === 'gstr1'
          ? <Stat label={`Already in ${bk}`} value={st.in_zoho ?? 0} sub={`set aside, found in ${bk}'s invoices`} />
          : b.source !== 'proposal' && <Stat label="Read well" value={st.read_good ?? 0} sub={`${st.read_partial ?? 0} partly · ${st.unread ?? 0} to type`} tone="high" />}
        <Stat label="To review" value={st.draft ?? 0} sub={`${ready} ready to approve`} tone="medium" />
        <Stat label="Approved" value={st.approved ?? 0} />
        <Stat label="Possible duplicates" value={st.duplicates ?? 0} tone={st.duplicates ? 'low' : undefined} />
        {!none && <Stat label={`Posted to ${bk}`} value={st.posted ?? 0} />}
      </div>
      <SourceNote stats={st} source={b.source} />
      {b.source === 'eco' && <FileCheck bid={b.id} />}
      {b.source === 'eco' && <DryRun bid={b.id} compared={!!(st.compared || (st.compared === undefined && st.zoho_check))} />}
      {tab === 'review' && <MissingCustomers bid={id!} onMsg={(m) => { setMsg(m); setErr('') }} onErr={setErr} />}
      {err && <div className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{err}</div>}
      {msg && <div className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm">{msg}</div>}
      <Tabs<Tab> value={tab} onChange={(t) => { setTab(t); setMsg(''); setErr('') }} items={[
        { value: 'review', label: 'To review', count: drafts.length },
        { value: 'done', label: 'Approved / skipped', count: done.length },
        ...(none ? [] : [{ value: 'zoho' as Tab, label: b.provider === 'tally' ? 'Post to Tally' : 'Post to Zoho' }]),
      ]} />
      {tab === 'zoho' && b.provider === 'tally' ? (
        <TallyPost kind="sales" bid={id!} orgId={b.org_id} canPost={can('sales:post')} canPrepare={can('sales:prepare')}
          onPosted={() => qc.invalidateQueries({ queryKey: ['sales-review', id] })} />
      ) : tab === 'zoho' ? (
        <div className="space-y-3">
        {can('sales:post') && <MarkSent id={id!} onMsg={setMsg} onErr={setErr} />}
        <PostToZoho previewUrl={`/api/sales-batches/${id}/zoho-preview`} postUrl={`/api/sales-batches/${id}/zoho-post`} queryKey={['sales-zoho', id]}
          canPost={can('sales:post')} onPosted={() => qc.invalidateQueries({ queryKey: ['sales-review', id] })}
          reopen={can('sales:approve') ? async (it) => { await api(`/api/sales-invoices/${it.entity_id}/reopen`, { body: {} }); setMsg(`${it.label}: back to review. Fix it in To review, approve, and post again.`) } : undefined}
          intro="Approved invoices are created in Zoho as sales invoices, keeping your invoice numbers, and marked sent (credit notes: open). No files are attached. GST is taken from the org's taxes in Zoho, and the place of supply decides IGST or CGST+SGST." />
        </div>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
          <InvoiceList invs={list} sel={sel} onSel={setSel} data={data} />
          {current ? (
            <InvoicePane key={`${current.id}-${current.status}`} inv={current} data={data} bid={id!} onDone={(m) => { setMsg(m); setErr(''); next() }} onErr={setErr}
              nav={{ prev: idx > 0 ? () => setSel(list[idx - 1].id) : undefined, next: idx < list.length - 1 ? next : undefined, pos: `${idx + 1} of ${list.length}` }} />
          ) : <p className="text-sm text-muted-foreground">{tab === 'review' ? 'Nothing left to review.' : 'Nothing approved or skipped yet.'}</p>}
        </div>
      )}
    </div>
  )
}

const quality = (b: SalesInvoiceT) =>
  b.read_quality === 'good' ? <Badge tone="high">read</Badge> : b.read_quality === 'partial' ? <Badge tone="medium">partly read</Badge> : <Badge tone="low">type in</Badge>

function InvoiceList({ invs, sel, onSel, data }: { invs: SalesInvoiceT[]; sel: number | null; onSel: (id: number) => void; data: SalesReviewT }) {
  const bk = useBooks()
  const customers = useMemo(() => Object.fromEntries(data.customers.map((v) => [v.id, v.name])), [data.customers])
  return (
    <Card className="max-h-[78vh] overflow-y-auto">
      {invs.map((b) => (
        <button key={b.id} onClick={() => onSel(b.id)}
          className={cn('block w-full cursor-pointer border-b border-border px-3 py-2 text-left last:border-0 hover:bg-muted/50', sel === b.id && 'bg-primary/5')}>
          <div className="flex items-center gap-1.5">
            <span className="min-w-0 flex-1 truncate text-sm font-medium">{(b.customer_id && customers[b.customer_id]) || b.customer_name || b.customer_gstin || b.filename}</span>
            <span className="text-xs tabular-nums">{b.total ? money(b.total) : '—'}</span>
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="min-w-0 flex-1 truncate">{b.invoice_no ?? b.filename}</span>
            {b.doc_type === 'credit_note' && <Badge tone="medium">credit note</Badge>}
            {b.doc_type === 'debit_note' && <Badge tone="neutral">debit note</Badge>}
            {b.kind && <span>{b.kind}</span>}
            {b.status === 'draft' ? (b.problems.length ? <Badge tone="medium">{b.problems.length} to fix</Badge> : <Badge tone="high">ready</Badge>)
              : <Badge tone={b.status === 'skipped' ? 'neutral' : 'high'}>{b.status === 'posted' ? `in ${bk}` : b.status}</Badge>}
            {b.duplicate_of && b.status === 'draft' && <Badge tone="low">duplicate?</Badge>}
          </div>
        </button>
      ))}
    </Card>
  )
}

function SourceNote({ stats, source }: { stats: Record<string, any>; source: string }) {
  const [open, setOpen] = useState<string | null>(null)
  const unknown = Object.entries(stats.read?.unknown_types ?? {})
  if (source === 'eco' && unknown.length) return (
    <div className="space-y-1 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs">
      <div>Left out, row type not known yet: {unknown.map(([w, n]) => `${w} (${n})`).join(', ')}. Map them under Sales › Marketplaces and read the report again.</div>
      {stats.zoho_check && <div className="text-muted-foreground">{stats.zoho_check}{stats.in_zoho ? `: ${stats.in_zoho} already there, set aside.` : '.'}</div>}
    </div>
  )
  if (source !== 'gstr1') return stats.zoho_check ? <div className="rounded-md border border-border bg-muted/30 px-3 py-2 text-xs">{stats.zoho_check}{stats.in_zoho ? `: ${stats.in_zoho} already there, set aside under Approved / skipped.` : '.'}</div> : null
  const groups: [string, string, any[], number][] = [
    ['b2cs', 'B2CS summaries (rate and state, not invoices)', stats.b2cs ?? [], stats.b2cs_count ?? 0],
    ['notes', 'credit/debit notes', stats.notes ?? [], stats.notes_count ?? 0],
    ['exports', 'export invoices', stats.exports ?? [], stats.exports_count ?? 0],
  ]
  return (
    <div className="space-y-1 rounded-md border border-border bg-muted/30 px-3 py-2 text-xs">
      <div>From GSTR-1{stats.file ? ` (${stats.file})` : ''}{stats.period ? `, period ${stats.period.slice(0, 2)}/${stats.period.slice(2)}` : ''}. {stats.zoho_check ?? ''}{stats.in_zoho ? `: ${stats.in_zoho} already there, set aside under Approved / skipped.` : '.'}</div>
      {groups.filter(([, , , n]) => n > 0).map(([k, label, rows, n]) => (
        <div key={k}>
          {n} {label} listed here and not posted for now.
          <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => setOpen(open === k ? null : k)}>{open === k ? 'Hide' : 'Show'}</button>
          {open === k && (
            <table className="mt-1 w-full tabular-nums">
              <tbody>{rows.map((r, i) => (
                <tr key={i} className="border-t border-border">
                  {k === 'b2cs'
                    ? <><td className="py-0.5">State {r.pos ?? '?'}</td><td>{r.rate ?? '?'}%</td><td>{r.type}</td><td className="text-right">{money(r.taxable)} taxable</td></>
                    : <><td className="py-0.5">{r.type}</td><td>{r.no}</td><td>{r.date}</td><td className="font-mono">{r.gstin ?? ''}</td><td className="text-right">{money(r.total)}</td></>}
                </tr>
              ))}</tbody>
            </table>
          )}
        </div>
      ))}
      {(stats.skipped_sheets ?? []).length > 0 && <div className="text-muted-foreground">Sheets not read: {stats.skipped_sheets.join(', ')}</div>}
    </div>
  )
}

type MissingT = { key: string; gstin: string | null; name: string | null; state: string | null; gst_treatment: string; treatment_label: string; invoice_ids: number[]; total: number }
type CustomerResultT = { gstin: string | null; name: string; result: string; message: string | null; customer_id?: number; invoices?: number }

function useCreateCustomers(bid: string) {
  const qc = useQueryClient()
  return async (customers: { gstin: string | null; name: string; invoice_ids: number[] }[]) => {
    try {
      return await api<{ results: CustomerResultT[]; created: number; found: number; queued?: number }>(`/api/sales-batches/${bid}/create-customers`, { body: { customers } })
    } finally {
      qc.invalidateQueries({ queryKey: ['sales-review', bid] })
      qc.invalidateQueries({ queryKey: ['missing-customers', bid] })
      // a Tally customer is created by the connector a little later: look again then
      setTimeout(() => { qc.invalidateQueries({ queryKey: ['sales-review', bid] }); qc.invalidateQueries({ queryKey: ['missing-customers', bid] }) }, 20000)
    }
  }
}

type MissingResp = { customers: MissingT[]; own?: boolean; linked: boolean; provider?: string; writes?: boolean | null; company?: string | null }

function MissingCustomers({ bid, onMsg, onErr }: { bid: string; onMsg: (m: string) => void; onErr: (m: string) => void }) {
  const { can } = useAuth()
  const { data } = useQuery<MissingResp>({ queryKey: ['missing-customers', bid], queryFn: () => api(`/api/sales-batches/${bid}/missing-customers`) })
  const tally = data?.provider === 'tally'
  const books = tally ? 'Tally' : 'Zoho'
  const create = useCreateCustomers(bid)
  const [open, setOpen] = useState(false)
  const [names, setNames] = useState<Record<string, string>>({})
  const [picked, setPicked] = useState<Record<string, boolean>>({})
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState<CustomerResultT[]>([])
  const own = !!data?.own
  const rows = data?.customers ?? []
  if (!rows.length && !results.length) return null
  const nameOf = (m: MissingT) => (names[m.key] ?? m.name ?? '').trim()
  const isPicked = (m: MissingT) => (picked[m.key] ?? true) && !!nameOf(m)
  const chosen = rows.filter(isPicked)
  async function go() {
    setBusy(true)
    try {
      const r = await create(chosen.map((m) => ({ gstin: m.gstin, name: nameOf(m), invoice_ids: m.invoice_ids })))
      setResults(r.results)
      onMsg(tally
        ? `${r.queued ?? 0} customer${r.queued === 1 ? '' : 's'} sent to Tally${r.found ? `, ${r.found} already there and picked` : ''}. They are picked on the invoices once Tally creates them (Tally must be open with this company).`
        : `${r.created} customer${r.created === 1 ? '' : 's'} ${own ? 'added to the list' : 'created in Zoho'}${r.found ? `, ${r.found} already there and linked` : ''}.`)
      setConfirm(false)
    } catch (e: any) {
      onErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  const noName = rows.filter((m) => !m.name).length
  return (
    <div className="rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <span className="flex-1">{rows.length ? `${rows.length} customer${rows.length === 1 ? ' is' : 's are'} not in your ${own ? '' : `${books} `}customer list.` : own ? 'Customers added.' : 'Customers created.'}</span>
        {rows.length > 0 && (own ? can('sales:prepare') : can('sales:post') && data?.linked && !(tally && data?.writes === false)) && <Button size="sm" variant="outline" onClick={() => setOpen(!open)}>{open ? 'Hide' : own ? 'Add to the list…' : `Create in ${books}…`}</Button>}
        {rows.length > 0 && !own && !data?.linked && <span className="text-muted-foreground">{tally ? 'Map this company to a Tally company (Connect › Tally) to create them.' : 'Link this org to Zoho (Connect › Zoho) to create them.'}</span>}
        {rows.length > 0 && tally && data?.linked && data?.writes === false && <span className="text-muted-foreground">The Tally connector is read only. Run install.cmd again on the Tally PC and answer Y to "Allow posting into Tally?".</span>}
      </div>
      {results.length > 0 && <ul className="mt-1 space-y-0.5">{results.map((r, i) => <li key={i} className={['created', 'found', 'queued'].includes(r.result) ? '' : 'text-danger'}>• {r.name || r.gstin}: {r.message}</li>)}</ul>}
      {open && rows.length > 0 && (
        <div className="mt-2 space-y-2">
          <div className="overflow-x-auto">
            <table className="w-full min-w-[560px]">
              <thead className="text-left text-muted-foreground"><tr><th className="w-6"></th><th className="font-normal">{own ? 'Name' : `Name in ${books}`}</th><th className="font-normal">GSTIN</th><th className="font-normal">GST treatment</th><th className="font-normal">State</th><th className="text-right font-normal">Invoices</th></tr></thead>
              <tbody>
                {rows.map((m) => (
                  <tr key={m.key} className="border-t border-border">
                    <td><input type="checkbox" aria-label={`Create ${m.name ?? m.gstin}`} checked={isPicked(m)} disabled={!nameOf(m)} onChange={(e) => setPicked({ ...picked, [m.key]: e.target.checked })} /></td>
                    <td className="py-1 pr-2"><Input className={cn('h-7 text-xs', !nameOf(m) && 'border-warning')} value={names[m.key] ?? m.name ?? ''} placeholder="Type the customer's name" aria-label="Customer name" onChange={(e) => setNames({ ...names, [m.key]: e.target.value })} /></td>
                    <td className="font-mono">{m.gstin ?? '—'}</td>
                    <td>{m.treatment_label}</td>
                    <td>{m.state ?? '—'}</td>
                    <td className="text-right tabular-nums">{m.invoice_ids.length} · {money(m.total)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {noName > 0 && <p className="text-muted-foreground">GSTR-1 carries no customer names, so type the name for each GSTIN. Rows without a name are left out.</p>}
          {confirm ? (
            <span className="flex flex-wrap items-center gap-1">{tally
              ? <>This creates {chosen.length} ledger{chosen.length === 1 ? '' : 's'} under Sundry Debtors in Tally company {data?.company}, with GSTIN and state. A customer already in the list read from Tally is picked instead.</>
              : own ? <>This adds {chosen.length} customer{chosen.length === 1 ? '' : 's'} to this company's list and picks {chosen.length === 1 ? 'it' : 'them'} on the invoices.</>
              : <>This creates {chosen.length} customer{chosen.length === 1 ? '' : 's'} in Zoho Books. Zoho's list is checked first, so a customer already there is linked instead.</>}
              <Button size="sm" variant="outline" disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button>
              <Button size="sm" disabled={busy} onClick={go}>{busy ? 'Saving…' : own ? 'Yes, add' : 'Yes, create'}</Button></span>
          ) : <Button size="sm" disabled={!chosen.length} onClick={() => setConfirm(true)}>{own ? 'Add' : 'Create'} {chosen.length} customer{chosen.length === 1 ? '' : 's'}{own ? '' : ` in ${books}`}</Button>}
        </div>
      )}
    </div>
  )
}

function NewCustomer({ inv, bid, onMade, onErr }: { inv: SalesInvoiceT; bid: string; onMade: (id: number, m: string) => void; onErr: (m: string) => void }) {
  const create = useCreateCustomers(bid)
  const { data: miss } = useQuery<MissingResp>({ queryKey: ['missing-customers', bid], queryFn: () => api(`/api/sales-batches/${bid}/missing-customers`) })
  const tally = miss?.provider === 'tally'
  const own = !!miss?.own
  const books = tally ? 'Tally' : 'Zoho'
  const [open, setOpen] = useState(false)
  const [name, setName] = useState(inv.customer_name ?? '')
  const [busy, setBusy] = useState(false)
  if (!open) return <button className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setOpen(true)}>{own ? 'Add this customer to the list…' : `Create this customer in ${books}…`}</button>
  async function go() {
    setBusy(true)
    try {
      const r = await create([{ gstin: inv.customer_gstin, name: name.trim(), invoice_ids: [inv.id] }])
      const x = r.results[0]
      if (x?.customer_id && (x.result === 'created' || x.result === 'found')) onMade(x.customer_id, `${x.name || x.gstin}: ${x.message}`)
      else if (x?.result === 'queued') onErr(`${x.name}: ${x.message}`)
      else onErr(x?.message ?? 'Not created')
      setOpen(false)
    } catch (e: any) {
      onErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="mt-1 space-y-1 rounded-md border border-border p-2 text-xs">
      <div className="flex items-center gap-2"><Label>{own ? 'Name' : `Name in ${books}`}</Label><Input className="h-7 flex-1 text-xs" value={name} aria-label="New customer name" onChange={(e) => setName(e.target.value)} /></div>
      <div className="text-muted-foreground">{inv.customer_gstin ? <>GSTIN <span className="font-mono">{inv.customer_gstin}</span> · Registered business</> : 'No GSTIN: created as a consumer'}</div>
      <div className="flex items-center gap-1">{tally ? 'Create it in Tally (under Sundry Debtors)?' : own ? 'Add it to this company\'s customer list?' : 'Create it in Zoho Books?'}
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>
        <Button size="sm" disabled={busy || !name.trim()} onClick={go}>{busy ? 'Saving…' : own ? 'Yes, add' : 'Yes, create'}</Button></div>
    </div>
  )
}

function Preview({ inv, tall }: { inv: SalesInvoiceT; tall?: boolean }) {
  if (inv.source === 'eco') return <EcoDetails inv={inv} />
  if (inv.source === 'proposal') return <ProposalDetails inv={inv} />
  return inv.has_file ? <FilePreview inv={inv} tall={tall} /> : <Gstr1Details inv={inv} />
}

/** Made from an accepted proposal: what its lines say, as they go to the customer. */
function ProposalDetails({ inv }: { inv: SalesInvoiceT }) {
  const bk = useBooks()
  return (
    <Card className="overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs"><span className="flex-1 font-medium">From proposal {inv.order_id}</span><Badge tone="info">Proposal</Badge></div>
      <div className="space-y-3 p-3 text-sm">
        <table className="w-full"><thead className="text-left text-xs text-muted-foreground"><tr><th className="pb-1 font-medium">Service</th><th className="pb-1 font-medium">SAC</th><th className="pb-1 text-right font-medium">Amount</th></tr></thead>
          <tbody>{inv.lines.map((l, i) => <tr key={i} className="border-t border-border"><td className="py-2 pr-3">{l.description}</td><td className="pr-3 font-mono text-xs">{l.hsn}</td><td className="text-right tabular-nums">{money(l.taxable)}</td></tr>)}</tbody></table>
        <p className="text-xs text-muted-foreground">{inv.status === 'posted' ? `This invoice is in ${bk}.` : bk === 'Zoho' ? 'Leave the invoice number empty and Zoho gives the next one of its own series.' : 'Tally gets the invoice number that is typed here.'}</p>
      </div>
    </Card>
  )
}

function EcoDetails({ inv }: { inv: SalesInvoiceT }) {
  const bk = useBooks()
  const ex = inv.extracted ?? {}
  const row = (k: string, v: any) => <div className="flex gap-2 border-b border-border py-1 last:border-0"><span className="w-36 shrink-0 text-muted-foreground">{k}</span><span className="min-w-0 flex-1">{v ?? '—'}</span></div>
  const z = ex.in_zoho
  const cn = inv.doc_type === 'credit_note'
  return (
    <Card className="flex min-h-[40vh] flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs">
        <span className="min-w-0 flex-1 truncate font-medium">From the {inv.marketplace ?? 'marketplace'} report{ex.sheet ? ` · ${ex.sheet}` : ''}</span>
        <Badge tone={cn ? 'medium' : 'info'}>{cn ? 'Credit note' : inv.doc_type === 'debit_note' ? 'Debit note' : 'Invoice'}</Badge>
      </div>
      <div className="space-y-3 p-3 text-xs">
        {z && <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2">{bk} already has this invoice: {z.invoice_number} for {z.customer ?? 'the customer'}, dated {z.date}. It was set aside; bring it back only if it's a different invoice.</div>}
        {inv.doc_type === 'debit_note' && <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2">Debit notes are listed but not posted from here: enter it in {bk}.</div>}
        <div>
          {row(cn ? 'Credit note' : 'Invoice', `${inv.invoice_no ?? ''}${inv.invoice_date ? ` · ${inv.invoice_date}` : ''}`)}
          {ex.report_no && row('Number in the report', `${ex.report_no} (posted as ${inv.invoice_no}: numbering in Marketplace settings)`)}
          {cn && row('Against invoice', inv.ref_invoice_no)}
          {(ex.warehouse || ex.seller_gstin) && row('Sold from', [ex.warehouse, ex.seller_gstin].filter(Boolean).join(' · '))}
          {row('Order IDs', (ex.order_ids ?? []).slice(0, 6).join(', ') + ((ex.order_ids ?? []).length > 6 ? ` and ${(ex.order_ids ?? []).length - 6} more` : ''))}
          {row('Buyer', ex.buyer ? `${ex.buyer} · ${inv.customer_gstin}` : inv.customer_gstin ? inv.customer_gstin : 'Consumer (B2C)')}
          {row('Place of supply', inv.place_of_supply)}
          {row('HSN', (ex.hsn ?? []).join(', '))}
          {row('Taxable · tax', `${money(ex.taxable)} · ${money(ex.tax)}`)}
          {row('Value', money(inv.total))}
          {(Number(ex.tcs) !== 0 || Number(ex.tds) !== 0) && row('TCS · TDS', `${money(ex.tcs)} · ${money(ex.tds)} (booked when the payout is posted)`)}
          {row('Report rows', ex.rows)}
        </div>
      </div>
    </Card>
  )
}

function Gstr1Details({ inv }: { inv: SalesInvoiceT }) {
  const bk = useBooks()
  const ex = inv.extracted ?? {}
  const z = ex.in_zoho
  const row = (k: string, v: any) => <div className="flex gap-2 border-b border-border py-1 last:border-0"><span className="w-36 shrink-0 text-muted-foreground">{k}</span><span className="min-w-0 flex-1">{v ?? '—'}</span></div>
  return (
    <Card className="flex min-h-[40vh] flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs">
        <span className="min-w-0 flex-1 truncate font-medium">From GSTR-1{ex.sheet ? ` · ${ex.sheet}` : ''}</span>
        <Badge tone="info">GSTR-1</Badge>
      </div>
      <div className="space-y-3 p-3 text-xs">
        {z && <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2">{bk} already has this invoice: {z.invoice_number} for {z.customer ?? 'the customer'}, dated {z.date}. It was set aside; bring it back only if it's a different invoice.</div>}
        <div>
          {row('Customer GSTIN', inv.customer_gstin ? <span className="font-mono">{inv.customer_gstin}</span> : 'none (B2C)')}
          {row('Invoice', `${inv.invoice_no ?? ''}${inv.invoice_date ? ` · ${inv.invoice_date}` : ''}`)}
          {row('Invoice value', ex.invoice_value != null ? money(ex.invoice_value) : '—')}
          {row('Place of supply', inv.place_of_supply)}
          {row('Reverse charge', ex.reverse_charge ? 'Yes' : 'No')}
          {row('Taxable', money(ex.taxable))}
          {row('Tax in GSTR-1', Number(ex.igst) > 0 ? `IGST ${money(ex.igst)}` : Number(ex.cgst) > 0 ? `CGST ${money(ex.cgst)} + SGST ${money(ex.sgst)}` : '—')}
        </div>
      </div>
    </Card>
  )
}

function FilePreview({ inv, tall }: { inv: SalesInvoiceT; tall?: boolean }) {
  const [url, setUrl] = useState<string | null>(null)
  const [kind, setKind] = useState('')
  const [text, setText] = useState('')
  useEffect(() => {
    let u: string | null = null
    api<Blob>(`/api/sales-invoices/${inv.id}/file`).then(async (blob) => {
      u = URL.createObjectURL(blob)
      setKind(blob.type)
      if (blob.type.startsWith('text/')) setText(await blob.text())
      setUrl(u)
    }).catch(() => setUrl(null))
    return () => { if (u) URL.revokeObjectURL(u) }
  }, [inv.id])
  return (
    <Card className="flex min-h-[60vh] flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs">
        <span className="min-w-0 flex-1 truncate font-medium">{inv.filename}</span>
        {quality(inv)}
        <span className="text-muted-foreground">{inv.read_method === 'ocr' ? 'OCR' : inv.read_method === 'text' ? 'text' : inv.read_method === 'sheet' ? 'sheet' : 'not read'}</span>
      </div>
      <div className="flex-1 bg-muted/30">
        <DocFrame url={url} kind={kind} text={text} title="Invoice" tall={tall} empty={<p className="p-4 text-sm text-muted-foreground">Word or Excel invoice: the browser can't show it here. Check the details read on the right against the file.</p>} />
      </div>
    </Card>
  )
}

function CustomerPicker({ customers, value, onChange }: { customers: CustomerT[]; value: number | null; onChange: (v: number | null) => void }) {
  const [q, setQ] = useState('')
  const shown = useMemo(() => {
    const s = q.trim().toLowerCase()
    return customers.filter((v) => (v.is_active || v.id === value) && (!s || v.name.toLowerCase().includes(s) || (v.gstin ?? '').toLowerCase().includes(s) || v.id === value))
  }, [customers, q, value])
  return (
    <div className="space-y-1">
      <Input className="h-8 text-xs" placeholder="Search customer name or GSTIN…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search customers" />
      <Select className={cn('h-8 text-xs', !value && 'border-warning')} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} aria-label="Customer">
        <option value="">Pick the customer…</option>
        {shown.map((v) => <option key={v.id} value={v.id}>{v.name}{v.gstin ? ` · ${v.gstin}` : ''}</option>)}
      </Select>
    </div>
  )
}

function IncomeSelect({ accounts, value, onChange }: { accounts: SalesReviewT['accounts']; value: number | null; onChange: (v: number | null) => void }) {
  const groups = useMemo(() => {
    const g: Record<string, SalesReviewT['accounts']> = {}
    accounts.filter((a) => a.is_active || a.id === value).forEach((a) => { (g[a.account_type ?? 'Other'] ??= []).push(a) })
    const first = (t: string) => (/^income$/i.test(t) ? 0 : /income/i.test(t) ? 1 : 2)
    return Object.entries(g).sort(([a], [b]) => first(a) - first(b) || a.localeCompare(b))
  }, [accounts, value])
  return (
    <Select className={cn('h-8 text-xs', !value && 'border-warning')} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} aria-label="Income account">
      <option value="">Pick from the Chart of Accounts…</option>
      {groups.map(([t, as]) => <optgroup key={t} label={t}>{as.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>)}
    </Select>
  )
}

const r2 = (n: number) => Math.round(n * 100) / 100

function InvoicePane({ inv, data, bid, onDone, onErr, nav }: {
  inv: SalesInvoiceT; data: SalesReviewT; bid: string; onDone: (m: string) => void; onErr: (m: string) => void
  nav: { prev?: () => void; next?: () => void; pos: string }
}) {
  const none = useNoBooks()
  const bk = useBooks()
  const [layout, setLayout] = useDocLayout()
  const { can } = useAuth()
  const qc = useQueryClient()
  const editable = inv.status === 'draft' && can('sales:prepare')
  const [f, setF] = useState({
    customer_id: inv.customer_id, account_id: inv.account_id, invoice_no: inv.invoice_no ?? '', invoice_date: inv.invoice_date ?? '',
    due_date: inv.due_date ?? '', place_of_supply: inv.place_of_supply ?? '', inter_state: inv.inter_state,
    lines: (inv.lines.length ? inv.lines : [{ taxable: '', rate: null }]) as BillLineT[], cess: inv.cess, adjustment: inv.adjustment,
    total: inv.total ?? '', notes: inv.notes ?? '', duplicate_ok: inv.duplicate_ok,
  })
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const [confirmDel, setConfirmDel] = useState(false)
  const set = (p: Partial<typeof f>) => setF({ ...f, ...p })
  // a customer created from the note above the list, while this form is open
  useEffect(() => { if (inv.customer_id) setF((x) => (x.customer_id ? x : { ...x, customer_id: inv.customer_id })) }, [inv.customer_id])
  const taxable = f.lines.reduce((s, l) => s + (Number(l.taxable) || 0), 0)
  const tax = f.lines.reduce((s, l) => s + r2((Number(l.taxable) || 0) * (Number(l.rate) || 0) / 100), 0)
  const sum = r2(taxable + tax + (Number(f.cess) || 0) + (Number(f.adjustment) || 0))
  const diff = r2((Number(f.total) || 0) - sum)
  const sc = inv.suggestion?.customer, sa = inv.suggestion?.account
  const custName = (id?: number | null) => data.customers.find((v) => v.id === id)?.name
  const accName = (id?: number | null) => data.accounts.find((a) => a.id === id)?.name
  const ex = inv.extracted ?? {}

  async function save(then?: 'approve') {
    setBusy(true)
    try {
      const body = { ...f, invoice_no: f.invoice_no || null, invoice_date: f.invoice_date || null, due_date: f.due_date || null, total: f.total || null,
        place_of_supply: f.place_of_supply || null, lines: f.lines.filter((l) => l.taxable !== '') }
      const saved = await api<SalesInvoiceT>(`/api/sales-invoices/${inv.id}`, { method: 'PUT', body })
      if (then === 'approve') {
        await api(`/api/sales-invoices/${inv.id}/approve`, { body: {} })
        onDone(`Approved ${saved.invoice_no ?? inv.filename}.`)
      } else onDone(saved.problems.length ? `Saved. Still to fix: ${saved.problems.join('; ')}` : 'Saved. Ready to approve.')
      qc.invalidateQueries({ queryKey: ['sales-review', bid] })
    } catch (e: any) {
      onErr(e.message)
      qc.invalidateQueries({ queryKey: ['sales-review', bid] })
    } finally {
      setBusy(false)
    }
  }
  async function act(path: string, m: string, method?: string) {
    setBusy(true)
    try {
      await api(`/api/sales-invoices/${inv.id}${path}`, method ? { method } : { body: {} })
      onDone(m)
      qc.invalidateQueries({ queryKey: ['sales-review', bid] })
    } catch (e: any) {
      onErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  const delBtn = can('sales:prepare') && (inv.status === 'draft' || inv.status === 'skipped') && (confirmDel ? (
    <span className="ml-auto flex items-center gap-1 text-xs">{inv.has_file ? 'Delete this invoice and its file?' : 'Delete this invoice?'}
      <Button size="sm" variant="outline" disabled={busy} onClick={() => setConfirmDel(false)}>Cancel</Button>
      <Button size="sm" variant="danger" disabled={busy} onClick={() => act('', `Deleted ${inv.invoice_no ?? inv.filename}.`, 'DELETE')}>Yes, delete</Button></span>
  ) : <Button size="sm" variant="ghost" className="ml-auto text-danger" disabled={busy} onClick={() => setConfirmDel(true)}><Trash2 className="h-4 w-4" /> Delete</Button>)

  return (
    <div className={cn('grid gap-4', layout === 'wide' ? 'xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : layout === 'side' ? 'xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]' : '')}>
      <div className={cn('flex justify-end', layout !== 'below' && 'xl:col-span-2')}><LayoutSwitch value={layout} onChange={setLayout} /></div>
      <div className={cn('min-w-0', layout === 'below' && 'order-last')}><Preview inv={inv} tall={layout === 'below'} /></div>
      <Card>
        <CardHeader>
          <div className="flex w-full items-center gap-2">
            <CardTitle>Sales invoice</CardTitle>
            <span className="text-xs text-muted-foreground">{none ? '' : bk === 'Tally' ? 'Tally › Sales voucher' : 'Zoho › Sales › Invoices'}</span>
            <span className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
              <button aria-label="Previous invoice" disabled={!nav.prev} onClick={nav.prev} className="cursor-pointer rounded p-1 hover:bg-muted disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
              {nav.pos}
              <button aria-label="Next invoice" disabled={!nav.next} onClick={nav.next} className="cursor-pointer rounded p-1 hover:bg-muted disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
            </span>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <fieldset disabled={!editable || busy} className="space-y-3">
            <div className="rounded-md bg-muted/50 px-3 py-2 text-xs">
              <div>{inv.source === 'gstr1' ? 'In GSTR-1' : 'On the invoice'}: <span className="font-medium">{inv.customer_name ?? (inv.source === 'gstr1' ? 'no name in GSTR-1' : 'name not read')}</span>{inv.customer_gstin && <> · GSTIN <span className="font-mono">{inv.customer_gstin}</span></>}{inv.kind && <> · {inv.kind}</>}</div>
              {(ex.hsn?.length ?? 0) > 0 && <div className="mt-0.5 text-muted-foreground">HSN/SAC: <span className="font-mono">{ex.hsn.join(', ')}</span></div>}
              {inv.warnings.map((w, i) => <div key={i} className="mt-0.5 flex items-start gap-1 text-[oklch(0.45_0.1_70)]"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />{w}</div>)}
            </div>
            <div>
              <Label hint={none ? 'from the customer list' : `from your ${bk} customer list`}>Customer</Label>
              <CustomerPicker customers={data.customers} value={f.customer_id} onChange={(v) => set({ customer_id: v })} />
              {sc && <p className="mt-1 text-xs text-muted-foreground">Suggested: {custName(sc.id)} ({sc.score}) · {sc.reason}
                {f.customer_id !== sc.id && editable && <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => set({ customer_id: sc.id })}>use</button>}</p>}
              {!sc && inv.customer_gstin && !f.customer_id && <p className="mt-1 text-xs text-muted-foreground">GSTIN {inv.customer_gstin} is not in your customer list. {none ? 'Add it below.' : 'Create it in Zoho below.'}</p>}
              {!f.customer_id && editable && can(none ? 'sales:prepare' : 'sales:post') && (inv.customer_gstin || inv.customer_name) && !data.customers.some((v) => v.is_active && v.gstin && v.gstin === inv.customer_gstin) &&
                <NewCustomer inv={inv} bid={bid} onMade={(cid, m) => { set({ customer_id: cid }); onErr(''); setNote(m) }} onErr={onErr} />}
              {note && <p className="mt-1 text-xs text-success">{note}</p>}
            </div>
            <div>
              <Label hint="from the Chart of Accounts">Income account</Label>
              <IncomeSelect accounts={data.accounts} value={f.account_id} onChange={(v) => set({ account_id: v })} />
              {sa && <p className="mt-1 text-xs text-muted-foreground">Suggested: {accName(sa.id)} ({sa.score}) · {sa.reason}
                {f.account_id !== sa.id && editable && <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => set({ account_id: sa.id })}>use</button>}</p>}
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div><Label>Invoice number</Label><Input className="h-8 text-xs" placeholder={inv.source === 'proposal' && bk === 'Zoho' ? 'Zoho gives it' : undefined} value={f.invoice_no} onChange={(e) => set({ invoice_no: e.target.value })} aria-label="Invoice number" /></div>
              <div><Label>Invoice date</Label><Input className="h-8 text-xs" type="date" value={f.invoice_date} onChange={(e) => set({ invoice_date: e.target.value })} aria-label="Invoice date" /></div>
              <div><Label>Due date</Label><Input className="h-8 text-xs" type="date" value={f.due_date} onChange={(e) => set({ due_date: e.target.value })} aria-label="Due date" /></div>
              <div><Label>Place of supply</Label>
                <Select className={cn('h-8 text-xs', !f.place_of_supply && 'border-warning')} value={f.place_of_supply} aria-label="Place of supply" onChange={(e) => set({ place_of_supply: e.target.value })}>
                  <option value="">State…</option>
                  {data.states.map((s) => <option key={s.code} value={s.code}>{s.code} · {s.name}</option>)}
                </Select></div>
            </div>
            <div>
              <div className="mb-1 flex items-center gap-3">
                <Label>Taxable value and GST rate</Label>
                <label className="ml-auto flex items-center gap-1.5 text-xs"><input type="checkbox" checked={f.inter_state} onChange={(e) => set({ inter_state: e.target.checked })} /> Inter-state (IGST)</label>
              </div>
              {f.lines.map((l, i) => (
                <div key={i} className="mb-1.5">
                {inv.source === 'proposal' && <div className="mb-1 truncate text-xs text-muted-foreground">{l.description ?? 'Another line'}</div>}
                <div className="flex items-center gap-2">
                  <Input className="h-8 text-right text-xs tabular-nums" inputMode="decimal" value={l.taxable} aria-label="Taxable value"
                    onChange={(e) => set({ lines: f.lines.map((x, j) => (j === i ? { ...x, taxable: e.target.value } : x)) })} />
                  <Select className={cn('h-8 w-32 text-xs', l.rate === null && 'border-warning')} value={l.rate ?? ''} aria-label="GST rate"
                    onChange={(e) => set({ lines: f.lines.map((x, j) => (j === i ? { ...x, rate: e.target.value || null } : x)) })}>
                    <option value="">Rate…</option>
                    {data.rates.map((r) => <option key={r} value={r}>{r}% {f.inter_state ? 'IGST' : 'GST'}</option>)}
                  </Select>
                  <span className="w-24 text-right text-xs tabular-nums text-muted-foreground">+ {money(r2((Number(l.taxable) || 0) * (Number(l.rate) || 0) / 100))}</span>
                  {f.lines.length > 1 && <button aria-label="Remove line" className="cursor-pointer text-muted-foreground hover:text-danger" onClick={() => set({ lines: f.lines.filter((_, j) => j !== i) })}><Trash2 className="h-3.5 w-3.5" /></button>}
                </div></div>
              ))}
              <button className="flex cursor-pointer items-center gap-1 text-xs text-primary hover:underline" onClick={() => set({ lines: [...f.lines, { taxable: '', rate: null }] })}><Plus className="h-3 w-3" /> another rate</button>
            </div>
            <div className="grid grid-cols-3 gap-2">
              <div><Label>Cess</Label><Input className="h-8 text-right text-xs tabular-nums" value={f.cess} onChange={(e) => set({ cess: e.target.value })} aria-label="Cess" /></div>
              <div><Label>Round off</Label><Input className="h-8 text-right text-xs tabular-nums" value={f.adjustment} onChange={(e) => set({ adjustment: e.target.value })} aria-label="Round off" /></div>
              <div><Label>Invoice total</Label><Input className="h-8 text-right text-xs font-medium tabular-nums" value={f.total} onChange={(e) => set({ total: e.target.value })} aria-label="Invoice total" /></div>
            </div>
            {!f.total || !taxable ? <div className="rounded-md bg-muted/60 px-3 py-1.5 text-xs text-muted-foreground">Type the taxable value, rate and invoice total; the check appears here.</div> :
            <div className={cn('rounded-md px-3 py-1.5 text-xs tabular-nums', Math.abs(diff) <= 1 ? 'bg-success/10' : 'bg-danger/10 text-danger')}>
              Taxable {money(taxable)} + GST {money(tax)}{Number(f.cess) ? ` + cess ${money(f.cess)}` : ''}{Number(f.adjustment) ? ` + round off ${f.adjustment}` : ''} = {money(sum)}
              {Math.abs(diff) <= 1 ? ' · matches the invoice total' : ` · differs from the invoice total by ${money(diff)}`}
            </div>}
            {inv.duplicate_of && (
              <label className="flex items-start gap-2 rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-xs">
                <input type="checkbox" checked={f.duplicate_ok} onChange={(e) => set({ duplicate_ok: e.target.checked })} />
                <span>Same file or same invoice number as another invoice already entered. Tick only if this is a different invoice, or skip it.</span>
              </label>
            )}
            <div><Label>Notes</Label><Input className="h-8 text-xs" value={f.notes} onChange={(e) => set({ notes: e.target.value })} aria-label="Notes" /></div>
          </fieldset>
          {inv.status === 'draft' && inv.problems.length > 0 && (
            <ul className="space-y-0.5 text-xs text-danger">{inv.problems.map((p) => <li key={p}>• {p}</li>)}</ul>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            {inv.status === 'draft' ? (
              <>
                {can('sales:approve') && <Button size="sm" disabled={busy} onClick={() => save('approve')}><Check className="h-4 w-4" /> Save and approve</Button>}
                {can('sales:prepare') && <Button size="sm" variant="outline" disabled={busy} onClick={() => save()}>Save</Button>}
                {can('sales:prepare') && <Button size="sm" variant="ghost" disabled={busy} onClick={() => act('/skip', 'Skipped.')}><SkipForward className="h-4 w-4" /> Skip</Button>}
                {delBtn}
              </>
            ) : (
              <>
                <Badge tone={inv.status === 'skipped' ? 'neutral' : 'high'}>{inv.status === 'posted' ? `in ${bk}` : inv.status}</Badge>
                {inv.status !== 'posted' && can('sales:approve') && <Button size="sm" variant="outline" disabled={busy} onClick={() => act('/reopen', 'Back to review.')}><RotateCcw className="h-4 w-4" /> Back to review</Button>}
                {delBtn}
              </>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}


function MarkSent({ id, onMsg, onErr }: { id: string; onMsg: (m: string) => void; onErr: (m: string) => void }) {
  const qc = useQueryClient()
  const { data } = useQuery({ queryKey: ['sales-zoho', id], queryFn: () => api<any>(`/api/sales-batches/${id}/zoho-preview`) })
  const m = useMutation({
    mutationFn: () => api<any>(`/api/sales-batches/${id}/zoho-mark-sent`, { body: {} }),
    onSuccess: (r) => {
      onMsg(`${r.sent} marked sent in Zoho${r.failed.length ? `; ${r.failed.length} not: ${r.failed.slice(0, 3).map((x: any) => `${x.number}: ${x.message}`).join('; ')}` : ''}.`)
      qc.invalidateQueries({ queryKey: ['sales-zoho', id] })
    },
    onError: (e: any) => onErr(e.message),
  })
  if (!data?.drafts) return null
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
      <span>{data.drafts} document{data.drafts === 1 ? ' posted from here is' : 's posted from here are'} still a draft in Zoho.</span>
      <Button size="sm" disabled={m.isPending} onClick={() => { if (confirm(`Mark ${data.drafts} draft${data.drafts === 1 ? '' : 's'} in Zoho as sent (credit notes: open)?`)) m.mutate() }}>
        {m.isPending ? 'Marking…' : 'Mark them sent in Zoho'}</Button>
    </div>
  )
}

/** Per month and seller GSTIN: what goes to Zoho beside the report's totals, TDS / TCS, and the warnings. */
function FileCheck({ bid }: { bid: number }) {
  const bk = useBooks()
  const [open, setOpen] = useState(true)
  const [view, setView] = useState<'rate' | 'hsn' | 'state'>('rate')
  const { data } = useQuery<any>({ queryKey: ['sales-file-check', bid], queryFn: () => api(`/api/sales-batches/${bid}/file-check`), enabled: open })
  const docName: Record<string, string> = { invoice: 'Invoices', credit_note: 'Credit notes' }
  const diff = (v: string) => <span className={cn(Number(v) !== 0 && 'font-medium text-danger')}>{money(v)}</span>
  const th = (hs: string[]) => <thead className="text-left text-muted-foreground"><tr>{hs.map((h) => <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="text-base">Step 1 · File check: what the file says, before {bk}</CardTitle>
        <Button size="sm" variant="outline" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</Button>
      </CardHeader>
      {open && <CardContent className="space-y-3 overflow-x-auto text-xs">
        {!data ? <p className="text-muted-foreground">Working it out…</p> : <>
          {data.stopped?.length > 0 && <div className="rounded-md border border-danger px-3 py-2 text-sm text-danger">
            <div className="font-medium">Nothing in this upload is posted until this is fixed (Sales › Marketplaces › Rules):</div>
            {data.stopped.map((t: string) => <div key={t}>{t}</div>)}</div>}
          <table className="w-full">
            {th(['Month', 'Seller GSTIN', 'Document', 'Count', 'Taxable', 'CGST', 'SGST', 'IGST', 'Cess', 'Value', 'Discount', 'Shipping', 'TCS', 'TDS', 'Report taxable / GST / value', 'Difference taxable / GST / value'])}
            <tbody>{data.rows.map((r: any) => (
              <tr key={`${r.month}${r.gstin}${r.doc_type}`} className="border-t border-border tabular-nums">
                <td className="py-1.5 pr-3">{r.month}</td><td className="pr-3 font-mono">{r.gstin}</td><td className="pr-3">{docName[r.doc_type] ?? r.doc_type}</td>
                <td className="pr-3">{r.n}</td><td className="pr-3">{money(r.taxable)}</td><td className="pr-3">{money(r.cgst)}</td>
                <td className="pr-3">{money(r.sgst)}</td><td className="pr-3">{money(r.igst)}</td><td className="pr-3">{money(r.cess)}</td>
                <td className="pr-3">{money(r.value)}</td><td className="pr-3">{money(r.discount)}</td><td className="pr-3">{money(r.shipping)}</td>
                <td className="pr-3">{money(r.tcs)}</td><td className="pr-3">{money(r.tds)}</td>
                <td className="pr-3">{money(r.r_taxable)} / {money(r.r_tax)} / {money(r.r_value)}</td>
                <td className="pr-3">{diff(r.diff_taxable)} / {diff(r.diff_tax)} / {diff(r.diff_value)}</td>
              </tr>))}</tbody>
          </table>
          <div className="font-medium">Net: invoices less credit notes</div>
          <table className="w-full">
            {th(['Month', 'Seller GSTIN', 'Net taxable', 'CGST', 'SGST', 'IGST', 'Cess', 'Net value', `TCS report / at ${data.rates.tcs}%`, `TDS report / at ${data.rates.tds}%`])}
            <tbody>{data.net.map((r: any) => (
              <tr key={`${r.month}${r.gstin}`} className="border-t border-border tabular-nums">
                <td className="py-1.5 pr-3">{r.month}</td><td className="pr-3 font-mono">{r.gstin}</td><td className="pr-3">{money(r.taxable)}</td>
                <td className="pr-3">{money(r.cgst)}</td><td className="pr-3">{money(r.sgst)}</td><td className="pr-3">{money(r.igst)}</td>
                <td className="pr-3">{money(r.cess)}</td><td className="pr-3">{money(r.value)}</td>
                <td className="pr-3">{money(r.tcs)} / {money(r.tcs_rate)}</td><td className="pr-3">{money(r.tds)} / {money(r.tds_rate)}</td>
              </tr>))}</tbody>
          </table>
          <div className="flex items-center gap-2">
            {([['rate', 'By GST rate'], ['hsn', 'By HSN (GSTR-1 Table 12)'], ['state', 'By ship-to state']] as const).map(([k, l]) =>
              <Button key={k} size="sm" variant={view === k ? 'default' : 'outline'} onClick={() => setView(k)}>{l}</Button>)}
          </div>
          {view === 'rate' && <table className="w-full">{th(['Month', 'Seller GSTIN', 'GST rate', 'Document', 'Taxable', 'CGST', 'SGST', 'IGST'])}
            <tbody>{data.by_rate.map((r: any) => <tr key={`${r.month}${r.gstin}${r.rate}${r.doc_type}`} className="border-t border-border tabular-nums">
              <td className="py-1 pr-3">{r.month}</td><td className="pr-3 font-mono">{r.gstin}</td><td className="pr-3">{r.rate}%</td><td className="pr-3">{docName[r.doc_type]}</td>
              <td className="pr-3">{money(r.taxable)}</td><td className="pr-3">{money(r.cgst)}</td><td className="pr-3">{money(r.sgst)}</td><td className="pr-3">{money(r.igst)}</td></tr>)}</tbody></table>}
          {view === 'hsn' && <table className="w-full">{th(['Seller GSTIN', 'HSN', 'GST rate', 'Quantity (net)', 'Taxable (net)', 'CGST', 'SGST', 'IGST'])}
            <tbody>{data.by_hsn.map((r: any) => <tr key={`${r.gstin}${r.hsn}${r.rate}`} className="border-t border-border tabular-nums">
              <td className="py-1 pr-3 font-mono">{r.gstin}</td><td className="pr-3 font-mono">{r.hsn}</td><td className="pr-3">{r.rate}%</td><td className="pr-3">{r.qty}</td>
              <td className="pr-3">{money(r.taxable)}</td><td className="pr-3">{money(r.cgst)}</td><td className="pr-3">{money(r.sgst)}</td><td className="pr-3">{money(r.igst)}</td></tr>)}</tbody></table>}
          {view === 'state' && <table className="w-full">{th(['Seller GSTIN', 'Place of supply', 'Documents', 'Taxable (net)', 'CGST', 'SGST', 'IGST'])}
            <tbody>{data.by_state.map((r: any) => <tr key={`${r.gstin}${r.state}`} className="border-t border-border tabular-nums">
              <td className="py-1 pr-3 font-mono">{r.gstin}</td><td className="pr-3">{r.state}</td><td className="pr-3">{r.n}</td>
              <td className="pr-3">{money(r.taxable)}</td><td className="pr-3">{money(r.cgst)}</td><td className="pr-3">{money(r.sgst)}</td><td className="pr-3">{money(r.igst)}</td></tr>)}</tbody></table>}
          {data.warnings.length > 0 && <div><div className="mb-1 font-medium">Warnings from the file and your settings</div>
            <ul className="space-y-0.5">{data.warnings.map((w: any) => <li key={w.text}><AlertTriangle className="mr-1 inline h-3 w-3 text-warning" />{w.text} <span className="text-muted-foreground">({w.count})</span></li>)}</ul></div>}
          <p className="text-muted-foreground">Nothing here comes from {bk}. "Report" is the file's own figures; the others are what will be posted: each line's taxable value at its GST rate (the product master's where set), CGST + SGST when the ship-to state is the seller's state, IGST otherwise. The differences should be 0. Discount and shipping are shown as the report gives them (the taxable value already includes them). Download Excel for every line ({data.lines} lines). Then press Compare (step 2) at the top.</p>
        </>}
      </CardContent>}
    </Card>
  )
}

function DryRun({ bid, compared }: { bid: number; compared: boolean }) {
  const bk = useBooks()
  const [open, setOpen] = useState(false)
  const { data } = useQuery<any>({ queryKey: ['sales-dry-run', bid], queryFn: () => api(`/api/sales-batches/${bid}/dry-run`), enabled: open && compared })
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between">
        <CardTitle className="text-base">Step 2 · Compared with {bk}: what will be posted</CardTitle>
        {compared ? <Button size="sm" variant="outline" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</Button>
          : <span className="text-xs text-muted-foreground">Press "Compare" at the top once the file check is right. Nothing can be approved or posted before it.</span>}
      </CardHeader>
      {open && compared && <CardContent className="space-y-3 overflow-x-auto text-xs">
        {!data ? <p className="text-muted-foreground">Working it out…</p> : <>
          {data.stopped?.length > 0 && <div className="rounded-md border border-danger px-3 py-2 text-sm text-danger">
            <div className="font-medium">Nothing in this upload is posted until this is fixed:</div>
            {data.stopped.map((t: string) => <div key={t}>{t}</div>)}</div>}
          <table className="w-full">
            <thead className="text-left text-muted-foreground"><tr>
              {['Month', 'Seller GSTIN', 'Invoices to post', 'Credit notes to post', 'Already in Zoho', 'Held', 'Left out', 'In transit', 'Report net', 'Difference', `TCS report / at ${data.rates.tcs}%`, `TDS report / at ${data.rates.tds}%`].map((h) =>
                <th key={h} className="py-1 pr-3 font-medium">{h}</th>)}</tr></thead>
            <tbody>{data.rows.map((r: any) => (
              <tr key={`${r.month}${r.gstin}`} className="border-t border-border tabular-nums">
                <td className="py-1.5 pr-3">{r.month}</td><td className="pr-3 font-mono">{r.gstin}</td>
                <td className="pr-3">{r.inv_n} · {money(r.inv)}</td><td className="pr-3">{r.cn_n} · {money(r.cn)}</td>
                <td className="pr-3">{r.in_zoho_n} · {money(r.in_zoho)}</td><td className="pr-3">{r.held_n} · {money(r.held)}</td>
                <td className="pr-3">{r.out_n} · {money(r.out)}</td><td className="pr-3">{r.pending_n}</td>
                <td className="pr-3">{money(r.report)}</td>
                <td className={cn('pr-3', Number(r.difference) !== 0 && 'text-danger')}>{money(r.difference)}</td>
                <td className="pr-3">{money(r.tcs)} / {money(r.tcs_rate)}</td><td className="pr-3">{money(r.tds)} / {money(r.tds_rate)}</td>
              </tr>))}</tbody>
          </table>
          {data.warnings.length > 0 && <div><div className="mb-1 font-medium">Warnings</div>
            <ul className="space-y-0.5">{data.warnings.map((w: any) => <li key={w.text}><AlertTriangle className="mr-1 inline h-3 w-3 text-warning" />{w.text} <span className="text-muted-foreground">({w.count})</span></li>)}</ul></div>}
          {data.pending_open > 0 && <p className="text-muted-foreground">{data.pending_open} order(s) still in transit from this and earlier uploads: they are checked again when the next report comes in.</p>}
          <p className="text-muted-foreground">Report net = invoices less credit notes in the report; Difference = what isn't to post, in Zoho, held or left out (should be 0). Nothing is posted until you press Post in the Post to Zoho tab.</p>
        </>}
      </CardContent>}
    </Card>
  )
}
