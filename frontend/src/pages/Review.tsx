import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Banknote, Check, Download, FileSpreadsheet, Files, Link2, MessageSquare, RotateCcw, Search, X } from 'lucide-react'
import { useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { PostToZoho } from '@/components/Zoho'
import { FilesPanel, LockBadge, LockOffer, UploadFilled } from '@/pages/RecoFiles'
import { api, download } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import type { DepositAccountT, InvoiceT, MatchT, Rec, Review, SessionT, StatementT } from '@/lib/types'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'

type Tab = 'invoices' | 'review' | 'accepted' | 'unmatched' | 'cash' | 'excluded' | 'zoho' | 'export'

export function ReviewPage() {
  const none = useNoBooks()
  const { id } = useParams()
  const qc = useQueryClient()
  const { can } = useAuth()
  const [tab, setTab] = useState<Tab>('invoices')
  const [err, setErr] = useState('')
  const [showFiles, setShowFiles] = useState(false)
  const { data, isLoading } = useQuery<Review>({
    queryKey: ['review', id],
    queryFn: () => api(`/api/reco-sessions/${id}/review`),
    refetchInterval: (q) => (q.state.data?.session.status === 'running' ? 1000 : false),
  })
  const act = useMutation({
    mutationFn: ({ path, body }: { path: string; body?: unknown }) => api(path, { method: path.endsWith('/deposit-account') ? 'PUT' : 'POST', body: body ?? {} }),
    onSuccess: () => {
      setErr('')
      qc.invalidateQueries({ queryKey: ['review', id] })
      qc.invalidateQueries({ queryKey: ['export', id] })
    },
    onError: (e: Error) => setErr(e.message),
  })

  if (isLoading || !data) return <p className="text-sm text-muted-foreground">Loading…</p>
  const s = data.session
  if (s.status === 'running')
    return (
      <Card className="mx-auto max-w-md">
        <CardContent className="space-y-3 p-6">
          <div className="text-sm font-medium">Matching {s.name}…</div>
          <div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${s.job?.progress ?? 5}%` }} /></div>
          <div className="text-xs text-muted-foreground">{s.job?.message}</div>
        </CardContent>
      </Card>
    )
  if (s.status === 'failed')
    return (
      <div className="mx-auto max-w-5xl space-y-4">
      <Card className="mx-auto max-w-xl">
        <CardContent className="space-y-2 p-6">
          <div className="font-medium text-danger">Matching failed</div>
          <p className="text-sm">{s.job?.message ?? s.stats?.error}</p>
          <p className="text-xs text-muted-foreground">Usually the file layout does not fit the chosen profile. Check the column names, or replace the file below.</p>
        </CardContent>
      </Card>
      <FilesPanel s={s} onClose={() => {}} onSaved={() => qc.invalidateQueries({ queryKey: ['review', id] })} />
      </div>
    )

  const proposed = data.matches.filter((m) => m.status === 'proposed')
  const accepted = data.matches.filter((m) => m.status === 'accepted')
  const st = s.stats
  const run = (path: string, body?: unknown) => act.mutate({ path, body })
  const refresh = () => { qc.invalidateQueries({ queryKey: ['review', id] }); qc.invalidateQueries({ queryKey: ['export', id] }) }

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{s.name}</h1>
          <p className="text-xs text-muted-foreground">
            {s.org_name} · {s.files.left} vs {s.files.right}
            {s.files.zoho ? ` · Zoho: ${s.files.zoho}` : ''}
          </p>
          {s.statements.length > 0 ? <Statements s={s} run={run} /> : <DepositTo s={s} run={run} />}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <LockBadge lock={s.files_lock} />
          <Button variant="outline" size="sm" onClick={() => setShowFiles(!showFiles)}><Files className="h-3.5 w-3.5" /> Files</Button>
          <Button variant="outline" size="sm" onClick={() => download(`/api/reco-sessions/${id}/workbook`, `reconciliation_${id}.xlsx`)} title="Matched, to review, unmatched and invoices, one sheet each">
            <FileSpreadsheet className="h-3.5 w-3.5" /> Download Excel
          </Button>
          {can('reco:prepare') && (
            <Button variant="outline" size="sm" onClick={() => run(`/api/reco-sessions/${id}/rerun`)} title="Propose again for everything not accepted">
              <RotateCcw className="h-3.5 w-3.5" /> Re-run matching
            </Button>
          )}
        </div>
      </div>

      <div className="grid grid-cols-2 gap-3 md:grid-cols-7">
        {st.invoices != null && <Stat label="Invoices still open" value={st.invoices_open ?? 0} sub={`of ${st.invoices}`} />}
        <Stat label="High confidence" value={st.proposed?.high ?? 0} tone="high" />
        <Stat label="Medium" value={st.proposed?.medium ?? 0} tone="medium" />
        <Stat label="Low" value={st.proposed?.low ?? 0} tone="low" />
        <Stat label="Accepted" value={st.accepted ?? 0} sub={money(st.accepted_amount)} />
        <Stat label={`${s.labels.left}s unmatched`} value={st.left_unmatched ?? 0} />
        <Stat label={`${s.labels.right}s unmatched`} value={st.right_unmatched ?? 0} sub={money(st.right_unmatched_amount)} />
      </div>
      {st.load?.zoho_loaded && (
        <p className="text-xs text-muted-foreground">
          Zoho export: {st.load.zoho_invoices} invoices. {st.load.excluded_paid ?? 0} legs skipped as already paid, {st.load.renumbered ?? 0} re-numbered invoices found by customer and amount, {st.load.not_in_zoho ?? 0} not in the export.
        </p>
      )}
      {showFiles && <FilesPanel s={s} onClose={() => setShowFiles(false)} onSaved={refresh} />}
      <LockOffer s={s} onDone={refresh} />
      {err && <div className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{err}</div>}

      <Tabs<Tab>
        value={tab}
        onChange={setTab}
        items={[
          { value: 'invoices', label: 'Invoices', count: data.invoices.length },
          { value: 'review', label: 'To review', count: proposed.length },
          { value: 'accepted', label: 'Accepted', count: accepted.length },
          { value: 'unmatched', label: 'Unmatched', count: data.unmatched_left.length + data.unmatched_right.length },
          ...(data.to_record.length || data.recorded.length ? [{ value: 'cash' as Tab, label: `${s.recordable_modes.join(', ') || 'Cash'} receipts`, count: data.to_record.length }] : []),
          { value: 'excluded', label: 'Skipped', count: data.excluded_left.length },
          ...(none ? [] : [{ value: 'zoho' as Tab, label: 'Post to Zoho' }]),
          { value: 'export', label: none ? 'Receipts sheet' : 'Zoho upload sheet' },
        ]}
      />

      {tab === 'invoices' && <Invoices invoices={data.invoices} />}
      {tab === 'cash' && <CashReceipts data={data} run={run} busy={act.isPending} />}
      {tab === 'zoho' && (
        <PostToZoho previewUrl={`/api/reco-sessions/${id}/zoho-preview`} postUrl={`/api/reco-sessions/${id}/zoho-post`} queryKey={['reco-zoho', id]}
          canPost={can('reco:post')} onPosted={() => { qc.invalidateQueries({ queryKey: ['review', id] }); qc.invalidateQueries({ queryKey: ['export', id] }) }}
          intro="Accepted matches and recorded receipts are sent to Zoho Books as customer payments against their invoices, each to its own Deposit To account. Anything received over an invoice's open balance stays on the payment as the customer's advance. Open balances are read live from Zoho first, so an invoice is never paid twice. Payments posted here are left out of the upload sheet, and the other way round." />
      )}
      {tab === 'review' && <MatchList matches={proposed} labels={s.labels} sid={id!} run={run} busy={act.isPending} mode="proposed" />}
      {tab === 'accepted' && <MatchList matches={accepted} labels={s.labels} sid={id!} run={run} busy={act.isPending} mode="accepted" />}
      {tab === 'unmatched' && (
        <div className="space-y-3">
          <UploadFilled sid={s.id} onDone={refresh} />
          <Unmatched data={data} sid={id!} run={run} busy={act.isPending} />
        </div>
      )}
      {tab === 'excluded' && <RecTable recs={data.excluded_left} note="These legs were not matched because their invoice is already paid or void in Zoho. Recording them again would double count." />}
      {tab === 'export' && <ExportTab sid={id!} />}
    </div>
  )
}

function DepositTo({ s, run }: { s: SessionT; run: (p: string, b?: unknown) => void }) {
  const { can } = useAuth()
  const [edit, setEdit] = useState(false)
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', s.org_id], queryFn: () => api(`/api/admin/orgs/${s.org_id}/deposit-accounts`), enabled: edit })
  return (
    <div className="mt-1.5 flex items-center gap-2 text-sm">
      <span className="text-muted-foreground">Deposit To:</span>
      {edit ? (
        <Select className="h-8 w-56" value={s.deposit_account_id ?? ''} onChange={(e) => { run(`/api/reco-sessions/${s.id}/deposit-account`, { deposit_account_id: Number(e.target.value) }); setEdit(false) }}>
          <option value="" disabled>Choose…</option>
          {accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
      ) : (
        <Badge tone={s.deposit_to ? 'info' : 'low'}>{s.deposit_to ?? 'not set'}</Badge>
      )}
      {!edit && can('reco:approve') && <button className="text-xs text-primary hover:underline cursor-pointer" onClick={() => setEdit(true)}>change</button>}
    </div>
  )
}

export function Stat({ label, value, sub, tone }: { label: string; value: number; sub?: string; tone?: 'high' | 'medium' | 'low' }) {
  const bar = tone === 'high' ? 'bg-success' : tone === 'medium' ? 'bg-warning' : tone === 'low' ? 'bg-danger' : 'bg-primary/40'
  return (
    <Card className="relative overflow-hidden px-3 py-2.5">
      <div className={cn('absolute inset-y-0 left-0 w-1', bar)} />
      <div className="text-xs text-muted-foreground">{label}</div>
      <div className="text-lg font-semibold tabular-nums">{value}</div>
      {sub && <div className="text-xs tabular-nums text-muted-foreground">{sub}</div>}
    </Card>
  )
}

const confTone = (c: string) => (c === 'high' ? 'high' : c === 'medium' ? 'medium' : 'low') as 'high' | 'medium' | 'low'

function MatchList({ matches, labels, sid, run, busy, mode }: {
  matches: MatchT[]; labels: { left: string; right: string }; sid: string; run: (p: string, b?: unknown) => void; busy: boolean; mode: 'proposed' | 'accepted'
}) {
  const { can } = useAuth()
  const [conf, setConf] = useState<'all' | 'high' | 'medium' | 'low'>('all')
  const [q, setQ] = useState('')
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [noteFor, setNoteFor] = useState<number | null>(null)
  const [noteText, setNoteText] = useState('')

  const shown = useMemo(() => {
    const ql = q.toLowerCase()
    return matches
      .filter((m) => conf === 'all' || m.confidence === conf)
      .filter((m) => !ql || [...m.left, ...m.right].some((r) => [r.reference, r.counterparty, r.amount, r.target_reference].some((v) => v?.toLowerCase().includes(ql))))
      .sort((a, b) => (mode === 'proposed' ? b.score - a.score : 0) || a.id - b.id)
  }, [matches, conf, q, mode])
  const highCount = matches.filter((m) => m.confidence === 'high').length
  const canApprove = can('reco:approve')
  const toggle = (id: number) => setSel((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })

  return (
    <Card>
      <CardHeader className="flex-wrap">
        <div className="flex flex-wrap items-center gap-1.5">
          {(['all', 'high', 'medium', 'low'] as const).map((c) => (
            <button key={c} onClick={() => setConf(c)} className={cn('rounded-full border px-2.5 py-1 text-xs capitalize cursor-pointer', conf === c ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground hover:bg-muted')}>
              {c} {c !== 'all' && <span className="opacity-70">({matches.filter((m) => m.confidence === c).length})</span>}
            </button>
          ))}
          <div className="relative ml-1">
            <Search className="absolute left-2 top-2 h-4 w-4 text-muted-foreground" />
            <Input className="h-8 w-56 pl-7" placeholder="Invoice, name or amount" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        {mode === 'proposed' && canApprove && (
          <div className="flex gap-2">
            {sel.size > 0 && (
              <Button size="sm" variant="success" disabled={busy} onClick={() => { run(`/api/reco-sessions/${sid}/bulk-accept`, { match_ids: [...sel] }); setSel(new Set()) }}>
                <Check className="h-3.5 w-3.5" /> Accept {sel.size} selected
              </Button>
            )}
            <Button size="sm" variant="success" disabled={busy || !highCount} onClick={() => run(`/api/reco-sessions/${sid}/bulk-accept`, { min_score: 90 })}>
              <Check className="h-3.5 w-3.5" /> Accept all high confidence ({highCount})
            </Button>
          </div>
        )}
      </CardHeader>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              {mode === 'proposed' && <th className="w-8 px-3 py-2"><input type="checkbox" aria-label="Select all shown" checked={shown.length > 0 && shown.every((m) => sel.has(m.id))} onChange={(e) => setSel(e.target.checked ? new Set(shown.map((m) => m.id)) : new Set())} /></th>}
              <th className="px-3 py-2 font-medium">Score</th>
              <th className="px-3 py-2 font-medium">{labels.left}</th>
              <th className="w-4" />
              <th className="px-3 py-2 font-medium">{labels.right}</th>
              <th className="px-3 py-2 font-medium">Why</th>
              <th className="px-3 py-2 text-right font-medium">Actions</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && <tr><td colSpan={7} className="px-4 py-8 text-center text-sm text-muted-foreground">Nothing here.</td></tr>}
            {shown.map((m) => (
              <tr key={m.id} className={cn('border-t border-border align-top', sel.has(m.id) && 'bg-primary/5')}>
                {mode === 'proposed' && <td className="px-3 py-2.5"><input type="checkbox" aria-label="Select" checked={sel.has(m.id)} onChange={() => toggle(m.id)} /></td>}
                <td className="px-3 py-2.5"><Badge tone={confTone(m.confidence)}>{m.score}</Badge></td>
                <td className="px-3 py-2.5">{m.left.map((r) => <LegLine key={r.id} r={r} />)}</td>
                <td className="pt-3 text-muted-foreground"><ArrowRight className="h-3.5 w-3.5" /></td>
                <td className="px-3 py-2.5">{m.right.map((r) => <ReceiptLine key={r.id} r={r} />)}</td>
                <td className="max-w-xs px-3 py-2.5 text-xs text-muted-foreground">
                  {m.kind !== 'one_to_one' && <Badge tone="info" className="mr-1 capitalize">{m.kind}</Badge>}
                  {m.reason}
                  {Number(m.difference) !== 0 && <div className="mt-0.5 font-medium text-danger">Difference {money(m.difference)}</div>}
                  {m.note && <div className="mt-1 flex gap-1 text-foreground"><MessageSquare className="mt-0.5 h-3 w-3 shrink-0" />{m.note}</div>}
                  {noteFor === m.id && (
                    <div className="mt-2 flex gap-1">
                      <Input className="h-7 text-xs" value={noteText} onChange={(e) => setNoteText(e.target.value)} autoFocus />
                      <Button size="sm" onClick={() => { run(`/api/matches/${m.id}/note`, { note: noteText }); setNoteFor(null) }}>Save</Button>
                    </div>
                  )}
                </td>
                <td className="whitespace-nowrap px-3 py-2.5 text-right">
                  {m.exported ? (
                    <Badge tone="info">Exported</Badge>
                  ) : (
                    <div className="flex justify-end gap-1">
                      {mode === 'proposed' && canApprove && (
                        <Button size="sm" variant="success" disabled={busy} onClick={() => run(`/api/matches/${m.id}/accept`)} title="Accept"><Check className="h-3.5 w-3.5" /></Button>
                      )}
                      {can('reco:prepare') && (
                        <Button size="sm" variant="outline" disabled={busy} onClick={() => { setNoteFor(noteFor === m.id ? null : m.id); setNoteText(m.note ?? '') }} title="Add a note"><MessageSquare className="h-3.5 w-3.5" /></Button>
                      )}
                      {(mode === 'proposed' ? can('reco:prepare') : canApprove) && (
                        <Button size="sm" variant="danger" disabled={busy} onClick={() => run(`/api/matches/${m.id}/reject`)} title={mode === 'proposed' ? 'Reject: lines go back to Unmatched' : 'Undo acceptance'}>
                          {mode === 'proposed' ? <X className="h-3.5 w-3.5" /> : <RotateCcw className="h-3.5 w-3.5" />}
                        </Button>
                      )}
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function LegLine({ r }: { r: Rec }) {
  return (
    <div className="mb-1 last:mb-0">
      <div className="flex items-baseline gap-2">
        <span className="font-medium tabular-nums">{money(r.amount)}</span>
        <span className="text-xs text-muted-foreground">{fmtDate(r.date)} · {r.mode}</span>
      </div>
      <div className="text-xs">
        {r.reference}
        {r.target_reference && r.target_reference !== r.reference && <span className="ml-1 text-primary">→ Zoho {r.target_reference}</span>}
        {r.payment_ref && <span className="ml-1 text-muted-foreground">· ref {r.payment_ref}</span>}
        <span className="text-muted-foreground"> · {r.counterparty}</span>
      </div>
    </div>
  )
}

function ReceiptLine({ r }: { r: Rec }) {
  return (
    <div className="mb-1 last:mb-0">
      <div className="flex items-baseline gap-2">
        <span className="font-medium tabular-nums">{money(r.amount)}</span>
        <span className="text-xs text-muted-foreground">{fmtDate(r.date)}</span>
      </div>
      <div className="text-xs text-muted-foreground">{r.counterparty}{r.reference ? ` · ${r.reference}` : ''}</div>
    </div>
  )
}

function Unmatched({ data, sid, run, busy }: { data: Review; sid: string; run: (p: string, b?: unknown) => void; busy: boolean }) {
  const { can } = useAuth()
  const [selL, setSelL] = useState<Set<number>>(new Set())
  const [selR, setSelR] = useState<Set<number>>(new Set())
  const [q, setQ] = useState('')
  const filt = (rs: Rec[]) => rs.filter((r) => !q || [r.reference, r.counterparty, r.amount].some((v) => v?.toLowerCase().includes(q.toLowerCase())))
  const sum = (rs: Rec[], sel: Set<number>) => rs.filter((r) => sel.has(r.id)).reduce((a, r) => a + Number(r.amount), 0)
  const sl = sum(data.unmatched_left, selL)
  const sr = sum(data.unmatched_right, selR)
  const tog = (set: Set<number>, fn: (s: Set<number>) => void, id: number) => { const n = new Set(set); if (n.has(id)) n.delete(id); else n.add(id); fn(n) }
  const canPair = can('reco:approve')

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative">
          <Search className="absolute left-2 top-2.5 h-4 w-4 text-muted-foreground" />
          <Input className="w-64 pl-7" placeholder="Search both sides" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <p className="text-xs text-muted-foreground">Tick lines on both sides to pair them by hand. One leg with several receipts makes a split; several legs with one receipt makes a combined payment.</p>
      </div>
      <div className="grid gap-3 lg:grid-cols-2">
        <PickList title={`${data.session.labels.left}s`} recs={filt(data.unmatched_left)} sel={selL} onToggle={(id) => tog(selL, setSelL, id)} leg />
        <PickList title={`${data.session.labels.right}s`} recs={filt(data.unmatched_right)} sel={selR} onToggle={(id) => tog(selR, setSelR, id)} />
      </div>
      {(selL.size > 0 || selR.size > 0) && (
        <div className="sticky bottom-3 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-card px-4 py-3 shadow-lg">
          <span className="text-sm">{selL.size} legs {money(sl)} · {selR.size} receipts {money(sr)}</span>
          <span className={cn('text-sm font-medium', sr - sl === 0 ? 'text-success' : 'text-danger')}>Difference {money(sr - sl)}</span>
          <div className="ml-auto flex gap-2">
            <Button variant="ghost" size="sm" onClick={() => { setSelL(new Set()); setSelR(new Set()) }}>Clear</Button>
            {canPair && (
              <Button size="sm" disabled={busy || !selL.size || !selR.size} onClick={() => { run(`/api/reco-sessions/${sid}/manual-match`, { left_ids: [...selL], right_ids: [...selR], accept: true }); setSelL(new Set()); setSelR(new Set()) }}>
                <Link2 className="h-3.5 w-3.5" /> Pair and accept
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function PickList({ title, recs, sel, onToggle, leg }: { title: string; recs: Rec[]; sel: Set<number>; onToggle: (id: number) => void; leg?: boolean }) {
  return (
    <Card>
      <CardHeader><CardTitle>{title} <span className="font-normal text-muted-foreground">({recs.length})</span></CardTitle></CardHeader>
      <div className="max-h-[60vh] overflow-y-auto">
        {recs.length === 0 && <div className="p-6 text-center text-sm text-muted-foreground">All matched.</div>}
        {recs.map((r) => (
          <label key={r.id} className={cn('flex cursor-pointer items-start gap-3 border-b border-border px-4 py-2 last:border-0 hover:bg-muted/40', sel.has(r.id) && 'bg-primary/5')}>
            <input type="checkbox" className="mt-1" checked={sel.has(r.id)} onChange={() => onToggle(r.id)} />
            <div className="min-w-0 flex-1">{leg ? <LegLine r={r} /> : <ReceiptLine r={r} />}{r.target_note && <div className="text-xs text-warning">{r.target_note}</div>}</div>
          </label>
        ))}
      </div>
    </Card>
  )
}

function RecTable({ recs, note }: { recs: Rec[]; note: string }) {
  return (
    <Card>
      <CardContent className="space-y-3">
        <p className="text-xs text-muted-foreground">{note}</p>
        <table className="w-full text-sm">
          <tbody>
            {recs.length === 0 && <tr><td className="py-4 text-center text-muted-foreground">None.</td></tr>}
            {recs.map((r) => (
              <tr key={r.id} className="border-t border-border">
                <td className="py-2"><LegLine r={r} /></td>
                <td className="py-2 text-xs text-muted-foreground">{r.excluded_reason}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </CardContent>
    </Card>
  )
}

function ExportTab({ sid }: { sid: string }) {
  const none = useNoBooks()
  const { can } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: prev } = useQuery<any>({ queryKey: ['export', sid], queryFn: () => api(`/api/reco-sessions/${sid}/export-preview`) })
  const { data: hist = [] } = useQuery<any[]>({ queryKey: ['exports', sid], queryFn: () => api(`/api/reco-sessions/${sid}/exports`) })
  const gen = useMutation({
    mutationFn: (format: string) => api(`/api/reco-sessions/${sid}/export`, { body: { format } }),
    onSuccess: async (r: any, format) => {
      setMsg(`Created ${r.rows} payment rows totalling ${money(r.total)}.`)
      qc.invalidateQueries({ queryKey: ['export', sid] })
      qc.invalidateQueries({ queryKey: ['exports', sid] })
      qc.invalidateQueries({ queryKey: ['review', sid] })
      await download(`/api/exports/${r.id}/download`, `zoho_customer_payments_${sid}_${r.id}.${format}`)
    },
    onError: (e: Error) => setMsg(e.message),
  })
  if (!prev) return <p className="text-sm text-muted-foreground">Loading…</p>
  return (
    <div className="space-y-3">
      <Card>
        <CardHeader>
          <div>
            <CardTitle>{none ? 'Customer receipts sheet' : 'Customer Payments import sheet'}</CardTitle>
            <p className="mt-0.5 text-xs text-muted-foreground">{none ? 'Built from accepted matches and recorded receipts that have not been downloaded yet: one row for each receipt, with its invoice, account and date.' : 'Built only from accepted matches and recorded receipts that have not been exported or posted to Zoho yet. Import it in Zoho Books under Sales › Payments Received › Import.'}</p>
          </div>
          {can('reco:post') && (
            <div className="flex gap-2">
              <Button size="sm" variant="outline" disabled={!prev.rows.length || !prev.deposit_to || gen.isPending} onClick={() => gen.mutate('csv')}><Download className="h-3.5 w-3.5" /> CSV</Button>
              <Button size="sm" disabled={!prev.rows.length || !prev.deposit_to || gen.isPending} onClick={() => gen.mutate('xlsx')}><Download className="h-3.5 w-3.5" /> Excel ({prev.rows.length} rows)</Button>
            </div>
          )}
        </CardHeader>
        <CardContent className="space-y-3">
          {msg && <p className="text-sm">{msg}</p>}
          <p className="text-sm">Deposit To: {prev.deposit_to ? <Badge tone="info">{prev.deposit_to}</Badge> : <Badge tone="low">{prev.rows.length ? 'not set, pick it above before exporting' : 'none yet'}</Badge>}</p>
          {Number(prev.advance) > 0 && <p className="text-xs text-muted-foreground">{money(prev.advance)} was received over the invoices' open balance. It stays on those payments unapplied, as the customer's advance. The Advance column shows it.{none ? '' : ' Zoho works it out from Amount minus Amount Applied.'}</p>}
          {prev.problems.length > 0 && (
            <div className="rounded-md border border-warning/40 bg-warning/10 p-3 text-xs">
              <div className="mb-1 font-medium">{prev.problems.length} accepted matches will be left out:</div>
              {prev.problems.slice(0, 10).map((p: any) => <div key={p.match_id + p.message}>Match {p.match_id}: {p.message}</div>)}
            </div>
          )}
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead className="bg-muted/60 text-left text-muted-foreground">
                <tr>{[...prev.columns, 'Advance'].map((c: string) => <th key={c} className="whitespace-nowrap px-2 py-1.5 font-medium">{c}</th>)}</tr>
              </thead>
              <tbody>
                {prev.rows.length === 0 && <tr><td colSpan={prev.columns.length + 1} className="px-2 py-6 text-center text-muted-foreground">Accept some matches first.</td></tr>}
                {prev.rows.slice(0, 100).map((r: any, i: number) => (
                  <tr key={i} className="border-t border-border">{[...prev.columns, 'Advance'].map((c: string) => <td key={c} className="whitespace-nowrap px-2 py-1.5">{String(r[c] ?? '')}</td>)}</tr>
                ))}
              </tbody>
            </table>
            {prev.rows.length > 100 && <p className="mt-2 text-xs text-muted-foreground">Showing 100 of {prev.rows.length} rows.</p>}
          </div>
        </CardContent>
      </Card>
      {hist.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Earlier exports</CardTitle></CardHeader>
          <CardContent className="space-y-1 text-sm">
            {hist.map((h) => (
              <div key={h.id} className="flex items-center justify-between">
                <span>{fmtDateTime(h.created_at)} · {h.rows} rows · {money(h.total)}</span>
                <Button size="sm" variant="ghost" onClick={() => download(`/api/exports/${h.id}/download`, `zoho_customer_payments_${sid}_${h.id}.${h.format}`)}><Download className="h-3.5 w-3.5" /> {h.format}</Button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}

function Statements({ s, run }: { s: SessionT; run: (p: string, b?: unknown) => void }) {
  return (
    <div className="mt-1.5 space-y-1">
      {s.statements.map((st) => <StatementRow key={st.id} s={s} st={st} run={run} />)}
    </div>
  )
}

function StatementRow({ s, st, run }: { s: SessionT; st: StatementT; run: (p: string, b?: unknown) => void }) {
  const { can } = useAuth()
  const [edit, setEdit] = useState(false)
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', s.org_id], queryFn: () => api(`/api/admin/orgs/${s.org_id}/deposit-accounts`), enabled: edit })
  return (
    <div className="flex flex-wrap items-center gap-2 text-sm">
      <span className="max-w-64 truncate text-xs text-muted-foreground" title={st.file ?? ''}>{st.file}</span>
      <Badge>{st.modes?.join(', ') ?? 'All modes'}</Badge>
      <span className="text-xs text-muted-foreground">Deposit To</span>
      {edit ? (
        <Select className="h-8 w-56" value={st.deposit_account_id ?? ''} onChange={(e) => { run(`/api/reco-statements/${st.id}/deposit-account`, { deposit_account_id: Number(e.target.value) }); setEdit(false) }}>
          <option value="" disabled>Choose…</option>
          {accounts.filter((a) => a.is_active).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
        </Select>
      ) : (
        <Badge tone={st.deposit_to ? 'info' : 'low'}>{st.deposit_to ?? 'not set'}</Badge>
      )}
      {!edit && can('reco:approve') && <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setEdit(true)}>change</button>}
    </div>
  )
}

const MODE_TONE: Record<string, 'high' | 'medium' | 'low' | 'info' | undefined> = {
  accepted: 'high', recorded: 'high', proposed: 'medium', unmatched: 'low', to_record: 'info', no_statement: undefined, skipped: undefined,
}
const MODE_TEXT: Record<string, string> = {
  accepted: 'matched', recorded: 'recorded', proposed: 'to review', unmatched: 'not found', to_record: 'to record', no_statement: 'no statement', skipped: 'already paid',
}

function Invoices({ invoices }: { invoices: InvoiceT[] }) {
  const [show, setShow] = useState<'open' | 'done' | 'all'>('open')
  const [q, setQ] = useState('')
  const shown = useMemo(() => {
    const ql = q.toLowerCase()
    return invoices
      .filter((i) => show === 'all' || (show === 'done') === i.done)
      .filter((i) => !ql || [i.reference, i.target_reference, i.customer, i.total, i.legs_total, i.sheet].some((v) => v?.toLowerCase().includes(ql)))
  }, [invoices, show, q])
  const open = invoices.filter((i) => !i.done).length
  return (
    <Card>
      <CardHeader className="flex-wrap">
        <div className="flex flex-wrap items-center gap-1.5">
          {([['open', `Still open (${open})`], ['done', `Done (${invoices.length - open})`], ['all', 'All']] as const).map(([k, l]) => (
            <button key={k} onClick={() => setShow(k)} className={cn('rounded-full border px-2.5 py-1 text-xs cursor-pointer', show === k ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground hover:bg-muted')}>{l}</button>
          ))}
          <div className="relative ml-1">
            <Search className="absolute left-2 top-2 h-4 w-4 text-muted-foreground" />
            <Input className="h-8 w-56 pl-7" placeholder="Invoice, customer or amount" value={q} onChange={(e) => setQ(e.target.value)} />
          </div>
        </div>
        <p className="text-xs text-muted-foreground">Each invoice at its full value, with every payment mode from the billing sheet and where it stands.</p>
      </CardHeader>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-3 py-2 font-medium">Invoice</th>
              <th className="px-3 py-2 font-medium">Customer</th>
              <th className="px-3 py-2 font-medium">Date</th>
              <th className="px-3 py-2 text-right font-medium">Invoice value</th>
              <th className="px-3 py-2 font-medium">Collected by mode</th>
            </tr>
          </thead>
          <tbody>
            {shown.length === 0 && <tr><td colSpan={5} className="px-4 py-8 text-center text-sm text-muted-foreground">Nothing here.</td></tr>}
            {shown.slice(0, 500).map((i) => (
              <tr key={i.key} className="border-t border-border align-top">
                <td className="px-3 py-2">
                  <div className="font-medium">{i.reference ?? i.key}</div>
                  {i.target_reference && i.target_reference !== i.reference && <div className="text-xs text-primary">Zoho {i.target_reference}</div>}
                  {i.sheet && <div className="text-xs text-muted-foreground">{i.sheet}</div>}
                </td>
                <td className="px-3 py-2 text-xs">{i.customer}</td>
                <td className="whitespace-nowrap px-3 py-2 text-xs">{fmtDate(i.date)}</td>
                <td className="px-3 py-2 text-right tabular-nums">
                  {money(i.total ?? i.legs_total)}
                  {i.total && Number(i.total) !== Number(i.legs_total) && <div className="text-xs text-warning">collected {money(i.legs_total)}</div>}
                </td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1.5">
                    {i.modes.map((m) => (
                      <Badge key={m.id} tone={MODE_TONE[m.status]} className="gap-1" title={m.note ?? undefined}>
                        {m.mode} {money(m.amount)} · {MODE_TEXT[m.status] ?? m.status}
                      </Badge>
                    ))}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {shown.length > 500 && <p className="px-3 py-2 text-xs text-muted-foreground">Showing 500 of {shown.length}. Search to narrow down.</p>}
      </div>
    </Card>
  )
}

function CashReceipts({ data, run, busy }: { data: Review; run: (p: string, b?: unknown) => void; busy: boolean }) {
  const { can } = useAuth()
  const s = data.session
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [dep, setDep] = useState<number | ''>('')
  const [confirm, setConfirm] = useState(false)
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', s.org_id], queryFn: () => api(`/api/admin/orgs/${s.org_id}/deposit-accounts`) })
  const active = accounts.filter((a) => a.is_active)
  const picked = data.to_record.filter((r) => sel.has(r.id))
  const total = picked.reduce((a, r) => a + Number(r.amount), 0)
  const allOn = data.to_record.length > 0 && data.to_record.every((r) => sel.has(r.id))
  const modes = s.recordable_modes.join(', ') || 'Cash'
  const canRecord = can('reco:approve')
  return (
    <div className="space-y-3">
      <Card>
        <CardHeader className="flex-wrap">
          <div>
            <CardTitle>{modes} receipts with no statement</CardTitle>
            <p className="mt-0.5 text-xs text-muted-foreground">
              The billing sheet says these were collected in {modes.toLowerCase()}, and no statement covers them. Nothing is recorded until you tick them, pick where the money went and confirm.
            </p>
          </div>
        </CardHeader>
        <div className="max-h-[55vh] overflow-y-auto">
          {data.to_record.length === 0 && <div className="p-6 text-center text-sm text-muted-foreground">No receipts left to record.</div>}
          {data.to_record.length > 0 && (
            <label className="flex cursor-pointer items-center gap-3 border-b border-border bg-muted/40 px-4 py-2 text-xs">
              <input type="checkbox" checked={allOn} onChange={(e) => setSel(e.target.checked ? new Set(data.to_record.map((r) => r.id)) : new Set())} />
              Select all {data.to_record.length}
            </label>
          )}
          {data.to_record.map((r) => (
            <label key={r.id} className={cn('flex cursor-pointer items-start gap-3 border-b border-border px-4 py-2 last:border-0 hover:bg-muted/40', sel.has(r.id) && 'bg-primary/5')}>
              <input type="checkbox" className="mt-1" checked={sel.has(r.id)} onChange={() => setSel((x) => { const n = new Set(x); if (n.has(r.id)) n.delete(r.id); else n.add(r.id); return n })} />
              <div className="min-w-0 flex-1"><LegLine r={r} /></div>
            </label>
          ))}
        </div>
        {canRecord && data.to_record.length > 0 && (
          <CardContent className="flex flex-wrap items-center gap-3 border-t border-border">
            <span className="text-sm">{picked.length} receipts · {money(total)}</span>
            <Select className="h-8 w-64" value={dep} onChange={(e) => { setDep(Number(e.target.value)); setConfirm(false) }}>
              <option value="" disabled>Deposit To for these receipts…</option>
              {active.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </Select>
            {confirm ? (
              <div className="ml-auto flex flex-wrap items-center gap-2 text-sm">
                <span>Record {picked.length} receipts totalling {money(total)} to {active.find((a) => a.id === dep)?.name}?</span>
                <Button size="sm" variant="outline" onClick={() => setConfirm(false)}>Cancel</Button>
                <Button size="sm" variant="success" disabled={busy} onClick={() => { run(`/api/reco-sessions/${s.id}/record-receipts`, { record_ids: picked.map((r) => r.id), deposit_account_id: dep }); setSel(new Set()); setConfirm(false) }}>
                  <Check className="h-3.5 w-3.5" /> Yes, record them
                </Button>
              </div>
            ) : (
              <Button size="sm" className="ml-auto" disabled={!picked.length || !dep} onClick={() => setConfirm(true)}>
                <Banknote className="h-3.5 w-3.5" /> Record {picked.length || ''} receipts
              </Button>
            )}
          </CardContent>
        )}
      </Card>
      {data.recorded.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Recorded <span className="font-normal text-muted-foreground">({data.recorded.length})</span></CardTitle></CardHeader>
          <div className="max-h-[40vh] overflow-y-auto">
            {data.recorded.map((m) => (
              <div key={m.id} className="flex items-start gap-3 border-b border-border px-4 py-2 last:border-0">
                <div className="min-w-0 flex-1">{m.left.map((r) => <LegLine key={r.id} r={r} />)}</div>
                <Badge tone="info">{m.deposit_to ?? 'Deposit To not set'}</Badge>
                {m.exported ? <Badge tone="info">{m.posted ? 'In Zoho' : 'Exported'}</Badge> : canRecord && (
                  <Button size="sm" variant="danger" disabled={busy} title="Undo: back to receipts to record" onClick={() => run(`/api/matches/${m.id}/reject`)}><RotateCcw className="h-3.5 w-3.5" /></Button>
                )}
              </div>
            ))}
          </div>
        </Card>
      )}
    </div>
  )
}
