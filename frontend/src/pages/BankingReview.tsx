import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, Download, Link2, RefreshCw, RotateCcw, Search, SkipForward, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import type { BankItemT, BankLineT, BankMatchT, BankReviewT, CategoryT, LedgerT } from '@/lib/types'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'
import { Stat } from './Review'
import { PostToZoho } from '@/components/Zoho'

type Tab = 'receipts' | 'payments' | 'expenses' | 'salary' | 'others' | 'done' | 'zoho' | 'export' | 'rules'
type Bucket = 'expenses' | 'salary' | 'others'

// Which tab an open line belongs on: a salary (booked to a salary account before), an expense, or anything else.
export const bucketOf = (l: BankLineT): Bucket =>
  l.suggestion?.salary ? 'salary' : l.direction === 'DR' && (l.category ?? l.suggestion?.category) === 'expense' ? 'expenses' : 'others'
type Run = (path: string, body?: unknown, method?: string) => Promise<any>

export function BankingReviewPage() {
  const none = useNoBooks()
  const { id } = useParams()
  const qc = useQueryClient()
  const [tab, setTab] = useState<Tab>('receipts')
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const { can } = useAuth()
  const { data, isLoading } = useQuery<BankReviewT>({
    queryKey: ['bank-review', id],
    queryFn: () => api(`/api/bank-sessions/${id}/review`),
    refetchInterval: (q) => (q.state.data?.session.status === 'running' ? 1000 : false),
  })
  const act = useMutation({
    mutationFn: ({ path, body, method }: { path: string; body?: unknown; method?: string }) => api(path, { method: method ?? 'POST', body: body ?? {} }),
    onSuccess: () => {
      setErr('')
      qc.invalidateQueries({ queryKey: ['bank-review', id] })
      qc.invalidateQueries({ queryKey: ['bank-export', id] })
    },
    onError: (e: Error) => setErr(e.message),
  })
  const run: Run = (path, body, method) => act.mutateAsync({ path, body, method }).catch(() => null)

  if (isLoading || !data) return <p className="text-sm text-muted-foreground">Loading…</p>
  const s = data.session
  if (s.status === 'running')
    return (
      <Card className="mx-auto max-w-md"><CardContent className="space-y-3 p-6">
        <div className="text-sm font-medium">Reading {s.name}…</div>
        <div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${s.job?.progress ?? 5}%` }} /></div>
        <div className="text-xs text-muted-foreground">{s.job?.message}</div>
      </CardContent></Card>
    )
  if (s.status === 'failed')
    return (
      <Card className="mx-auto max-w-xl"><CardContent className="space-y-2 p-6">
        <div className="font-medium text-danger">Reading the files failed</div>
        <p className="text-sm">{s.job?.message ?? s.stats?.error}</p>
        <p className="text-xs text-muted-foreground">Usually the file does not fit the chosen layout. Check the column names and try again.</p>
      </CardContent></Card>
    )
  const st = s.stats
  const open = data.lines.filter((l) => l.status === 'open')
  const done = data.lines.filter((l) => l.status !== 'open')
  const inBucket = (b: Bucket) => open.filter((l) => bucketOf(l) === b)
  const receipts = data.matches.filter((m) => m.kind === 'INV')
  const payments = data.matches.filter((m) => m.kind === 'BILL')

  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">{s.name}</h1>
        <p className="text-xs text-muted-foreground">
          {s.org_name} · <span className="font-medium text-foreground">{s.bank_account}</span>
          {s.bank_account_id === null && st.load?.accounts ? ` (${Object.entries(st.load.accounts as Record<string, number>).map(([k, v]) => `${k} ${v}`).join(', ')})` : ''} · {s.source === 'zoho' ? 'read from Zoho Books' : s.files.statement}
          {s.files.invoices ? ` · invoices: ${s.files.invoices}` : ''}{s.files.bills ? ` · bills: ${s.files.bills}` : ''}
        </p>
      </div>
      {s.source === 'zoho' && s.status === 'ready' && s.stats?.load?.directions !== 2 && (
        <div className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">
          This session was loaded from Zoho before a fix, so its deposits and withdrawals are swapped. Don't use it: start a new session from Zoho (Banking › New › From Zoho). Posting and sheets are blocked here.
        </div>
      )}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-6">
        <Stat label="Bank lines" value={st.lines ?? 0} sub={`in ${money(st.credits)} · out ${money(st.debits)}`} />
        <Stat label="Matched to invoices / bills" value={(st.matches_proposed ?? 0) + (st.matches_accepted ?? 0)} sub={`${st.matches_accepted ?? 0} accepted`} tone="high" />
        <Stat label="To map" value={st.to_map ?? 0} sub={`${st.high_suggestions ?? 0} high-confidence`} tone="medium" />
        <Stat label="Approved" value={st.approved ?? 0} />
        <Stat label="Skipped" value={st.skipped ?? 0} />
        {s.source === 'zoho' ? <Stat label="Posted to Zoho" value={st.posted ?? 0} sub={st.exported ? `${st.exported} on sheets` : undefined} /> : <Stat label="Exported" value={st.exported ?? 0} />}
      </div>
      {s.source === 'zoho' && data.history && <HistoryBar orgId={s.org_id} h={data.history} onDone={() => qc.invalidateQueries({ queryKey: ['bank-review', id] })} />}
      {err && <div className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{err}</div>}
      {msg && <div className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm">{msg}</div>}
      <Tabs<Tab> value={tab} onChange={(t) => { setTab(t); setMsg('') }} items={[
        { value: 'receipts', label: 'Receipts → invoices', count: receipts.length },
        { value: 'payments', label: 'Payments → bills', count: payments.length },
        { value: 'expenses', label: 'Expenses', count: inBucket('expenses').length },
        { value: 'salary', label: 'Salary', count: inBucket('salary').length },
        { value: 'others', label: 'Others', count: inBucket('others').length },
        { value: 'done', label: 'Approved / skipped', count: done.length },
        ...(s.source === 'zoho' ? [{ value: 'zoho' as Tab, label: 'Post to Zoho' }] : []),
        { value: 'export', label: none ? 'Excel sheets' : 'Zoho sheets' },
        { value: 'rules', label: 'Saved rules' },
      ]} />
      {(tab === 'expenses' || tab === 'salary' || tab === 'others') && (
        <MapTab key={tab} sid={id!} lines={inBucket(tab)} data={data} run={run} busy={act.isPending} onMsg={setMsg} bucket={tab} />
      )}
      {tab === 'receipts' && <MatchesTab sid={id!} matches={receipts} kind="INV" run={run} busy={act.isPending} />}
      {tab === 'payments' && <MatchesTab sid={id!} matches={payments} kind="BILL" run={run} busy={act.isPending} />}
      {tab === 'done' && <DoneTab lines={done} data={data} run={run} />}
      {tab === 'zoho' && (
        <PostToZoho previewUrl={`/api/bank-sessions/${id}/zoho-preview`} postUrl={`/api/bank-sessions/${id}/zoho-post`} queryKey={['bank-zoho', id]}
          canPost={can('banking:post')} onPosted={() => qc.invalidateQueries({ queryKey: ['bank-review', id] })}
          intro="Accepted matches are recorded in Zoho as payments against those invoices or bills, and approved lines are categorized in Zoho Banking. Journals (for example tax payments) stay on the Manual Journals sheet." />
      )}
      {tab === 'export' && <ExportTab sid={id!} />}
      {tab === 'rules' && <RulesTab clientId={s.client_id} orgId={s.org_id} accounts={data.accounts} categories={data.categories} />}
    </div>
  )
}

function Amount({ v }: { v: string }) {
  const n = Number(v)
  return <span className={cn('tabular-nums font-medium', n > 0 ? 'text-success' : 'text-foreground')}>{n > 0 ? '+' : '−'}{money(Math.abs(n))}</span>
}

function LineText({ l }: { l: BankLineT }) {
  return (
    <div className="min-w-0">
      <div className="flex items-center gap-1.5">
        {l.channel && <Badge tone="neutral">{l.channel}</Badge>}
        <span className="truncate font-medium">{l.party ?? '—'}</span>
      </div>
      <div className="truncate text-xs text-muted-foreground" title={l.narration ?? ''}>{l.narration}</div>
    </div>
  )
}

const confTone = (c?: string) => (c === 'high' ? 'high' : c === 'medium' ? 'medium' : 'low') as 'high' | 'medium' | 'low'

function AccountSelect({ accounts, value, onChange }: { accounts: LedgerT[]; value: number | null; onChange: (v: number | null) => void }) {
  const groups = useMemo(() => {
    const g: Record<string, LedgerT[]> = {}
    accounts.filter((a) => a.is_active || a.id === value).forEach((a) => { (g[a.account_type ?? 'Other'] ??= []).push(a) })
    return Object.entries(g).sort(([a], [b]) => a.localeCompare(b))
  }, [accounts, value])
  return (
    <Select className={cn('h-8 text-xs', !value && 'border-warning')} value={value ?? ''} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)} aria-label="Account">
      <option value="">Account…</option>
      {groups.map(([t, as]) => <optgroup key={t} label={t}>{as.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</optgroup>)}
    </Select>
  )
}

// ---- To map ---------------------------------------------------------------------------
const INTRO: Record<Bucket, string> = {
  expenses: 'Payments out suggested as expenses: from how the same payee was booked before, your saved rules and the narration. Lines that were always booked the same way at a similar amount are high confidence.',
  salary: 'Payments to people whose earlier payments went to a salary account. A payment far from the person’s usual amount, or a second one in the same month, is flagged: check whether it is an advance or a bonus.',
  others: 'Everything else: receipts no invoice explains, transfers, taxes, drawings and lines with no suggestion. Pair a line with an invoice or bill with the link button.',
}

function MapTab({ sid, lines, data, run, busy, onMsg, bucket }: { sid: string; lines: BankLineT[]; data: BankReviewT; run: Run; busy: boolean; onMsg: (m: string) => void; bucket: Bucket }) {
  const none = useNoBooks()
  const { can } = useAuth()
  const [dir, setDir] = useState<'all' | 'CR' | 'DR'>('all')
  const [conf, setConf] = useState<'all' | 'high' | 'medium' | 'low' | 'none'>('all')
  const [q, setQ] = useState('')
  const shown = lines.filter((l) => (dir === 'all' || l.direction === dir)
    && (conf === 'all' || (conf === 'none' ? !l.suggestion : l.suggestion?.confidence === conf))
    && (!q || `${l.narration} ${l.party} ${l.amount}`.toLowerCase().includes(q.toLowerCase())))
  const high = lines.filter((l) => l.suggestion && l.suggestion.score >= 90 && !(l.suggestion.flags ?? []).length && l.account_id
    && l.suggestion.account_id === l.account_id && l.suggestion.category === l.category)
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative"><Search className="absolute left-2 top-2 h-4 w-4 text-muted-foreground" />
          <Input className="h-8 w-64 pl-8" placeholder="Search narration, party, amount" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        <Select className="h-8 w-36 text-xs" value={dir} onChange={(e) => setDir(e.target.value as any)} aria-label="Direction">
          <option value="all">Money in and out</option><option value="CR">Money in</option><option value="DR">Money out</option>
        </Select>
        <Select className="h-8 w-44 text-xs" value={conf} onChange={(e) => setConf(e.target.value as any)} aria-label="Confidence">
          <option value="all">Any suggestion</option><option value="high">High confidence</option><option value="medium">Medium</option><option value="low">Low</option><option value="none">No suggestion</option>
        </Select>
        <span className="flex-1" />
        {can('banking:approve') && (
          <Button size="sm" variant="success" disabled={!high.length || busy}
            onClick={async () => { const r = await run(`/api/bank-sessions/${sid}/bulk-approve`, { ids: high.map((l) => l.id) }); if (r) onMsg(`Approved ${r.approved} lines.`) }}>
            <Check className="h-3.5 w-3.5" /> Approve {high.length} high-confidence
          </Button>
        )}
      </div>
      <p className="text-xs text-muted-foreground">{INTRO[bucket]}</p>
      {bucket === 'salary' && <SalaryAccounts orgId={data.session.org_id} accounts={data.accounts} chosen={data.salary_account_ids ?? []} />}
      {data.accounts.length === 0 && <p className="text-xs text-warning">This company has no list of accounts yet. A firm admin adds it in {none ? 'Connect › Without Zoho or Tally › Accounts' : 'Connect › Zoho › Deposit To accounts, from Zoho\'s Chart of Accounts export'}.</p>}
      <Card className="divide-y divide-border">
        {shown.length === 0 && <p className="p-6 text-sm text-muted-foreground">Nothing to map here.</p>}
        {shown.map((l) => <LineRow key={`${l.id}-${l.category}-${l.account_id}-${l.contact}-${l.suggestion?.score}`} l={l} data={data} sid={sid} run={run} busy={busy} />)}
      </Card>
    </div>
  )
}

function LineRow({ l, data, sid, run, busy }: { l: BankLineT; data: BankReviewT; sid: string; run: Run; busy: boolean }) {
  const { can } = useAuth()
  const [cat, setCat] = useState(l.category ?? '')
  const [acc, setAcc] = useState<number | null>(l.account_id)
  const [contact, setContact] = useState(l.contact ?? '')
  const [remember, setRemember] = useState(false)
  const [pattern, setPattern] = useState(l.party ?? '')
  const [pair, setPair] = useState(false)
  const dirty = cat !== (l.category ?? '') || acc !== l.account_id || contact !== (l.contact ?? '')
  const cats = data.categories.filter((c: CategoryT) => c.dir === 'ANY' || c.dir === l.direction)
  const sg = l.suggestion
  const save = async () => {
    if (await run(`/api/bank-lines/${l.id}`, { category: cat || null, account_id: acc, contact, remember: remember ? pattern : null }, 'PUT')) setRemember(false)
  }
  return (
    <div className="space-y-2 px-4 py-3">
      <div className="grid items-center gap-3 md:grid-cols-[88px_minmax(0,1fr)_120px_190px_230px_150px_auto]">
        <div className="text-xs text-muted-foreground">{fmtDate(l.date)}
          {l.bank_account_id && data.session.bank_account_id === null && <div className="truncate text-[11px]" title="Bank account">{data.banks?.[String(l.bank_account_id)]}</div>}</div>
        <LineText l={l} />
        <div className="text-right"><Amount v={l.amount} /></div>
        <Select className={cn('h-8 text-xs', !cat && 'border-warning')} value={cat} onChange={(e) => setCat(e.target.value)} aria-label="Type">
          <option value="">What is this?</option>
          {cats.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
        </Select>
        <AccountSelect accounts={data.accounts} value={acc} onChange={setAcc} />
        <Input className="h-8 text-xs" placeholder="Contact (optional)" value={contact} onChange={(e) => setContact(e.target.value)} />
        <div className="flex gap-1">
          {dirty || remember ? (
            <Button size="sm" disabled={busy || !can('banking:prepare')} onClick={save}>Save</Button>
          ) : (
            can('banking:approve') && <Button size="sm" variant="success" disabled={busy || !cat || !acc} onClick={() => run(`/api/bank-lines/${l.id}/approve`)} title="Approve"><Check className="h-3.5 w-3.5" /></Button>
          )}
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => setPair(!pair)} title="Pair with an invoice or bill"><Link2 className="h-3.5 w-3.5" /></Button>
          <Button size="sm" variant="ghost" disabled={busy} onClick={() => run(`/api/bank-lines/${l.id}/skip`)} title="Skip (already recorded in the books)"><SkipForward className="h-3.5 w-3.5" /></Button>
        </div>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-xs md:pl-[100px]">
        {sg ? (
          <span className="flex flex-wrap items-center gap-1.5"><Badge tone={confTone(sg.confidence)}>{sg.score}</Badge><span className="text-muted-foreground">{sg.reason}</span>
            {(sg.flags ?? []).map((f) => <span key={f} className="flex items-center gap-1 text-warning"><AlertTriangle className="h-3.5 w-3.5" />{f}</span>)}</span>
        ) : <span className="text-muted-foreground">No suggestion. Pick the type and account.</span>}
        <span className="flex-1" />
        <label className="flex items-center gap-1.5 text-muted-foreground">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Remember: narration contains
        </label>
        <Input className="h-7 w-48 text-xs" value={pattern} onChange={(e) => setPattern(e.target.value)} disabled={!remember} aria-label="Rule text" />
      </div>
      {pair && <PairPicker l={l} items={data.open_items} sid={sid} run={run} onDone={() => setPair(false)} />}
    </div>
  )
}

function PairPicker({ l, items, sid, run, onDone }: { l: BankLineT; items: BankItemT[]; sid: string; run: Run; onDone: () => void }) {
  const kind = l.direction === 'CR' ? 'INV' : 'BILL'
  const amt = Math.abs(Number(l.amount))
  const cands = items.filter((i) => i.kind === kind).sort((a, b) => Math.abs(Number(a.amount) - amt) - Math.abs(Number(b.amount) - amt))
  const [sel, setSel] = useState<number[]>([])
  const sum = cands.filter((i) => sel.includes(i.id)).reduce((t, i) => t + Number(i.amount), 0)
  return (
    <div className="rounded-md border border-border bg-muted/30 p-2 md:ml-[100px]">
      <div className="mb-1 flex items-center justify-between text-xs">
        <span>Pick the open {kind === 'INV' ? 'invoice(s)' : 'bill(s)'} this {kind === 'INV' ? 'receipt' : 'payment'} settles. Selected {money(sum)} of {money(amt)}.</span>
        <span className="flex gap-1">
          <Button size="sm" variant="outline" onClick={onDone}>Cancel</Button>
          <Button size="sm" disabled={!sel.length} onClick={async () => { if (await run(`/api/bank-sessions/${sid}/manual-match`, { line_ids: [l.id], item_ids: sel })) onDone() }}>Pair</Button>
        </span>
      </div>
      {cands.length === 0 && <p className="text-xs text-muted-foreground">No open {kind === 'INV' ? 'invoices' : 'bills'} were uploaded with this session.</p>}
      <div className="max-h-48 overflow-y-auto">
        {cands.slice(0, 50).map((i) => (
          <label key={i.id} className="flex cursor-pointer items-center gap-2 py-0.5 text-xs">
            <input type="checkbox" checked={sel.includes(i.id)} onChange={(e) => setSel(e.target.checked ? [...sel, i.id] : sel.filter((x) => x !== i.id))} />
            <span className="w-20 text-muted-foreground">{fmtDate(i.date)}</span>
            <span className="w-28 font-medium">{i.number}</span>
            <span className="flex-1 truncate">{i.party}</span>
            <span className="tabular-nums">{money(i.amount)}</span>
          </label>
        ))}
      </div>
    </div>
  )
}

// ---- Matches ---------------------------------------------------------------------------
function MatchesTab({ sid, matches, kind, run, busy }: { sid: string; matches: BankMatchT[]; kind: 'INV' | 'BILL'; run: Run; busy: boolean }) {
  const { can } = useAuth()
  const proposed = matches.filter((m) => m.status === 'proposed')
  const high = proposed.filter((m) => m.score >= 90)
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-xs text-muted-foreground">{kind === 'INV'
          ? 'Money in matched to open invoices becomes Customer Payments (one receipt may clear several invoices). A receipt short by the TDS the customer deducted is recorded with that TDS as tax deducted.'
          : 'Money out matched to open bills becomes Vendor Payments (one payment may clear several bills).'}</p>
        {can('banking:approve') && (
          <Button size="sm" variant="success" disabled={!high.length || busy} onClick={() => run(`/api/bank-sessions/${sid}/bulk-accept`, { ids: high.map((m) => m.id) })}>
            <Check className="h-3.5 w-3.5" /> Accept all high-confidence
          </Button>
        )}
      </div>
      <Card className="divide-y divide-border">
        {matches.length === 0 && <p className="p-6 text-sm text-muted-foreground">No {kind === 'INV' ? 'receipts matched to open invoices' : 'payments matched to open bills'}. Pair a line by hand with the link button on the Others or Expenses tab.</p>}
        {matches.map((m) => (
          <div key={m.id} className="grid items-center gap-3 px-4 py-3 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_200px_auto]">
            <div className="space-y-1">{m.lines.map((l) => (
              <div key={l.id} className="flex items-center gap-2"><span className="w-20 text-xs text-muted-foreground">{fmtDate(l.date)}</span><LineText l={l} /><span className="ml-auto"><Amount v={l.amount} /></span></div>
            ))}</div>
            <div className="space-y-1">{m.items.map((i) => (
              <div key={i.id} className="flex items-center gap-2 text-sm">
                <Badge tone="info">{i.kind === 'INV' ? 'Invoice' : 'Bill'}</Badge><span className="font-medium">{i.number}</span>
                <span className="truncate text-muted-foreground">{i.party}</span><span className="ml-auto tabular-nums">{money(i.amount)}</span>
              </div>
            ))}</div>
            <div className="text-xs"><Badge tone={confTone(m.confidence)}>{m.score}</Badge> <span className="text-muted-foreground">{m.reason}</span>
              {Number(m.difference) !== 0 && <div className="text-warning">{m.pass === 'tds' ? 'TDS deducted' : 'Difference'} {money(m.difference)}</div>}</div>
            <div className="flex justify-end gap-1">
              {m.status === 'posted' ? <Badge tone="high">In Zoho</Badge> : m.exported ? <Badge tone="neutral">Exported</Badge> : m.status === 'accepted' ? (
                <><Badge tone="high">Accepted</Badge>{can('banking:approve') && <Button size="sm" variant="ghost" onClick={() => run(`/api/bank-matches/${m.id}/reject`)} title="Undo"><RotateCcw className="h-3.5 w-3.5" /></Button>}</>
              ) : (
                <>
                  {can('banking:approve') && <Button size="sm" variant="success" disabled={busy} onClick={() => run(`/api/bank-matches/${m.id}/accept`)}><Check className="h-3.5 w-3.5" /></Button>}
                  <Button size="sm" variant="danger" disabled={busy} onClick={() => run(`/api/bank-matches/${m.id}/reject`)} title="Not a match: map the line instead"><X className="h-3.5 w-3.5" /></Button>
                </>
              )}
            </div>
          </div>
        ))}
      </Card>
    </div>
  )
}

// ---- Approved / skipped ------------------------------------------------------------------
function DoneTab({ lines, data, run }: { lines: BankLineT[]; data: BankReviewT; run: Run }) {
  const { can } = useAuth()
  const acc = Object.fromEntries(data.accounts.map((a) => [a.id, a.name]))
  const cat = Object.fromEntries(data.categories.map((c) => [c.key, c.label]))
  return (
    <Card className="divide-y divide-border">
      {lines.length === 0 && <p className="p-6 text-sm text-muted-foreground">Nothing approved or skipped yet.</p>}
      {lines.map((l) => (
        <div key={l.id} className="grid items-center gap-3 px-4 py-2.5 md:grid-cols-[88px_minmax(0,1fr)_120px_minmax(0,1fr)_auto]">
          <div className="text-xs text-muted-foreground">{fmtDate(l.date)}</div>
          <LineText l={l} />
          <div className="text-right"><Amount v={l.amount} /></div>
          <div className="text-sm">{l.status === 'skipped' ? <span className="text-muted-foreground">Skipped{l.notes ? `: ${l.notes}` : ''}</span> : <>{cat[l.category ?? '']} · <span className="font-medium">{acc[l.account_id ?? 0]}</span>{l.contact ? ` · ${l.contact}` : ''}</>}</div>
          <div className="flex items-center justify-end gap-1">
            <Badge tone={l.status === 'approved' || l.status === 'posted' ? 'high' : 'neutral'}>{l.status === 'approved' ? 'Approved' : l.status === 'exported' ? 'Exported' : l.status === 'posted' ? 'In Zoho' : 'Skipped'}</Badge>
            {l.status !== 'exported' && l.status !== 'posted' && can('banking:approve') && <Button size="sm" variant="ghost" onClick={() => run(`/api/bank-lines/${l.id}/reopen`)} title="Reopen"><RotateCcw className="h-3.5 w-3.5" /></Button>}
          </div>
        </div>
      ))}
    </Card>
  )
}

// ---- Export ------------------------------------------------------------------------------
const WHERE: Record<string, string> = {
  customer_payments: 'Sales › Payments Received › Import',
  vendor_payments: 'Purchases › Payments Made › Import',
  expenses: 'Purchases › Expenses › Import',
  journals: 'Accountant › Manual Journals › Import',
}

function ExportTab({ sid }: { sid: string }) {
  const none = useNoBooks()
  const { can } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: prev } = useQuery<any>({ queryKey: ['bank-export', sid], queryFn: () => api(`/api/bank-sessions/${sid}/export-preview`) })
  const { data: hist = [] } = useQuery<any[]>({ queryKey: ['bank-exports', sid], queryFn: () => api(`/api/bank-sessions/${sid}/exports`) })
  const gen = useMutation({
    mutationFn: ({ kind, format }: { kind: string; format: string }) => api(`/api/bank-sessions/${sid}/export`, { body: { kind, format } }),
    onSuccess: async (r: any, v) => {
      setMsg(`Created ${r.rows} rows totalling ${money(r.total)}.`)
      ;['bank-export', 'bank-exports', 'bank-review'].forEach((k) => qc.invalidateQueries({ queryKey: [k, sid] }))
      await download(`/api/bank-exports/${r.id}/download`, `${none ? '' : 'zoho_'}${v.kind}_${sid}_${r.id}.${v.format}`)
    },
    onError: (e: Error) => setMsg(e.message),
  })
  if (!prev) return <p className="text-sm text-muted-foreground">Loading…</p>
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">Every sheet uses <span className="font-medium text-foreground">{prev.bank_account}</span> as Deposit To / Paid Through. {none ? '' : 'After importing, open the account in Zoho Banking: each uncategorized line now shows the new transaction as its match. '}Rows are exported once only.</p>
      {msg && <p className="text-sm">{msg}</p>}
      <div className="grid gap-3 md:grid-cols-2">
        {Object.entries<any>(prev.sheets).map(([k, sh]) => (
          <Card key={k}>
            <CardHeader><div><CardTitle>{sh.title}</CardTitle><p className="mt-0.5 text-xs text-muted-foreground">{none ? 'In the usual import layout' : `Zoho Books › ${WHERE[k]}`}</p></div></CardHeader>
            <CardContent className="space-y-2">
              <div className="text-sm"><span className="font-semibold tabular-nums">{sh.count}</span> ready · {money(sh.total)}</div>
              {sh.problems.map((p: any) => <p key={p.ref} className="text-xs text-danger">{p.ref}: {p.message}</p>)}
              {can('banking:post') ? (
                <div className="flex gap-2">
                  <Button size="sm" disabled={!sh.count || gen.isPending} onClick={() => gen.mutate({ kind: k, format: 'xlsx' })}><Download className="h-3.5 w-3.5" /> Excel</Button>
                  <Button size="sm" variant="outline" disabled={!sh.count || gen.isPending} onClick={() => gen.mutate({ kind: k, format: 'csv' })}>CSV</Button>
                </div>
              ) : <p className="text-xs text-muted-foreground">You need the post permission to create sheets.</p>}
            </CardContent>
          </Card>
        ))}
      </div>
      {hist.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Created sheets</CardTitle></CardHeader>
          <CardContent className="space-y-1">
            {hist.map((b) => (
              <div key={b.id} className="flex items-center gap-3 text-sm">
                <span className="w-40">{b.title}</span><span className="text-muted-foreground">{b.rows} rows · {money(b.total)} · {fmtDateTime(b.created_at)}</span>
                <button className="ml-auto text-xs text-primary hover:underline cursor-pointer" onClick={() => download(`/api/bank-exports/${b.id}/download`, `${none ? '' : 'zoho_'}${b.kind}_${sid}_${b.id}.${b.format}`)}>Download</button>
              </div>
            ))}
          </CardContent>
        </Card>
      )}
    </div>
  )
}

// ---- Rules -------------------------------------------------------------------------------
function RulesTab({ clientId, orgId, accounts, categories }: { clientId: number; orgId: number; accounts: LedgerT[]; categories: CategoryT[] }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const { data: rules = [] } = useQuery<any[]>({ queryKey: ['bank-rules', clientId, orgId], queryFn: () => api(`/api/clients/${clientId}/bank-rules?org_id=${orgId}`) })
  const toggle = useMutation({
    mutationFn: ({ id, is_active }: { id: number; is_active: boolean }) => api(`/api/bank-rules/${id}`, { method: 'PATCH', body: { is_active } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['bank-rules', clientId, orgId] }),
  })
  const cat = Object.fromEntries(categories.map((c) => [c.key, c.label]))
  void accounts
  return (
    <Card className="overflow-x-auto">
      <table className="w-full text-sm">
        <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
          <tr><th className="px-4 py-2 font-medium">Narration contains</th><th className="px-4 py-2 font-medium">Direction</th><th className="px-4 py-2 font-medium">Type</th><th className="px-4 py-2 font-medium">Account</th><th className="px-4 py-2 text-right font-medium">Used</th><th /></tr>
        </thead>
        <tbody>
          {rules.length === 0 && <tr><td colSpan={6} className="px-4 py-6 text-muted-foreground">No rules yet. Tick "Remember" when mapping a line to save one.</td></tr>}
          {rules.map((r) => (
            <tr key={r.id} className={cn('border-t border-border', !r.is_active && 'opacity-50')}>
              <td className="px-4 py-2 font-medium">{r.pattern}</td>
              <td className="px-4 py-2">{r.direction === 'CR' ? 'Money in' : r.direction === 'DR' ? 'Money out' : 'Both'}</td>
              <td className="px-4 py-2">{cat[r.category] ?? r.category}</td>
              <td className="px-4 py-2">{r.account}{r.contact ? ` · ${r.contact}` : ''}</td>
              <td className="px-4 py-2 text-right tabular-nums">{r.hits}</td>
              <td className="px-4 py-2 text-right">{can('banking:approve') && <button className="text-xs text-muted-foreground hover:text-foreground cursor-pointer" onClick={() => toggle.mutate({ id: r.id, is_active: !r.is_active })}>{r.is_active ? 'Turn off' : 'Turn on'}</button>}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  )
}

// ---- What Zoho booked before ---------------------------------------------------------------
function HistoryBar({ orgId, h, onDone }: { orgId: number; h: NonNullable<BankReviewT['history']>; onDone: () => void }) {
  const { can } = useAuth()
  const [job, setJob] = useState<number | null>(null)
  const [err, setErr] = useState('')
  const { data: j } = useQuery<any>({
    queryKey: ['job', job], queryFn: () => api(`/api/jobs/${job}`), enabled: !!job,
    refetchInterval: (q) => (q.state.data && ['done', 'failed'].includes(q.state.data.status) ? false : 1000),
  })
  const running = !!job && (!j || !['done', 'failed'].includes(j.status))
  useEffect(() => {
    if (!job || !j || !['done', 'failed'].includes(j.status)) return
    setJob(null)
    if (j.status === 'failed') setErr(j.message ?? 'Reading Zoho failed')
    onDone()
  }, [job, j, onDone])
  return (
    <div className={cn('flex flex-wrap items-center gap-2 rounded-md border px-3 py-2 text-xs', h.partial ? 'border-warning/40 bg-warning/5' : 'border-border')}>
      <span className="text-muted-foreground">
        {h.read_at ? <>Suggestions learn from what Zoho booked since {fmtDate(h.from)} (read {fmtDateTime(h.read_at)}; read again each week).</> : 'Zoho’s history has not been read yet.'}
        {h.partial && <span className="text-warning"> The last read stopped early: {h.note}</span>}
      </span>
      <span className="flex-1" />
      {err && <span className="text-danger">{err}</span>}
      {running && <span className="text-muted-foreground">{j?.message ?? 'Reading…'}</span>}
      {can('banking:prepare') && (
        <Button size="sm" variant="outline" disabled={running}
          onClick={async () => { setErr(''); try { setJob((await api(`/api/orgs/${orgId}/banking-history/read`, { method: 'POST', body: {} })).job_id) } catch (e: any) { setErr(e.message) } }}>
          <RefreshCw className={cn('h-3.5 w-3.5', running && 'animate-spin')} /> Read Zoho history again
        </Button>
      )}
    </div>
  )
}

function SalaryAccounts({ orgId, accounts, chosen }: { orgId: number; accounts: LedgerT[]; chosen: number[] }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [sel, setSel] = useState<number[]>(chosen)
  const [err, setErr] = useState('')
  const names = accounts.filter((a) => chosen.includes(a.id)).map((a) => a.name)
  const save = async (ids: number[] | null) => {
    setErr('')
    try {
      await api(`/api/orgs/${orgId}/banking-settings`, { method: 'PUT', body: { salary_account_ids: ids } })
      setOpen(false)
      qc.invalidateQueries({ queryKey: ['bank-review'] })
    } catch (e: any) { setErr(e.message) }
  }
  return (
    <div className="rounded-md border border-border px-3 py-2 text-xs">
      <div className="flex items-center gap-2">
        <span className="text-muted-foreground">Salary accounts:</span>
        <span className="font-medium">{names.length ? names.join(', ') : 'none'}</span>
        <span className="flex-1" />
        {can('banking:approve') && <Button size="sm" variant="ghost" onClick={() => { setSel(chosen); setOpen(!open) }}>{open ? 'Close' : 'Change'}</Button>}
      </div>
      {open && (
        <div className="mt-2 space-y-2">
          <p className="text-muted-foreground">A payment is a salary when the same person was paid to one of these accounts before. Pick from this company’s chart of accounts.</p>
          <div className="grid max-h-48 grid-cols-2 gap-x-4 overflow-y-auto md:grid-cols-3">
            {accounts.filter((a) => a.is_active).map((a) => (
              <label key={a.id} className="flex items-center gap-1.5 py-0.5">
                <input type="checkbox" checked={sel.includes(a.id)} onChange={(e) => setSel(e.target.checked ? [...sel, a.id] : sel.filter((x) => x !== a.id))} />{a.name}
              </label>
            ))}
          </div>
          {err && <p className="text-danger">{err}</p>}
          <div className="flex gap-2">
            <Button size="sm" onClick={() => save(sel)}>Save</Button>
            <Button size="sm" variant="outline" onClick={() => save(null)} title="Accounts named like salary, wages, payroll, stipend or staff advance">Use accounts named like salary</Button>
          </div>
        </div>
      )}
    </div>
  )
}
