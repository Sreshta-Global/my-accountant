import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowRightLeft, Check, ChevronLeft, ChevronRight, Download, Plus, RotateCcw, SkipForward, Trash2 } from 'lucide-react'
import { type ReactNode, useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import { DeleteBatch } from './BillsList'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { BillLineT, BillReviewT, BillT, LedgerT, VendorT } from '@/lib/types'
import { cn, fmtDateTime, money } from '@/lib/utils'
import { Stat } from './Review'
import { PostToZoho } from '@/components/Zoho'
import { CompanyGstin } from '@/components/CompanyGstin'
import { TallyPost } from '@/components/TallyPost'
import { DocFrame, LayoutSwitch, useDocLayout } from '@/components/DocView'

type Tab = 'review' | 'done' | 'zoho' | 'export' | 'tally'

export function BillsReviewPage() {
  const { id } = useParams()
  const qc = useQueryClient()
  const { can } = useAuth()
  const nav = useNavigate()
  const [tab, setTab] = useState<Tab>('review')
  const [sel, setSel] = useState<number | null>(null)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const { data, isLoading } = useQuery<BillReviewT>({
    queryKey: ['bill-review', id],
    queryFn: () => api(`/api/bill-batches/${id}/review`),
    refetchInterval: (q) => (q.state.data?.batch.status === 'running' ? 1000 : false),
  })
  const bulk = useMutation({
    mutationFn: () => api<any>(`/api/bill-batches/${id}/approve-ready`, { body: {} }),
    onSuccess: (r) => { setMsg(`Approved ${r.approved}. ${r.need_fixing ? `${r.need_fixing} still need fixing.` : ''}`); qc.invalidateQueries({ queryKey: ['bill-review', id] }) },
    onError: (e: Error) => setErr(e.message),
  })

  const [delAll, setDelAll] = useState(false)
  const skippedIds = useMemo(() => data?.bills.filter((b) => b.status === 'skipped').map((b) => b.id) ?? [], [data])
  const skipped = skippedIds.length
  const delSkipped = useMutation({
    mutationFn: () => api<any>(`/api/bill-batches/${id}/delete`, { body: { ids: skippedIds } }),
    onSuccess: (r) => { setDelAll(false); setMsg(`Deleted ${r.deleted} skipped bill${r.deleted === 1 ? '' : 's'}.`); qc.invalidateQueries({ queryKey: ['bill-review', id] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const drafts = useMemo(() => data?.bills.filter((b) => b.status === 'draft') ?? [], [data])
  const done = useMemo(() => data?.bills.filter((b) => b.status !== 'draft') ?? [], [data])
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
        <div className="text-xs text-muted-foreground">Scans and photos are read with OCR, which takes a few seconds a page.</div>
      </CardContent></Card>
    )
  if (b.status === 'failed')
    return <Card className="mx-auto max-w-xl"><CardContent className="space-y-2 p-6"><div className="font-medium text-danger">Reading the bills failed</div><p className="text-sm">{b.job?.message ?? b.stats?.error}</p></CardContent></Card>

  const st = b.stats
  const tally = b.provider === 'tally'
  const ready = drafts.filter((x) => x.problems.length === 0).length
  const current = list.find((x) => x.id === sel) ?? null
  const idx = current ? list.indexOf(current) : -1
  const next = () => { if (idx >= 0 && idx < list.length - 1) setSel(list[idx + 1].id) }

  return (
    <div className="mx-auto max-w-[1500px] space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{b.name}</h1>
          <p className="text-xs text-muted-foreground">{b.org_name} · {tally
            ? 'books in Tally: with a supplier a bill goes to Tally as a purchase voucher; without one, as a payment from the bank or cash it was paid from'
            : 'with a vendor a bill goes to Zoho as a Bill; without one, as an Expense'}</p>
        </div>
        {can('bills:prepare') && <DeleteBatch b={b as any} onDone={() => nav('/bills')} />}
        {tab === 'review' && can('bills:prepare') && b.source !== 'gstr2b' && <RefreshVendors bid={id!} tally={tally} onMsg={(m) => { setMsg(m); setErr('') }} onErr={setErr} />}
        {tab === 'review' && can('bills:approve') && (
          <Button size="sm" disabled={!ready || bulk.isPending} onClick={() => bulk.mutate()}><Check className="h-4 w-4" /> Approve {ready} ready</Button>
        )}
        {tab === 'done' && can('bills:prepare') && skipped > 0 && (delAll ? (
          <span className="flex items-center gap-1 text-xs">Delete the {skipped} skipped bill{skipped === 1 ? '' : 's'} and their files?
            <Button size="sm" variant="outline" onClick={() => setDelAll(false)}>Cancel</Button>
            <Button size="sm" variant="danger" disabled={delSkipped.isPending} onClick={() => delSkipped.mutate()}>Yes, delete</Button></span>
        ) : <Button size="sm" variant="outline" onClick={() => setDelAll(true)}><Trash2 className="h-4 w-4" /> Delete {skipped} skipped</Button>)}
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <Stat label="Bills" value={st.bills ?? 0} sub={money(st.total)} />
        {b.source === 'gstr2b'
          ? <Stat label={tally ? 'Already in Tally' : 'Already in Zoho'} value={st.in_zoho ?? 0} sub={tally ? "set aside, found in Tally's purchases" : "set aside, found in Zoho's bills"} />
          : <Stat label="Read well" value={st.read_good ?? 0} sub={`${st.read_partial ?? 0} partly · ${st.unread ?? 0} to type`} tone="high" />}
        <Stat label="To review" value={st.draft ?? 0} sub={`${ready} ready to approve`} tone="medium" />
        <Stat label="Approved" value={st.approved ?? 0} />
        <Stat label="Possible duplicates" value={st.duplicates ?? 0} tone={st.duplicates ? 'low' : undefined} />
        {tally
          ? <Stat label="In Tally" value={st.posted ?? 0} sub="posted or imported" />
          : <Stat label="In Zoho" value={(st.posted ?? 0) + (st.exported ?? 0)} sub={`${st.posted ?? 0} posted · ${st.exported ?? 0} on sheets`} />}
      </div>
      <CompanyGstin orgId={b.org_id} />
      {b.source === 'gstr2b' && <TwoBNote stats={st} />}
      {tab === 'review' && <MissingVendors bid={id!} tally={tally} onMsg={(m) => { setMsg(m); setErr('') }} onErr={setErr} />}
      {err && <div className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{err}</div>}
      {msg && <div className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm">{msg}</div>}
      <Tabs<Tab> value={tab} onChange={(t) => { setTab(t); setMsg(''); setErr('') }} items={[
        { value: 'review', label: 'To review', count: drafts.length },
        { value: 'done', label: 'Approved / skipped', count: done.length },
        ...(tally
          ? [{ value: 'tally' as Tab, label: 'Post to Tally' }]
          : [{ value: 'zoho' as Tab, label: 'Post to Zoho' }, { value: 'export' as Tab, label: 'Zoho sheets and files' }]),
      ]} />
      {tab === 'tally' ? (
        <TallyPost bid={id!} orgId={b.org_id} canPost={can('bills:post')} canPrepare={can('bills:prepare')}
          onPosted={() => qc.invalidateQueries({ queryKey: ['bill-review', id] })} />
      ) : tab === 'zoho' ? (
        <PostToZoho previewUrl={`/api/bill-batches/${id}/zoho-preview`} postUrl={`/api/bill-batches/${id}/zoho-post`} queryKey={['bill-zoho', id]}
          canPost={can('bills:post')} onPosted={() => qc.invalidateQueries({ queryKey: ['bill-review', id] })}
          reopen={can('bills:approve') ? async (it) => { await api(`/api/bills/${it.entity_id}/reopen`, { body: {} }); setMsg(`${it.label}: back to review. Fix it in To review, approve, and post again.`) } : undefined}
          intro={b.source === 'gstr2b'
            ? "Approved invoices from the GSTR-2B are created in Zoho as Bills (without a vendor, as Expenses). There is no file to attach. Reverse charge invoices are marked as reverse charge. GST is taken from the org's taxes in Zoho."
            : "Approved bills with a vendor are created in Zoho as Bills; those without a vendor as Expenses. The bill's file is attached to each. GST is taken from the org's taxes in Zoho."} />
      ) : tab === 'export' ? <ExportTab bid={id!} /> : (
        <div className="grid gap-4 lg:grid-cols-[260px_1fr]">
          <BillList bills={list} sel={sel} onSel={setSel} data={data} />
          {current ? (
            <BillPane key={`${current.id}-${current.status}`} bill={current} data={data} bid={id!} onDone={(m) => { setMsg(m); setErr(''); next() }} onErr={setErr}
              nav={{ prev: idx > 0 ? () => setSel(list[idx - 1].id) : undefined, next: idx < list.length - 1 ? next : undefined, pos: `${idx + 1} of ${list.length}` }} />
          ) : <p className="text-sm text-muted-foreground">{tab === 'review' ? 'Nothing left to review.' : 'Nothing approved or skipped yet.'}</p>}
        </div>
      )}
    </div>
  )
}

const quality = (b: BillT) =>
  b.read_quality === 'good' ? <Badge tone="high">read</Badge> : b.read_quality === 'partial' ? <Badge tone="medium">partly read</Badge> : <Badge tone="low">type in</Badge>

function BillList({ bills, sel, onSel, data }: { bills: BillT[]; sel: number | null; onSel: (id: number) => void; data: BillReviewT }) {
  const vendors = useMemo(() => Object.fromEntries(data.vendors.map((v) => [v.id, v.name])), [data.vendors])
  return (
    <Card className="max-h-[78vh] overflow-y-auto">
      {bills.map((b) => (
        <button key={b.id} onClick={() => onSel(b.id)}
          className={cn('block w-full cursor-pointer border-b border-border px-3 py-2 text-left last:border-0 hover:bg-muted/50', sel === b.id && 'bg-primary/5')}>
          <div className="flex items-center gap-1.5">
            <span className="min-w-0 flex-1 truncate text-sm font-medium">{(b.vendor_id && vendors[b.vendor_id]) || b.supplier_name || b.filename}</span>
            <span className="text-xs tabular-nums">{b.total ? money(b.total) : '—'}</span>
          </div>
          <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted-foreground">
            <span className="min-w-0 flex-1 truncate">{b.bill_no ?? b.filename}</span>
            {b.status === 'draft' ? (b.problems.length ? <Badge tone="medium">{b.problems.length} to fix</Badge> : <Badge tone="high">ready</Badge>)
              : <Badge tone={b.status === 'skipped' ? 'neutral' : 'high'}>{b.status === 'posted' ? (data.batch.provider === 'tally' ? 'in Tally' : 'in Zoho') : b.status}</Badge>}
            {b.duplicate_of && b.status === 'draft' && <Badge tone="low">duplicate?</Badge>}
            {b.company_check && b.status === 'draft' && <Badge tone="low">{b.company_check.own_invoice ? 'own sales invoice?' : 'other company?'}</Badge>}
          </div>
        </button>
      ))}
    </Card>
  )
}

// ---- one bill: file on the left, mapping on the right ---------------------------------
function Preview({ bill, tall }: { bill: BillT; tall?: boolean }) {
  return bill.source === 'gstr2b' ? <TwoBDetails bill={bill} /> : <FilePreview bill={bill} tall={tall} />
}

function TwoBDetails({ bill }: { bill: BillT }) {
  const ex = bill.extracted ?? {}
  const z = ex.in_zoho
  const yesNo = (v: any) => (v == null || v === '' ? '—' : /^(y|yes)$/i.test(String(v)) ? 'Yes' : /^(n|no)$/i.test(String(v)) ? 'No' : String(v))
  const row = (k: string, v: any) => <div className="flex gap-2 border-b border-border py-1 last:border-0"><span className="w-40 shrink-0 text-muted-foreground">{k}</span><span className="min-w-0 flex-1">{v ?? '—'}</span></div>
  return (
    <Card className="flex min-h-[60vh] flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs">
        <span className="min-w-0 flex-1 truncate font-medium">From GSTR-2B{ex.period ? ` · period ${ex.period}` : ''}</span>
        <Badge tone="info">GSTR-2B</Badge>
      </div>
      <div className="space-y-3 p-3 text-xs">
        {z && <div className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2">{z.where ?? 'Zoho'} already has this invoice: bill {z.bill_number} from {z.vendor ?? 'the vendor'}, dated {z.date}. It was set aside; bring it back only if it's a different invoice.</div>}
        <div>
          {row('Supplier', <>{bill.supplier_name}{bill.vendor_gstin && <> · <span className="font-mono">{bill.vendor_gstin}</span></>}</>)}
          {row('Invoice', `${bill.bill_no ?? ''}${bill.bill_date ? ` · ${bill.bill_date}` : ''}`)}
          {row('Invoice value', ex.invoice_value != null ? money(ex.invoice_value) : '—')}
          {row('Place of supply', ex.place_of_supply)}
          {row('Reverse charge', ex.reverse_charge ? 'Yes: you pay the GST' : 'No')}
          {row('ITC available', yesNo(ex.itc_available))}
          {row('Sheet', ex.sheet)}
        </div>
        <table className="w-full text-right tabular-nums">
          <thead className="text-muted-foreground"><tr><th className="text-left font-normal">Rate</th><th className="font-normal">Taxable</th><th className="font-normal">IGST</th><th className="font-normal">CGST</th><th className="font-normal">SGST</th><th className="font-normal">Cess</th></tr></thead>
          <tbody>
            {(ex.rates ?? []).map((r: any, i: number) => (
              <tr key={i} className="border-t border-border"><td className="text-left">{r.rate ?? '?'}%</td><td>{money(r.taxable)}</td><td>{money(r.igst)}</td><td>{money(r.cgst)}</td><td>{money(r.sgst)}</td><td>{money(r.cess)}</td></tr>
            ))}
            <tr className="border-t border-border font-medium"><td className="text-left">Total</td><td>{money(ex.taxable)}</td><td>{money(ex.igst)}</td><td>{money(ex.cgst)}</td><td>{money(ex.sgst)}</td><td>{money(ex.cess)}</td></tr>
          </tbody>
        </table>
      </div>
    </Card>
  )
}

type MissingT = { key: string; gstin: string | null; name: string | null; state: string | null; gst_treatment: string; treatment_label: string; bill_ids: number[]; total: number }
type VendorResultT = { gstin: string | null; name: string; result: string; message: string | null; vendor_id?: number; bills?: number }

function useCreateVendors(bid: string) {
  const qc = useQueryClient()
  return async (vendors: { gstin: string | null; name: string; bill_ids: number[] }[]) => {
    try {
      return await api<{ results: VendorResultT[]; created: number; found: number; queued?: number }>(`/api/bill-batches/${bid}/create-vendors`, { body: { vendors } })
    } finally {
      const again = () => { qc.invalidateQueries({ queryKey: ['bill-review', bid] }); qc.invalidateQueries({ queryKey: ['missing-vendors', bid] }) }
      again()
      ;[8000, 20000, 45000].forEach((ms) => setTimeout(again, ms)) // a supplier sent to Tally is created when the connector next calls
    }
  }
}

function MissingVendors({ bid, tally, onMsg, onErr }: { bid: string; tally: boolean; onMsg: (m: string) => void; onErr: (m: string) => void }) {
  const { can } = useAuth()
  const { data } = useQuery<{ vendors: MissingT[]; linked: boolean; writes?: boolean | null; company?: string | null }>({ queryKey: ['missing-vendors', bid], queryFn: () => api(`/api/bill-batches/${bid}/missing-vendors`) })
  const createVendors = useCreateVendors(bid)
  const [open, setOpen] = useState(false)
  const [names, setNames] = useState<Record<string, string>>({})
  const [picked, setPicked] = useState<Record<string, boolean>>({})
  const [confirm, setConfirm] = useState(false)
  const [busy, setBusy] = useState(false)
  const [results, setResults] = useState<VendorResultT[]>([])
  const rows = data?.vendors ?? []
  if (!rows.length && !results.length) return null
  const isPicked = (m: MissingT) => picked[m.key] ?? !!m.gstin
  const chosen = rows.filter(isPicked)
  async function go() {
    setBusy(true)
    try {
      const r = await createVendors(chosen.map((m) => ({ gstin: m.gstin, name: (names[m.key] ?? m.name ?? '').trim(), bill_ids: m.bill_ids })))
      setResults(r.results)
      onMsg(tally
        ? `${r.queued ?? 0} supplier${r.queued === 1 ? '' : 's'} sent to Tally${r.found ? `, ${r.found} already there and picked` : ''}. Each is picked on its bills once Tally creates it, usually within a minute.`
        : `${r.created} vendor${r.created === 1 ? '' : 's'} created in Zoho${r.found ? `, ${r.found} already there and linked` : ''}.`)
      setConfirm(false)
    } catch (e: any) {
      onErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  const gst = rows.filter((m) => m.gstin).length
  return (
    <div className="rounded-md border border-warning/40 bg-warning/5 px-3 py-2 text-xs">
      <div className="flex flex-wrap items-center gap-2">
        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
        <span className="flex-1">{rows.length ? `${rows.length} supplier${rows.length === 1 ? ' is' : 's are'} not in your ${tally ? 'Tally supplier ledgers' : 'Zoho vendor list'} (${gst} with a GSTIN).` : 'Vendors created.'}</span>
        {rows.length > 0 && can('bills:post') && data?.linked && data?.writes !== false && <Button size="sm" variant="outline" onClick={() => setOpen(!open)}>{open ? 'Hide' : tally ? 'Create in Tally…' : 'Create in Zoho…'}</Button>}
        {rows.length > 0 && !data?.linked && <span className="text-muted-foreground">{tally ? 'Link this company to its Tally company (Connect › Tally) to create them.' : 'Link this org to Zoho (Connect › Zoho) to create them.'}</span>}
        {rows.length > 0 && tally && data?.linked && data?.writes === false && <span className="text-muted-foreground">The Tally connector is read only: create these ledgers in Tally under Sundry Creditors and press Sync from Tally, or switch on posting by running install.cmd again (answer Y).</span>}
      </div>
      {results.length > 0 && <ul className="mt-1 space-y-0.5">{results.map((r, i) => <li key={i} className={r.result === 'created' || r.result === 'found' ? '' : 'text-danger'}>• {r.name || r.gstin}: {r.message}</li>)}</ul>}
      {open && rows.length > 0 && (
        <div className="mt-2 space-y-2">
          <table className="w-full">
            <thead className="text-left text-muted-foreground"><tr><th className="w-6"></th><th className="font-normal">{tally ? 'Ledger name in Tally' : 'Name in Zoho'}</th><th className="font-normal">GSTIN</th><th className="font-normal">GST treatment</th><th className="font-normal">State</th><th className="text-right font-normal">Bills</th></tr></thead>
            <tbody>
              {rows.map((m) => (
                <tr key={m.key} className="border-t border-border">
                  <td><input type="checkbox" aria-label={`Create ${m.name}`} checked={isPicked(m)} onChange={(e) => setPicked({ ...picked, [m.key]: e.target.checked })} /></td>
                  <td className="py-1 pr-2"><Input className="h-7 text-xs" value={names[m.key] ?? m.name ?? ''} aria-label="Vendor name" onChange={(e) => setNames({ ...names, [m.key]: e.target.value })} /></td>
                  <td className="font-mono">{m.gstin ?? '—'}</td>
                  <td>{tally ? (m.gstin ? 'Regular' : 'Unregistered') : m.treatment_label}</td>
                  <td>{m.state ?? '—'}</td>
                  <td className="text-right tabular-nums">{m.bill_ids.length} · {money(m.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-muted-foreground">Suppliers without a GSTIN are left unticked: tick one only if it should be a vendor (created as unregistered, so its bills carry no GST). Otherwise post those bills as expenses.</p>
          {confirm ? (
            <span className="flex items-center gap-1">{tally
              ? `This creates ${chosen.length} ledger${chosen.length === 1 ? '' : 's'} under Sundry Creditors in Tally company ${data?.company ?? ''}, with GSTIN and state. A supplier already read from Tally is picked instead.`
              : `This creates ${chosen.length} vendor${chosen.length === 1 ? '' : 's'} in Zoho Books. Zoho's list is checked first, so a vendor already there is linked instead.`}
              <Button size="sm" variant="outline" disabled={busy} onClick={() => setConfirm(false)}>Cancel</Button>
              <Button size="sm" disabled={busy} onClick={go}>{busy ? 'Creating…' : 'Yes, create'}</Button></span>
          ) : <Button size="sm" disabled={!chosen.length} onClick={() => setConfirm(true)}>Create {chosen.length} {tally ? `supplier${chosen.length === 1 ? '' : 's'} in Tally` : `vendor${chosen.length === 1 ? '' : 's'} in Zoho`}</Button>}
        </div>
      )}
    </div>
  )
}

function RefreshVendors({ bid, tally, onMsg, onErr }: { bid: string; tally: boolean; onMsg: (m: string) => void; onErr: (m: string) => void }) {
  const qc = useQueryClient()
  const m = useMutation({
    mutationFn: () => api<{ sync: { added: number; vendors: number }; picked: number }>(`/api/bill-batches/${bid}/refresh-vendors`, { body: {} }),
    onSuccess: (r) => {
      onMsg(tally ? 'Reading the suppliers from Tally. New ones are picked on the bills within a minute, while Tally is open.'
        : `Zoho has ${r.sync.vendors} vendors (${r.sync.added} new). ${r.picked ? `Picked on ${r.picked} bill${r.picked === 1 ? '' : 's'}.` : 'No bill needed a new one.'}`)
      const again = () => { qc.invalidateQueries({ queryKey: ['bill-review', bid] }); qc.invalidateQueries({ queryKey: ['missing-vendors', bid] }) }
      again()
      if (tally) [10000, 30000, 60000].forEach((ms) => setTimeout(again, ms))
    },
    onError: (e: Error) => onErr(e.message),
  })
  return <Button size="sm" variant="outline" disabled={m.isPending} title={tally ? 'For supplier ledgers you created directly in Tally' : 'For vendors you created directly in Zoho'} onClick={() => m.mutate()}>
    <RotateCcw className="h-4 w-4" /> {m.isPending ? (tally ? 'Asking Tally…' : 'Reading Zoho…') : tally ? 'Refresh suppliers from Tally' : 'Refresh vendors from Zoho'}</Button>
}

function NewVendor({ bill, bid, tally, onMade, onErr }: { bill: BillT; bid: string; tally: boolean; onMade: (id: number, m: string) => void; onErr: (m: string) => void }) {
  const createVendors = useCreateVendors(bid)
  const [open, setOpen] = useState(false)
  const [name, setName] = useState(bill.supplier_name ?? '')
  const [busy, setBusy] = useState(false)
  const [sent, setSent] = useState('')
  if (sent) return <p className="mt-1 text-xs text-success">{sent}</p>
  if (!open) return <button className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setOpen(true)}>{tally ? 'Create this supplier in Tally…' : 'Create this vendor in Zoho…'}</button>
  async function go() {
    setBusy(true)
    try {
      const r = await createVendors([{ gstin: bill.vendor_gstin, name: name.trim(), bill_ids: [bill.id] }])
      const x = r.results[0]
      if (x?.vendor_id && (x.result === 'created' || x.result === 'found')) onMade(x.vendor_id, `${x.name || x.gstin}: ${x.message}`)
      else if (x?.result === 'queued') onErr('')
      else onErr(x?.message ?? 'Not created')
      if (x?.result === 'queued') setSent(x.message ?? 'Sent to Tally')
      setOpen(false)
    } catch (e: any) {
      onErr(e.message)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="mt-1 space-y-1 rounded-md border border-border p-2 text-xs">
      <div className="flex items-center gap-2"><Label>{tally ? 'Ledger name in Tally' : 'Name in Zoho'}</Label><Input className="h-7 flex-1 text-xs" value={name} aria-label="New vendor name" onChange={(e) => setName(e.target.value)} /></div>
      <div className="text-muted-foreground">{bill.vendor_gstin ? <>GSTIN <span className="font-mono">{bill.vendor_gstin}</span> · Registered business</> : 'No GSTIN: created as an unregistered business, so the bill carries no GST'}</div>
      <div className="flex items-center gap-1">{tally ? 'Create it in Tally under Sundry Creditors?' : 'Create it in Zoho Books?'}
        <Button size="sm" variant="outline" disabled={busy} onClick={() => setOpen(false)}>Cancel</Button>
        <Button size="sm" disabled={busy || !name.trim()} onClick={go}>{busy ? 'Creating…' : 'Yes, create'}</Button></div>
    </div>
  )
}

function TwoBNote({ stats }: { stats: Record<string, any> }) {
  const [open, setOpen] = useState(false)
  const notes: any[] = stats.credit_debit_notes ?? []
  return (
    <div className="rounded-md border border-border bg-muted/30 px-3 py-2 text-xs">
      <div>From GSTR-2B{stats.file ? ` (${stats.file})` : ''}. {stats.zoho_check ?? ''}{stats.in_zoho ? `: ${stats.in_zoho} already there, set aside under Approved / skipped.` : '.'}</div>
      {notes.length > 0 && (
        <div className="mt-1">
          {stats.notes_count ?? notes.length} credit/debit note{(stats.notes_count ?? notes.length) === 1 ? '' : 's'} in the 2B are listed here and not posted (Vendor Credits come later).
          <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</button>
          {open && (
            <table className="mt-1 w-full tabular-nums">
              <tbody>{notes.map((n, i) => (
                <tr key={i} className="border-t border-border"><td className="py-0.5">{n.type}</td><td>{n.no}</td><td>{n.date}</td><td>{n.party}</td><td className="font-mono">{n.gstin}</td><td className="text-right">{money(n.total)}</td></tr>
              ))}</tbody>
            </table>
          )}
        </div>
      )}
    </div>
  )
}

function FilePreview({ bill, tall }: { bill: BillT; tall?: boolean }) {
  const [url, setUrl] = useState<string | null>(null)
  const [kind, setKind] = useState('')
  const [text, setText] = useState('')
  useEffect(() => {
    let u: string | null = null
    api<Blob>(`/api/bills/${bill.id}/file`).then(async (blob) => {
      u = URL.createObjectURL(blob)
      setKind(blob.type)
      if (blob.type.startsWith('text/')) setText(await blob.text())
      setUrl(u)
    }).catch(() => setUrl(null))
    return () => { if (u) URL.revokeObjectURL(u) }
  }, [bill.id])
  return (
    <Card className="flex min-h-[60vh] flex-col overflow-hidden">
      <div className="flex items-center gap-2 border-b border-border px-3 py-2 text-xs">
        <span className="min-w-0 flex-1 truncate font-medium">{bill.filename}</span>
        {quality(bill)}
        <span className="text-muted-foreground">{bill.read_method === 'ocr' ? 'OCR' : bill.read_method === 'text' ? 'PDF text' : bill.read_method === 'sheet' ? 'sheet' : 'not read'}</span>
      </div>
      <div className="flex-1 bg-muted/30">
        <DocFrame url={url} kind={kind} text={text} title="Bill" tall={tall} empty={<p className="p-4 text-sm text-muted-foreground">Excel bill: open it from the zip after export, or check the details read on the right.</p>} />
      </div>
    </Card>
  )
}

function VendorPicker({ vendors, value, onChange }: { vendors: VendorT[]; value: number | null; onChange: (v: number | null) => void }) {
  const [q, setQ] = useState('')
  const shown = useMemo(() => {
    const s = q.trim().toLowerCase()
    return vendors.filter((v) => (v.is_active || v.id === value) && (!s || v.name.toLowerCase().includes(s) || (v.gstin ?? '').toLowerCase().includes(s) || v.id === value))
  }, [vendors, q, value])
  return (
    <div className="space-y-1">
      <Input className="h-8 text-xs" placeholder="Search vendor name or GSTIN…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search vendors" />
      <Select className="h-8 text-xs" value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} aria-label="Vendor">
        <option value="">No vendor: post as an expense</option>
        {shown.map((v) => <option key={v.id} value={v.id}>{v.name}{v.gstin ? ` · ${v.gstin}` : ''}</option>)}
      </Select>
    </div>
  )
}

function AccountSelect({ accounts, value, onChange, empty = 'Pick from the Chart of Accounts…', warn = true }: {
  accounts: LedgerT[]; value: number | null; onChange: (v: number | null) => void; empty?: string; warn?: boolean
}) {
  const groups = useMemo(() => {
    const g: Record<string, LedgerT[]> = {}
    accounts.filter((a) => a.is_active || a.id === value).forEach((a) => { (g[a.account_type ?? 'Other'] ??= []).push(a) })
    const first = (t: string) => (/expense|cost of goods/i.test(t) ? 0 : /asset/i.test(t) ? 1 : 2)
    return Object.entries(g).sort(([a], [b]) => first(a) - first(b) || a.localeCompare(b))
  }, [accounts, value])
  return (
    <Select className={cn('h-8 text-xs', !value && warn && 'border-warning')} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} aria-label="Account">
      <option value="">{empty}</option>
      {groups.map(([t, as]) => <optgroup key={t} label={t}>{as.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>)}
    </Select>
  )
}

const r2 = (n: number) => Math.round(n * 100) / 100

function OnBill({ children }: { children: ReactNode }) {
  return <p className="mt-0.5 text-[11px] text-muted-foreground">on the bill: {children}</p>
}

function CompanyCheck({ bill, busy, onMove, onKeep, onSkip }: {
  bill: BillT; busy: boolean; onMove: (orgId: number, name: string) => void; onKeep: () => void; onSkip: () => void
}) {
  const cc = bill.company_check!
  const [to, setTo] = useState<number | ''>(cc.move_to[0]?.match ? cc.move_to[0].org_id : '')
  const [ask, setAsk] = useState<'' | 'move' | 'keep'>('')
  const dest = cc.move_to.find((o) => o.org_id === to)
  return (
    <div className="space-y-2 rounded-md border border-warning/50 bg-warning/10 px-3 py-2 text-xs">
      <div className="flex items-start gap-1.5 font-medium"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
        {cc.own_invoice
          ? <span>This looks like this company's own sales invoice{cc.own_gstin && <> (its GSTIN <span className="font-mono">{cc.own_gstin}</span> is the seller's)</>}{cc.buyer_gstin && <>, made out to GSTIN <span className="font-mono">{cc.buyer_gstin}</span></>}. A sales invoice belongs under Sales, not Bills. Skip it, or keep it only if it really is a bill to this company.</span>
          : cc.buyer_gstin
          ? <span>This bill is made out to GSTIN <span className="font-mono">{cc.buyer_gstin}</span>{cc.client_name ? ` (${cc.client_name})` : ', which is not one of your companies'}, not to this company{cc.own_gstin && <> (GSTIN <span className="font-mono">{cc.own_gstin}</span>)</>}. Where does it belong?</span>
          : <span>This bill names {cc.client_name}, and not this company. Where does it belong?</span>}
      </div>
      {ask === 'move' && dest ? (
        <div className="flex flex-wrap items-center gap-2">
          <span>Move it to {dest.name}{dest.client_name ? ` (${dest.client_name})` : ''}? Its vendor, accounts and TDS are picked again from that company's lists.</span>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsk('')}>Cancel</Button>
          <Button size="sm" disabled={busy} onClick={() => onMove(dest.org_id, dest.name)}>Yes, move it</Button>
        </div>
      ) : ask === 'keep' ? (
        <div className="flex flex-wrap items-center gap-2">
          <span>Keep it here, as this company's bill?</span>
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsk('')}>Cancel</Button>
          <Button size="sm" disabled={busy} onClick={onKeep}>Yes, keep it here</Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          {cc.own_invoice ? null : cc.move_to.length > 0 ? <>
            <Select className="h-8 min-w-0 flex-1 text-xs" value={to} aria-label="Move to company" onChange={(e) => setTo(e.target.value ? Number(e.target.value) : '')}>
              <option value="">Move to which company…</option>
              {cc.move_to.map((o) => <option key={o.org_id} value={o.org_id}>{o.name}{o.client_name && o.client_name !== o.name ? ` (${o.client_name})` : ''}{o.match ? ' (this GSTIN)' : ''}</option>)}
            </Select>
            <Button size="sm" variant="outline" disabled={busy || !to} onClick={() => setAsk('move')}><ArrowRightLeft className="h-4 w-4" /> Move</Button>
          </> : <span className="text-muted-foreground">No other company you can prepare bills for.</span>}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsk('keep')}>Keep here</Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={onSkip}><SkipForward className="h-4 w-4" /> Skip</Button>
        </div>
      )}
    </div>
  )
}

function BillPane({ bill, data, bid, onDone, onErr, nav }: {
  bill: BillT; data: BillReviewT; bid: string; onDone: (m: string) => void; onErr: (m: string) => void
  nav: { prev?: () => void; next?: () => void; pos: string }
}) {
  const { can } = useAuth()
  const [layout, setLayout] = useDocLayout()
  const qc = useQueryClient()
  const tallyOrg = data.batch.provider === 'tally'
  const editable = bill.status === 'draft' && can('bills:prepare')
  const [f, setF] = useState({
    vendor_id: bill.vendor_id, account_id: bill.account_id, paid_through_id: bill.paid_through_id, bill_no: bill.bill_no ?? '',
    bill_date: bill.bill_date ?? '', due_date: bill.due_date ?? '', inter_state: bill.inter_state,
    lines: (bill.lines.length ? bill.lines : [{ taxable: '', rate: null }]) as BillLineT[], cess: bill.cess, adjustment: bill.adjustment,
    total: bill.total ?? '', notes: bill.notes ?? '', duplicate_ok: bill.duplicate_ok, tds_tax_id: bill.tds_tax_id,
    reference_no: bill.reference_no ?? '', location_id: bill.location_id ?? '', reverse_charge: bill.reverse_charge,
    disc_pct: !!bill.discount_percent, discount: bill.discount_percent ?? (Number(bill.discount) ? bill.discount : ''),
    discount_before_tax: bill.discount_before_tax,
  })
  const [busy, setBusy] = useState(false)
  const [note, setNote] = useState('')
  const set = (p: Partial<typeof f>) => setF((prev) => ({ ...prev, ...p }))
  // A vendor created in Zoho (from the banner, or found by Refresh vendors) is set on the bill by the server:
  // take it into the open form when the form has no vendor yet, with the account and TDS that came with it.
  useEffect(() => {
    if (!bill.vendor_id) return
    setF((prev) => prev.vendor_id ? prev : {
      ...prev, vendor_id: bill.vendor_id, paid_through_id: null,
      account_id: prev.account_id ?? bill.account_id, tds_tax_id: prev.tds_tax_id ?? bill.tds_tax_id,
    })
  }, [bill.vendor_id, bill.account_id, bill.tds_tax_id])
  // the bill's figures as Zoho works them out (the server's amounts() does the same)
  const nets = f.lines.map((l) => ({ n: (Number(l.taxable) || 0) - (Number(l.discount) || 0), r: Number(l.rate) || 0 }))
  const subTotal = r2(nets.reduce((s, x) => s + x.n, 0))
  const lineDisc = r2(f.lines.reduce((s, l) => s + (Number(l.discount) || 0), 0))
  const discOf = (base: number) => (f.disc_pct ? r2(base * (Number(f.discount) || 0) / 100) : Number(f.discount) || 0)
  const preDisc = f.discount_before_tax ? discOf(subTotal) : 0
  let left = preDisc, taxable = 0, tax = 0
  nets.forEach((x, k) => {
    const share = k === nets.length - 1 ? left : subTotal ? r2(preDisc * x.n / subTotal) : 0
    left = r2(left - share)
    taxable = r2(taxable + x.n - share)
    tax = r2(tax + r2((x.n - share) * x.r / 100))
  })
  const postDisc = f.discount_before_tax ? 0 : discOf(subTotal + tax)
  const billDisc = r2(preDisc + postDisc)
  const rcm = f.reverse_charge
  const sum = r2(taxable + (rcm ? 0 : tax) + (Number(f.cess) || 0) + (Number(f.adjustment) || 0) - postDisc)
  const diff = r2((Number(f.total) || 0) - sum)
  const both = billDisc > 0 && lineDisc > 0
  const sv = bill.suggestion?.vendor, sa = bill.suggestion?.account, st = bill.suggestion?.tds
  const lineSug = bill.suggestion?.lines ?? []
  const many = f.lines.length > 1
  const tdsT = data.tds_taxes.find((t) => t.id === f.tds_tax_id)
  const tdsAmt = tdsT ? r2(taxable * Number(tdsT.rate) / 100) : 0
  const setLine = (i: number, p: Partial<BillLineT>) => set({ lines: f.lines.map((x, j) => {
    if (j !== i) return x
    const n = { ...x, ...p }
    if (('qty' in p || 'unit_rate' in p) && Number(n.qty) > 0 && Number(n.unit_rate) > 0) n.taxable = String(r2(Number(n.qty) * Number(n.unit_rate)))
    return n
  }) })
  const vendorName = (id?: number | null) => data.vendors.find((v) => v.id === id)?.name
  const accName = (id?: number | null) => data.accounts.find((a) => a.id === id)?.name
  const ex = bill.extracted ?? {}

  async function save(then?: 'approve') {
    setBusy(true)
    try {
      const body = { ...f, bill_no: f.bill_no || null, bill_date: f.bill_date || null, due_date: f.due_date || null, total: f.total || null,
        paid_through_id: f.vendor_id ? null : f.paid_through_id, tds_tax_id: f.vendor_id ? f.tds_tax_id : null,
        lines: f.lines.filter((l) => l.taxable !== '').map((l) => ({ ...l, qty: l.qty || null, unit_rate: l.unit_rate || null, discount: l.discount || null })),
        reference_no: f.reference_no || null, location_id: f.location_id || null, reverse_charge: f.reverse_charge,
        discount: f.disc_pct ? '0' : (f.discount || '0'), discount_percent: f.disc_pct ? (f.discount || null) : null,
        discount_before_tax: f.discount_before_tax, disc_pct: undefined }
      const saved = await api<BillT>(`/api/bills/${bill.id}`, { method: 'PUT', body })
      if (then === 'approve') {
        await api(`/api/bills/${bill.id}/approve`, { body: {} })
        onDone(`Approved ${saved.bill_no ?? bill.filename} as a ${saved.target === 'bill' ? 'bill' : 'expense'}.`)
      } else onDone(saved.problems.length ? `Saved. Still to fix: ${saved.problems.join('; ')}` : 'Saved. Ready to approve.')
      qc.invalidateQueries({ queryKey: ['bill-review', bid] })
    } catch (e: any) {
      onErr(e.message)
      qc.invalidateQueries({ queryKey: ['bill-review', bid] })
    } finally {
      setBusy(false)
    }
  }
  const [confirmDel, setConfirmDel] = useState(false)
  async function remove() {
    setBusy(true)
    try {
      await api(`/api/bills/${bill.id}`, { method: 'DELETE' })
      onDone(`Deleted ${bill.filename}.`)
      qc.invalidateQueries({ queryKey: ['bill-review', bid] })
    } catch (e: any) {
      onErr(e.message)
      setBusy(false)
    }
  }
  const delBtn = can('bills:prepare') && (bill.status === 'draft' || bill.status === 'skipped') && (confirmDel ? (
    <span className="ml-auto flex items-center gap-1 text-xs">{bill.source === 'gstr2b' ? 'Delete this bill?' : 'Delete this bill and its file?'}
      <Button size="sm" variant="outline" disabled={busy} onClick={() => setConfirmDel(false)}>Cancel</Button>
      <Button size="sm" variant="danger" disabled={busy} onClick={remove}>Yes, delete</Button></span>
  ) : <Button size="sm" variant="ghost" className="ml-auto text-danger" disabled={busy} onClick={() => setConfirmDel(true)}><Trash2 className="h-4 w-4" /> Delete</Button>)
  async function act(path: string, m: string, body: object = {}) {
    setBusy(true)
    try {
      await api(`/api/bills/${bill.id}/${path}`, { body })
      onDone(m)
      qc.invalidateQueries({ queryKey: ['bill-review', bid] })
    } catch (e: any) {
      onErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className={cn('grid gap-4', layout === 'wide' ? 'xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : layout === 'side' ? 'xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]' : '')}>
      <div className={cn('flex justify-end', layout !== 'below' && 'xl:col-span-2')}><LayoutSwitch value={layout} onChange={setLayout} /></div>
      <div className={cn('min-w-0', layout === 'below' && 'order-last')}><Preview bill={bill} tall={layout === 'below'} /></div>
      <Card>
        <CardHeader>
          <div className="flex w-full items-center gap-2">
            <CardTitle>{f.vendor_id ? 'Bill' : 'Expense'}</CardTitle>
            <span className="text-xs text-muted-foreground">{tallyOrg ? (f.vendor_id ? 'Tally › purchase voucher' : 'Tally › payment voucher') : f.vendor_id ? 'Zoho › Purchases › Bills' : 'Zoho › Purchases › Expenses'}</span>
            <span className="ml-auto flex items-center gap-1 text-xs text-muted-foreground">
              <button aria-label="Previous bill" disabled={!nav.prev} onClick={nav.prev} className="cursor-pointer rounded p-1 hover:bg-muted disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
              {nav.pos}
              <button aria-label="Next bill" disabled={!nav.next} onClick={nav.next} className="cursor-pointer rounded p-1 hover:bg-muted disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
            </span>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          {bill.company_check && editable && <CompanyCheck bill={bill} busy={busy}
            onMove={(org, name) => act('move', `Moved ${bill.bill_no ?? bill.filename} to ${name}. It is in that company's “Moved from …” batch for review.`, { org_id: org })}
            onKeep={() => act('keep-here', 'Kept here as this company\'s bill.')} onSkip={() => act('skip', 'Skipped.')} />}
          <fieldset disabled={!editable || busy} className="space-y-3">
            <div className="rounded-md bg-muted/50 px-3 py-2 text-xs">
              <div>{bill.source === 'gstr2b' ? 'In the 2B' : 'On the bill'}: <span className="font-medium">{bill.supplier_name ?? 'name not read'}</span>{bill.vendor_gstin && <> · GSTIN <span className="font-mono">{bill.vendor_gstin}</span></>}</div>
              {(ex.hsn?.length ?? 0) > 0 && <div className="mt-0.5 text-muted-foreground">HSN/SAC: <span className="font-mono">{ex.hsn.join(', ')}</span></div>}
              {bill.warnings.map((w, i) => <div key={i} className="mt-0.5 flex items-start gap-1 text-[oklch(0.45_0.1_70)]"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />{w}</div>)}
            </div>
            <div>
              <Label hint={tallyOrg ? 'from your Tally supplier ledgers' : 'from your Zoho vendor list'}>Vendor</Label>
              <VendorPicker vendors={data.vendors} value={f.vendor_id} onChange={(v) => set({ vendor_id: v })} />
              {sv && <p className="mt-1 text-xs text-muted-foreground">Suggested: {vendorName(sv.id)} ({sv.score}) · {sv.reason}
                {f.vendor_id !== sv.id && editable && <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => set({ vendor_id: sv.id })}>use</button>}</p>}
              {!sv && bill.vendor_gstin && !f.vendor_id && <p className="mt-1 text-xs text-muted-foreground">GSTIN {bill.vendor_gstin} is not in your vendor list. Create it in {tallyOrg ? 'Tally' : 'Zoho'} below, or post it as an expense.</p>}
              {!f.vendor_id && editable && can('bills:post') && (bill.vendor_gstin || bill.supplier_name) && !data.vendors.some((v) => v.is_active && v.gstin && v.gstin === bill.vendor_gstin) &&
                <NewVendor bill={bill} bid={bid} tally={tallyOrg} onMade={(vid, m) => { set({ vendor_id: vid, paid_through_id: null }); onErr(''); setNote(m) }} onErr={onErr} />}
              {note && <p className="mt-1 text-xs text-success">{note}</p>}
            </div>
            {!f.vendor_id && (
              <div>
                <Label hint="required for an expense">Paid Through</Label>
                <Select className={cn('h-8 text-xs', !f.paid_through_id && 'border-warning')} value={f.paid_through_id ?? ''} aria-label="Paid Through"
                  onChange={(e) => set({ paid_through_id: e.target.value ? Number(e.target.value) : null })}>
                  <option value="">Which account paid it?</option>
                  {data.paid_through.filter((d) => d.is_active || d.id === f.paid_through_id).map((d) => <option key={d.id} value={d.id}>{d.name}{d.account_type ? ` (${d.account_type})` : ''}</option>)}
                </Select>
              </div>
            )}
            <div>
              <Label hint={many ? 'for lines without their own account' : 'from the Chart of Accounts'}>{f.vendor_id ? 'Account' : 'Expense account'}</Label>
              <AccountSelect accounts={data.accounts} value={f.account_id} onChange={(v) => set({ account_id: v })} />
              {sa && <p className="mt-1 text-xs text-muted-foreground">Suggested: {accName(sa.id)} ({sa.score}) · {sa.reason}
                {f.account_id !== sa.id && editable && <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => set({ account_id: sa.id })}>use</button>}</p>}
            </div>
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <div><Label>{f.vendor_id ? 'Bill number' : 'Reference'}</Label><Input className="h-8 text-xs" value={f.bill_no} onChange={(e) => set({ bill_no: e.target.value })} aria-label="Bill number" /></div>
              {f.vendor_id ? <div><Label hint="optional">Order number</Label><Input className="h-8 text-xs" value={f.reference_no} onChange={(e) => set({ reference_no: e.target.value })} aria-label="Order number" /></div> : <div />}
              <div><Label>Bill date</Label><Input className="h-8 text-xs" type="date" value={f.bill_date} onChange={(e) => set({ bill_date: e.target.value })} aria-label="Bill date" /></div>
              <div><Label>Due date</Label><Input className="h-8 text-xs" type="date" value={f.due_date} onChange={(e) => set({ due_date: e.target.value })} aria-label="Due date" /></div>
            </div>
            {data.locations.length > 0 && (
              <div>
                <Label hint="Zoho location">Branch</Label>
                <Select className="h-8 text-xs" value={f.location_id} aria-label="Branch" onChange={(e) => set({ location_id: e.target.value })}>
                  <option value="">Zoho's default (head office)</option>
                  {data.locations.map((l) => <option key={l.id} value={l.id}>{l.name}{l.gstin ? ` · ${l.gstin}` : ''}</option>)}
                </Select>
              </div>
            )}
            <div>
              <div className="mb-1 flex items-center gap-3">
                <Label>Item lines</Label>
                <label className="ml-auto flex items-center gap-1.5 text-xs" title="Tick when you pay the GST to the government (e.g. GTA freight, rent from an unregistered landlord)">
                  <input type="checkbox" checked={f.reverse_charge} onChange={(e) => set({ reverse_charge: e.target.checked })} /> Reverse charge</label>
                <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={f.inter_state} onChange={(e) => set({ inter_state: e.target.checked })} /> Inter-state (IGST)</label>
              </div>
              {ex.reverse_charge != null && bill.source !== 'gstr2b' && <OnBill>reverse charge {ex.reverse_charge ? 'Yes' : 'No'}{!!ex.reverse_charge !== f.reverse_charge && ' (differs from the tick)'}</OnBill>}
              {f.lines.map((l, i) => {
                const ls = lineSug[i]
                return (
                  <div key={i} className="mb-2 space-y-1.5 rounded-md border border-border p-2">
                    <div className="flex items-center gap-2">
                      <Input className="h-8 flex-1 text-xs" placeholder="Description" value={l.description ?? ''} aria-label="Description"
                        onChange={(e) => setLine(i, { description: e.target.value })} />
                      <Input className="h-8 w-24 font-mono text-xs" placeholder="HSN/SAC" value={l.hsn ?? ''} aria-label="HSN/SAC"
                        onChange={(e) => setLine(i, { hsn: e.target.value.replace(/[^0-9]/g, '') })} />
                      {f.lines.length > 1 && <button aria-label="Remove line" className="cursor-pointer text-muted-foreground hover:text-danger" onClick={() => set({ lines: f.lines.filter((_, j) => j !== i) })}><Trash2 className="h-3.5 w-3.5" /></button>}
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <Input className="h-8 w-14 shrink-0 px-2 text-right text-xs tabular-nums" inputMode="decimal" placeholder="Qty" value={l.qty ?? ''} aria-label="Quantity"
                        onChange={(e) => setLine(i, { qty: e.target.value })} />
                      <span className="text-xs text-muted-foreground">×</span>
                      <Input className="h-8 w-20 shrink-0 px-2 text-right text-xs tabular-nums" inputMode="decimal" placeholder="Rate" value={l.unit_rate ?? ''} aria-label="Unit rate"
                        onChange={(e) => setLine(i, { unit_rate: e.target.value })} />
                      <span className="text-xs text-muted-foreground">=</span>
                      <Input className="h-8 w-24 shrink-0 px-2 text-right text-xs tabular-nums" inputMode="decimal" placeholder="Taxable" value={l.taxable} aria-label="Taxable value"
                        onChange={(e) => setLine(i, { taxable: e.target.value })} />
                      <Select className={cn('h-8 w-24 shrink-0 text-xs', l.rate === null && 'border-warning')} value={l.rate ?? ''} aria-label="GST rate"
                        onChange={(e) => setLine(i, { rate: e.target.value || null })}>
                        <option value="">Rate…</option>
                        {data.rates.map((r) => <option key={r} value={r}>{r}% {f.inter_state ? 'IGST' : 'GST'}</option>)}
                      </Select>
                      <span className="ml-auto whitespace-nowrap text-right text-xs tabular-nums text-muted-foreground">{rcm ? 'RCM ' : '+ '}{money(r2(((Number(l.taxable) || 0) - (Number(l.discount) || 0)) * (Number(l.rate) || 0) / 100))}</span>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-xs text-muted-foreground">Discount ₹</span>
                      <Input className="h-8 w-20 shrink-0 px-2 text-right text-xs tabular-nums" inputMode="decimal" placeholder="0" value={l.discount ?? ''} aria-label="Line discount"
                        onChange={(e) => setLine(i, { discount: e.target.value })} />
                      {f.vendor_id && <Select className={cn('h-8 w-auto shrink-0 text-xs', l.itc && l.itc !== 'eligible' && 'border-warning')} value={l.itc ?? 'eligible'} aria-label="ITC eligibility"
                        onChange={(e) => setLine(i, { itc: e.target.value as BillLineT['itc'] })}>
                        <option value="eligible">ITC eligible</option>
                        <option value="ineligible_section17">ITC ineligible: section 17(5)</option>
                        <option value="ineligible_others">ITC ineligible: others</option>
                      </Select>}
                    </div>
                    {many && <>
                      <AccountSelect accounts={data.accounts} value={l.account_id ?? null} onChange={(v) => setLine(i, { account_id: v })}
                        empty={f.account_id ? `Same as the bill: ${accName(f.account_id)}` : 'Pick the account…'} warn={!f.account_id} />
                      {ls && <p className="text-xs text-muted-foreground">Suggested: {accName(ls.id)} ({ls.score}) · {ls.reason}
                        {l.account_id !== ls.id && editable && <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => setLine(i, { account_id: ls.id })}>use</button>}</p>}
                    </>}
                  </div>
                )
              })}
              <button className="flex cursor-pointer items-center gap-1 text-xs text-primary hover:underline" onClick={() => set({ lines: [...f.lines, { taxable: '', rate: f.lines[f.lines.length - 1]?.rate ?? null }] })}><Plus className="h-3 w-3" /> Add a line</button>
            </div>
            <div className="space-y-2 rounded-md border border-border p-2">
              <div className="flex items-center justify-between text-xs"><span className="text-muted-foreground">Sub total{lineDisc ? ` (after line discounts of ${money(lineDisc)})` : ''}</span><span className="tabular-nums">{money(subTotal)}</span></div>
              <div>
                <div className="flex flex-wrap items-center gap-1.5">
                  <Label>Discount</Label>
                  <Input className="h-8 w-24 px-2 text-right text-xs tabular-nums" inputMode="decimal" placeholder="0" value={f.discount} aria-label="Bill discount"
                    onChange={(e) => set({ discount: e.target.value })} />
                  <Select className="h-8 w-16 text-xs" value={f.disc_pct ? 'pct' : 'amt'} aria-label="Discount in" onChange={(e) => set({ disc_pct: e.target.value === 'pct' })}>
                    <option value="amt">₹</option><option value="pct">%</option>
                  </Select>
                  <Select className="h-8 w-auto text-xs" value={f.discount_before_tax ? 'before' : 'after'} aria-label="Discount before or after tax"
                    onChange={(e) => set({ discount_before_tax: e.target.value === 'before' })}>
                    <option value="before">before tax (lowers the GST)</option><option value="after">after tax</option>
                  </Select>
                  <span className="ml-auto text-xs tabular-nums">{billDisc ? `− ${money(billDisc)}` : ''}</span>
                </div>
                {ex.discount && <OnBill>discount {money(ex.discount)}{ex.discount_percent ? ` (${ex.discount_percent}%)` : ''}{ex.discount_after_tax ? ', after tax' : ''}</OnBill>}
                {both && <p className="mt-1 text-xs text-danger">Zoho takes either a discount on the whole bill or on the lines, not both: keep one.</p>}
              </div>
              {f.vendor_id && (
                <div>
                  <Label hint="as set up in Zoho">TDS</Label>
                  {data.tds_taxes.length === 0 ? <p className="text-xs text-muted-foreground">No TDS rates from Zoho yet. If TDS is on in Zoho, run Sync from Zoho to bring them in.</p> : <>
                    <Select className="h-8 text-xs" value={f.tds_tax_id ?? ''} aria-label="TDS" onChange={(e) => set({ tds_tax_id: e.target.value ? Number(e.target.value) : null })}>
                      <option value="">No TDS</option>
                      {data.tds_taxes.filter((t) => t.is_active || t.id === f.tds_tax_id).map((t) => <option key={t.id} value={t.id}>{t.name} ({t.rate}%)</option>)}
                    </Select>
                    {tdsT && <p className="mt-1 text-xs tabular-nums">TDS {tdsT.rate}% on {money(taxable)} = {money(tdsAmt)} · payable to the vendor {money(r2((Number(f.total) || 0) - tdsAmt))}</p>}
                    {ex.tds && <OnBill>TDS {money(ex.tds)}{ex.tds_rate ? ` (${ex.tds_rate}%)` : ''}
                      {tdsT ? (Math.abs(Number(ex.tds) - tdsAmt) > 1 ? <span className="text-danger"> · differs from the {money(tdsAmt)} worked out here</span> : ' · matches') : <span className="text-[oklch(0.45_0.1_70)]"> · no TDS picked</span>}</OnBill>}
                    {st && <p className="mt-1 text-xs text-muted-foreground">Suggested: {data.tds_taxes.find((t) => t.id === st.id)?.name} ({st.score}) · {st.reason}
                      {f.tds_tax_id !== st.id && editable && <button className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => set({ tds_tax_id: st.id })}>use</button>}</p>}
                  </>}
                </div>
              )}
              <div className="grid grid-cols-3 gap-2">
                <div><Label>Cess</Label><Input className="h-8 text-right text-xs tabular-nums" value={f.cess} onChange={(e) => set({ cess: e.target.value })} aria-label="Cess" />
                  {ex.cess && <OnBill>{money(ex.cess)}</OnBill>}</div>
                <div><Label hint={ex.tcs ? 'incl. TCS' : undefined}>Round off</Label><Input className="h-8 text-right text-xs tabular-nums" value={f.adjustment} onChange={(e) => set({ adjustment: e.target.value })} aria-label="Round off" />
                  {(ex.round_off || ex.tcs) && <OnBill>{ex.round_off ? `round off ${ex.round_off}` : ''}{ex.round_off && ex.tcs ? ' · ' : ''}{ex.tcs ? `TCS ${money(ex.tcs)}` : ''}</OnBill>}</div>
                <div><Label>Bill total</Label><Input className="h-8 text-right text-xs font-medium tabular-nums" value={f.total} onChange={(e) => set({ total: e.target.value })} aria-label="Bill total" />
                  {ex.total && bill.source !== 'gstr2b' && <OnBill>{money(ex.total)}</OnBill>}</div>
              </div>
            </div>
            {!f.total || !taxable ? <div className="rounded-md bg-muted/60 px-3 py-1.5 text-xs text-muted-foreground">Type the taxable value, rate and bill total from the bill; the check appears here.</div> :
            <div className={cn('rounded-md px-3 py-1.5 text-xs tabular-nums', Math.abs(diff) <= 1 ? 'bg-success/10' : 'bg-danger/10 text-danger')}>
              Taxable {money(taxable)}{preDisc ? ` (after discount ${money(preDisc)})` : ''} {rcm ? `(GST ${money(tax)} under reverse charge, paid by you)` : `+ GST ${money(tax)}`}{Number(f.cess) ? ` + cess ${money(f.cess)}` : ''}{Number(f.adjustment) ? ` + round off ${f.adjustment}` : ''}{postDisc ? ` − discount ${money(postDisc)}` : ''} = {money(sum)}
              {Math.abs(diff) <= 1 ? ' · matches the bill total' : ` · differs from the bill total by ${money(diff)}`}
              {bill.gst_cost && <span className="text-muted-foreground"> · not GST-registered, so the GST goes to Zoho as part of each line's cost</span>}
              {(Number(ex.cgst) > 0 || Number(ex.igst) > 0) && <span className="text-muted-foreground"> · {bill.source === 'gstr2b' ? 'in the 2B' : 'on the bill'}: {Number(ex.igst) > 0 ? `IGST ${money(ex.igst)}` : `CGST ${money(ex.cgst)} + SGST ${money(ex.sgst)}`}</span>}
            </div>}
            {bill.duplicate_of && (
              <label className="flex items-start gap-2 rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-xs">
                <input type="checkbox" checked={f.duplicate_ok} onChange={(e) => set({ duplicate_ok: e.target.checked })} />
                <span>Same file or same supplier and bill number as another bill already entered. Tick only if this is a different bill, or skip it.</span>
              </label>
            )}
            <div><Label>Notes</Label><Input className="h-8 text-xs" value={f.notes} onChange={(e) => set({ notes: e.target.value })} aria-label="Notes" /></div>
          </fieldset>
          {bill.status === 'draft' && bill.problems.length > 0 && (
            <ul className="space-y-0.5 text-xs text-danger">{bill.problems.map((p) => <li key={p}>• {p}</li>)}</ul>
          )}
          <div className="flex flex-wrap gap-2 pt-1">
            {bill.status === 'draft' ? (
              <>
                {can('bills:approve') && <Button size="sm" disabled={busy} onClick={() => save('approve')}><Check className="h-4 w-4" /> Save and approve</Button>}
                {can('bills:prepare') && <Button size="sm" variant="outline" disabled={busy} onClick={() => save()}>Save</Button>}
                {can('bills:prepare') && <Button size="sm" variant="ghost" disabled={busy} onClick={() => act('skip', 'Skipped.')}><SkipForward className="h-4 w-4" /> Skip</Button>}
                {delBtn}
              </>
            ) : (
              <>
                <Badge tone={bill.status === 'skipped' ? 'neutral' : 'high'}>{bill.status === 'posted' ? (tallyOrg ? 'in Tally' : 'in Zoho') : bill.status}{bill.exported ? ' to a Zoho sheet' : ''}</Badge>
                {!bill.exported && bill.status !== 'posted' && can('bills:approve') && <Button size="sm" variant="outline" disabled={busy} onClick={() => act('reopen', 'Back to review.')}><RotateCcw className="h-4 w-4" /> Back to review</Button>}
                {delBtn}
              </>
            )}
          </div>
        </CardContent>
      </Card>
    </div>
  )
}

// ---- export --------------------------------------------------------------------------
const WHERE: Record<string, string> = {
  bills: 'Zoho Books › Purchases › Bills › Import',
  expenses: 'Zoho Books › Purchases › Expenses › Import',
  files: 'Attach each file to its entry in Zoho (done automatically once Zoho is connected)',
}

function ExportTab({ bid }: { bid: string }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: prev } = useQuery<any>({ queryKey: ['bill-export', bid], queryFn: () => api(`/api/bill-batches/${bid}/export-preview`) })
  const { data: hist = [] } = useQuery<any[]>({ queryKey: ['bill-exports', bid], queryFn: () => api(`/api/bill-batches/${bid}/exports`) })
  const gen = useMutation({
    mutationFn: ({ kind, format }: { kind: string; format: string }) => api(`/api/bill-batches/${bid}/export`, { body: { kind, format } }),
    onSuccess: async (r: any, v) => {
      setMsg(`Created for ${r.count} bill${r.count === 1 ? '' : 's'}, ${money(r.total)}.`)
      ;['bill-export', 'bill-exports', 'bill-review'].forEach((k) => qc.invalidateQueries({ queryKey: [k, bid] }))
      await download(`/api/bill-exports/${r.id}/download`, `zoho_${v.kind}_${bid}_${r.id}.${v.kind === 'files' ? 'zip' : v.format}`)
    },
    onError: (e: Error) => setMsg(e.message),
  })
  if (!prev) return <p className="text-sm text-muted-foreground">Loading…</p>
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">Only approved bills go out, and each goes once. Import the Bills and Expenses sheets in Zoho, then attach the files from the zip (its index lists which file goes with which entry).</p>
      {msg && <p className="text-sm">{msg}</p>}
      <div className="grid gap-3 md:grid-cols-3">
        {Object.entries<any>(prev.sheets).map(([k, sh]) => (
          <Card key={k}>
            <CardHeader><div><CardTitle>{sh.title}</CardTitle><p className="mt-0.5 text-xs text-muted-foreground">{WHERE[k]}</p></div></CardHeader>
            <CardContent className="space-y-2">
              <div className="text-sm"><span className="font-semibold tabular-nums">{sh.count}</span> ready · {money(sh.total)}</div>
              {can('bills:post') ? (
                <div className="flex gap-2">
                  {k === 'files'
                    ? <Button size="sm" disabled={!sh.count || gen.isPending} onClick={() => gen.mutate({ kind: k, format: 'zip' })}><Download className="h-3.5 w-3.5" /> Zip of files</Button>
                    : <>
                      <Button size="sm" disabled={!sh.count || gen.isPending} onClick={() => gen.mutate({ kind: k, format: 'xlsx' })}><Download className="h-3.5 w-3.5" /> Excel</Button>
                      <Button size="sm" variant="outline" disabled={!sh.count || gen.isPending} onClick={() => gen.mutate({ kind: k, format: 'csv' })}>CSV</Button>
                    </>}
                </div>
              ) : <p className="text-xs text-muted-foreground">You need the post permission to create these.</p>}
            </CardContent>
          </Card>
        ))}
      </div>
      {hist.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Created</CardTitle></CardHeader>
          <CardContent className="space-y-1">
            {hist.map((e) => (
              <div key={e.id} className="flex items-center gap-3 text-sm">
                <span className="w-28">{e.title}</span><span className="text-muted-foreground">{e.rows} rows · {money(e.total)} · {fmtDateTime(e.created_at)}</span>
                <button className="ml-auto cursor-pointer text-xs text-primary hover:underline" onClick={() => download(`/api/bill-exports/${e.id}/download`, `zoho_${e.kind}_${bid}_${e.id}.${e.format}`)}>Download</button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}
