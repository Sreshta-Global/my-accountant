import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, CheckCircle2, Download, Lock, Play, Plus, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'
import { FindingRow, StatusBadge, TaxPage, fyLabel, fyNow, type FindingT, type CheckT, type RunT } from './AuditChecks'

type LedgerT = { name: string; type: string; suggested: string; section: string; saved: boolean }
type TdsLedgerT = { name: string; type: string; on: boolean; family: string }
type PartyT = { party: string; rule: 'exempt' | 'lower'; section: string; rate: number | null; from: string | null; to: string | null; note: string }
type SectionT = { code: string; about: string; old: string; new: string; pay_code: string }
type Stamp = { by: string; at: string }
type SetupT = {
  fy: string; ledgers: LedgerT[]; tds_ledgers: TdsLedgerT[]; families: string[]; sections: SectionT[]; confirmed: Stamp | null; saved: boolean
  parties: PartyT[]; party_names: string[]; lock: (Stamp & { run_id: number }) | null; source: 'zoho' | 'tally'; can_confirm: boolean
  payer: { kind: string | null; kind_auto: string | null; turnover: number | null; nature: 'business' | 'profession'; missing: string | null; kinds: Record<string, string> }
}
type SumT = { section: string; label: string; cite: string; code: string; parties: number; amount: number; liable: number; due: number; deducted: number
  shortfall: number; disallow: number; flags: number }
type TdsRunT = Omit<RunT, 'stats'> & {
  client_name: string | null; checks: CheckT[]; findings: FindingT[]; lock: Stamp | null; locked_run: number | null
  stats: RunT['stats'] & { tds_summary?: SumT[]; notes?: string[]; fy?: string; mapping_confirmed?: Stamp | null; docs?: { entries?: number } }
}
type RateT = { section: string; from: string; single: number | null; limit: number; period: 'year' | 'month'; ind: number; other: number; excess: boolean
  own: boolean; about: string; cite: string }

const TH = 'px-3 py-2 font-medium'
const HEAD = 'bg-muted/60 text-left text-xs text-muted-foreground'

function Note({ children }: { children: React.ReactNode }) {
  return <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><div>{children}</div></div>
}

function useSetup(orgId: number | undefined, fy: string) {
  return useQuery<SetupT>({ queryKey: ['tds-setup', orgId, fy], queryFn: () => api(`/api/orgs/${orgId}/tds-setup?fy=${fy}`), enabled: !!orgId })
}

// ---- Income Tax ------------------------------------------------------------------------------------
export function IncomeTaxPage({ show }: { show: 'tds' | 'setup' | 'rates' }) {
  const none = useNoBooks()
  const { org } = useAuth()
  const nav = useNavigate()
  const [year, setY] = useState(() => { try { return Number(sessionStorage.getItem('tds-year')) || fyNow() } catch { return fyNow() } })
  const setYear = (y: number) => { setY(y); try { sessionStorage.setItem('tds-year', String(y)) } catch { /* storage unavailable */ } }
  return (
    <TaxPage title="TDS">
      {show !== 'rates' && (
        <Select className="w-36" value={year} onChange={(e) => setYear(Number(e.target.value))} aria-label="Financial year">
          {Array.from({ length: 5 }, (_, i) => fyNow() - i).map((y) => <option key={y} value={y}>FY {fyLabel(y)}</option>)}
        </Select>
      )}
      {show === 'rates' ? <Rates /> : !org ? <p className="text-sm text-muted-foreground">This client has no books company yet.</p>
        : none ? (
          <Card>
            <CardHeader><CardTitle>TDS check needs Zoho or Tally</CardTitle></CardHeader>
            <CardContent className="text-sm text-muted-foreground">It reads every payment and bill entry of the year, which only a connected company gives. It can't be done from uploaded files yet. Limits and rates works for every client.</CardContent>
          </Card>
        ) : show === 'tds' ? <TdsHome year={year} onSetup={() => nav('/income-tax/setup')} /> : <Setup key={`${org.id}:${year}`} orgId={org.id} fy={fyLabel(year)} />}
    </TaxPage>
  )
}

function TdsHome({ year, onSetup }: { year: number; onSetup: () => void }) {
  const { client, org, can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [err, setErr] = useState('')
  const [reason, setReason] = useState('')
  const setup = useSetup(org?.id, fyLabel(year))
  const s = setup.data
  const runs = useQuery<TdsRunT[]>({
    queryKey: ['audit-runs', client?.id, 'income_tax'], queryFn: () => api(`/api/clients/${client!.id}/audit-runs?area=income_tax`), enabled: !!client,
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'running') ? 1500 : false),
  })
  const start = useMutation({
    mutationFn: () => api<RunT>(`/api/clients/${client!.id}/audit-runs`, { body: { org_id: org!.id, area: 'income_tax', period_from: `${year}-04-01`, period_to: `${year + 1}-03-31` } }),
    onSuccess: (r) => nav(`/income-tax/tds/${r.id}`), onError: (e: Error) => setErr(e.message),
  })
  const unlock = useMutation({
    mutationFn: () => api(`/api/orgs/${org!.id}/tds-unlock`, { body: { fy: fyLabel(year), reason } }),
    onSuccess: () => { setReason(''); setErr(''); qc.invalidateQueries({ queryKey: ['tds-setup'] }) }, onError: (e: Error) => setErr(e.message),
  })
  const mapped = s?.ledgers.filter((l) => l.section).length ?? 0
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>Check TDS in the books</CardTitle><span className="text-xs text-muted-foreground">{org?.name}</span></CardHeader>
        <CardContent className="space-y-3 text-sm">
          <p className="text-muted-foreground">Adds up what each party was paid or credited in the year, section by section, and lists only what doesn't comply: TDS not deducted or short,
            wrong section, TDS on GST, payments without a bill or party ledger, provisions without TDS and missing PANs. Nothing in {s?.source === 'tally' ? 'Tally' : 'Zoho'} is changed.</p>
          {s && (
            <ul className="space-y-1 text-xs">
              <li className="flex items-center gap-1.5">{s.payer.missing ? <AlertTriangle className="h-3.5 w-3.5 text-danger" /> : <CheckCircle2 className="h-3.5 w-3.5 text-primary" />}
                {s.payer.missing ?? `Deductor: ${s.payer.kinds[s.payer.kind ?? ''] ?? ''}`}</li>
              <li className="flex items-center gap-1.5">{s.confirmed ? <CheckCircle2 className="h-3.5 w-3.5 text-primary" /> : <AlertTriangle className="h-3.5 w-3.5" />}
                {mapped} of {s.ledgers.length} ledgers mapped to a section, {s.confirmed ? `confirmed by ${s.confirmed.by} on ${fmtDate(s.confirmed.at)}` : 'not yet confirmed by a firm admin'}</li>
            </ul>
          )}
          {s?.lock && (
            <div className="space-y-2 rounded-md border border-border bg-muted/40 p-3">
              <div className="flex items-center gap-1.5"><Lock className="h-4 w-4" /> FY {s.fy} is finalised by {s.lock.by} on {fmtDate(s.lock.at)}. <Link className="text-primary hover:underline" to={`/income-tax/tds/${s.lock.run_id}`}>Open it</Link></div>
              {s.can_confirm && <div className="flex gap-2"><Input className="max-w-md" value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Reason for unlocking" aria-label="Reason for unlocking" />
                <Button size="sm" variant="outline" disabled={!reason.trim() || unlock.isPending} onClick={() => unlock.mutate()}>Unlock</Button></div>}
            </div>
          )}
          <div className="flex gap-2">
            <Button disabled={!s || !!s.payer.missing || !!s.lock || !can('compliance:prepare') || start.isPending} onClick={() => { setErr(''); start.mutate() }}>
              <Play className="h-4 w-4" /> {start.isPending ? 'Starting…' : `Run TDS check for FY ${fyLabel(year)}`}</Button>
            <Button variant="outline" onClick={onSetup}>Open setup</Button>
          </div>
          {(err || setup.error) && <p className="text-danger">{err || (setup.error as Error).message}</p>}
        </CardContent>
      </Card>
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className={HEAD}><tr><th className={TH}>Year</th><th className={TH}>Status</th><th className={cn(TH, 'text-right')}>Deviations</th><th className={cn(TH, 'text-right')}>TDS shortfall</th><th className={TH}>Run</th></tr></thead>
          <tbody>
            {runs.data?.length === 0 && <tr><td colSpan={5} className="px-3 py-6 text-muted-foreground">No TDS checks run yet.</td></tr>}
            {runs.data?.map((r) => (
              <tr key={r.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-3 py-2.5 font-medium"><Link className="hover:underline" to={`/income-tax/tds/${r.id}`}>FY {fyLabel(Number(r.period_from.slice(0, 4)))}</Link><div className="text-xs font-normal text-muted-foreground">{r.org_name}</div></td>
                <td className="px-3 py-2.5"><StatusBadge r={r as RunT} /></td>
                <td className="px-3 py-2.5 text-right tabular-nums">{Object.values(r.stats.checks ?? {}).reduce((n, c) => n + c.count, 0)}</td>
                <td className="px-3 py-2.5 text-right tabular-nums">{money((r.stats.tds_summary ?? []).reduce((n, x) => n + x.shortfall, 0))}</td>
                <td className="px-3 py-2.5 text-xs text-muted-foreground">{fmtDateTime(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

// ---- setup: who deducts, ledgers, party exceptions --------------------------------------------------
function Setup({ orgId, fy }: { orgId: number; fy: string }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const q = useSetup(orgId, fy)
  const [led, setLed] = useState<Record<string, string>>({})
  const [tds, setTds] = useState<Record<string, string>>({})
  const [parties, setParties] = useState<PartyT[]>([])
  const [payer, setPayer] = useState<{ kind: string | null; turnover: string; nature: 'business' | 'profession' }>({ kind: null, turnover: '', nature: 'business' })
  const [find, setFind] = useState('')
  const [show, setShow] = useState<'all' | 'mapped' | 'none'>('mapped')
  const [msg, setMsg] = useState('')
  const [dirty, setDirty] = useState(false)
  const s = q.data
  const load = (d: SetupT) => {
    setLed(Object.fromEntries(d.ledgers.map((l) => [l.name, l.section])))
    setTds(Object.fromEntries(d.tds_ledgers.filter((l) => l.on).map((l) => [l.name, l.family])))
    setParties(d.parties)
    setPayer({ kind: d.payer.kind, turnover: d.payer.turnover === null ? '' : String(d.payer.turnover), nature: d.payer.nature })
    setDirty(false)
  }
  useEffect(() => { if (s && !dirty) load(s) }, [s]) // eslint-disable-line react-hooks/exhaustive-deps
  const done = (m: string) => (d: SetupT) => { qc.setQueryData(['tds-setup', orgId, fy], d); qc.invalidateQueries({ queryKey: ['tds-setup'] }); load(d); setMsg(m) }
  const save = useMutation({
    mutationFn: () => api<SetupT>(`/api/orgs/${orgId}/tds-setup`, { method: 'PUT', body: { fy, ledgers: led, tds, parties,
      payer: { kind: payer.kind, turnover: payer.turnover === '' ? null : Number(payer.turnover), nature: payer.nature } } }),
    onSuccess: done('Saved. The next run uses this setup.'), onError: (e: Error) => setMsg(e.message),
  })
  const confirm = useMutation({
    mutationFn: () => api<SetupT>(`/api/orgs/${orgId}/tds-setup/confirm`, { body: { fy } }),
    onSuccess: done('Mapping confirmed.'), onError: (e: Error) => setMsg(e.message),
  })
  const rows = useMemo(() => (s?.ledgers ?? []).filter((l) => l.name.toLowerCase().includes(find.toLowerCase())
    && (show === 'all' || (show === 'mapped') === !!(led[l.name] || (show === 'mapped' && l.suggested)))), [s, find, show, led])
  if (q.error) return <p className="text-sm text-danger">{(q.error as Error).message}</p>
  if (!s) return <p className="text-sm text-muted-foreground">Loading…</p>
  const edit = can('compliance:prepare')
  const touch = () => { setDirty(true); setMsg('') }
  const setParty = (i: number, p: Partial<PartyT>) => { touch(); setParties(parties.map((x, j) => (j === i ? { ...x, ...p } : x))) }
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>Who deducts</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          <div className="flex flex-wrap items-end gap-3">
            <div><Label>The client is</Label><Select className="w-72" value={payer.kind ?? ''} disabled={!edit} onChange={(e) => { touch(); setPayer({ ...payer, kind: e.target.value || null }) }} aria-label="The client is">
              <option value="">Pick one</option>{Object.entries(s.payer.kinds).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></div>
            <div><Label>{payer.kind === 'company' || payer.kind === 'firm' ? 'Last year\'s turnover, for 194Q only (optional)' : `Turnover of the year before FY ${fy}`}</Label><Input className="w-72" type="number" min={0} value={payer.turnover} disabled={!edit} onChange={(e) => { touch(); setPayer({ ...payer, turnover: e.target.value }) }} aria-label="Last year's turnover" /></div>
            {payer.kind === 'individual' && <div><Label>From</Label><Select value={payer.nature} disabled={!edit} onChange={(e) => { touch(); setPayer({ ...payer, nature: e.target.value as 'business' | 'profession' }) }} aria-label="Business or profession">
              <option value="business">Business (limit 1 crore)</option><option value="profession">Profession (limit 50 lakh)</option></Select></div>}
          </div>
          <p className="text-xs text-muted-foreground">{payer.kind === 'company' || payer.kind === 'firm'
            ? 'Companies, firms and LLPs deduct TDS whatever their turnover. It is used only for purchases of goods under 194Q, which apply when last year\'s turnover was over 10 crore. Leave it empty if 194Q doesn\'t apply.'
            : 'An individual or HUF deducts only if last year\'s turnover was above the limit. Purchases of goods come under 194Q when it was over 10 crore.'}</p>
        </CardContent>
      </Card>

      <Card>
        <CardHeader className="flex-wrap gap-2">
          <CardTitle>Ledgers and their section</CardTitle>
          {s.confirmed && !dirty ? <Badge tone="high">Confirmed by {s.confirmed.by}, {fmtDate(s.confirmed.at)}</Badge> : <Badge tone="medium">Not confirmed</Badge>}
        </CardHeader>
        <CardContent className="space-y-2">
          <p className="text-xs text-muted-foreground">Sections are suggested from ledger names. Staff correct them; a firm admin confirms. Ledgers left at “No TDS” are not checked.</p>
          <div className="flex flex-wrap gap-2">
            <Input className="max-w-xs" placeholder="Find a ledger" value={find} onChange={(e) => setFind(e.target.value)} aria-label="Find a ledger" />
            <Select className="w-56" value={show} onChange={(e) => setShow(e.target.value as typeof show)} aria-label="Show">
              <option value="mapped">With a section</option><option value="none">Without a section</option><option value="all">All ledgers</option></Select>
          </div>
          <div className="max-h-[28rem] overflow-auto rounded-md border border-border">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted text-left text-xs text-muted-foreground"><tr><th className={TH}>Ledger</th><th className={TH}>Type</th><th className={TH}>Section</th></tr></thead>
              <tbody>
                {rows.length === 0 && <tr><td colSpan={3} className="px-3 py-6 text-muted-foreground">{s.ledgers.length ? 'No ledger matches.' : `No ledgers yet: run Sync from ${s.source === 'tally' ? 'Tally' : 'Zoho'} first.`}</td></tr>}
                {rows.map((l) => (
                  <tr key={l.name} className="border-t border-border">
                    <td className="px-3 py-1.5">{l.name}</td><td className="px-3 py-1.5 text-xs text-muted-foreground">{l.type}</td>
                    <td className="px-3 py-1.5"><Select className="min-w-72" value={led[l.name] ?? ''} disabled={!edit} onChange={(e) => { touch(); setLed({ ...led, [l.name]: e.target.value }) }} aria-label={`Section for ${l.name}`}>
                      <option value="">No TDS</option>{s.sections.map((x) => <option key={x.code} value={x.code}>{x.old} · {x.about}</option>)}</Select></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>TDS ledgers</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          <p className="text-xs text-muted-foreground">The ledgers TDS deducted from others is credited to. If a ledger is for one section, say which, so TDS under the wrong section is caught.</p>
          {s.tds_ledgers.length === 0 && <p className="text-sm text-muted-foreground">No ledger looks like a TDS ledger.</p>}
          {s.tds_ledgers.map((l) => (
            <div key={l.name} className="flex flex-wrap items-center gap-2 text-sm">
              <label className="flex w-80 items-center gap-2"><input type="checkbox" disabled={!edit} checked={l.name in tds} onChange={(e) => { touch(); const n = { ...tds }; if (e.target.checked) n[l.name] = l.family; else delete n[l.name]; setTds(n) }} />{l.name}</label>
              {l.name in tds && <Select className="w-40" value={tds[l.name]} disabled={!edit} onChange={(e) => { touch(); setTds({ ...tds, [l.name]: e.target.value }) }} aria-label={`Section of ${l.name}`}>
                {s.families.map((f) => <option key={f} value={f}>{f === 'any' ? 'Any section' : f}</option>)}</Select>}
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Party exceptions</CardTitle></CardHeader>
        <CardContent className="space-y-2">
          <p className="text-xs text-muted-foreground">Lower-deduction certificates, transporters who gave their PAN and declaration, and parties exempt from TDS.</p>
          <datalist id="tds-parties">{s.party_names.map((n) => <option key={n} value={n} />)}</datalist>
          {parties.map((p, i) => (
            <div key={i} className="flex flex-wrap items-center gap-2">
              <Input className="w-56" list="tds-parties" placeholder="Party" value={p.party} disabled={!edit} onChange={(e) => setParty(i, { party: e.target.value })} aria-label="Party" />
              <Select className="w-44" value={p.rule} disabled={!edit} onChange={(e) => setParty(i, { rule: e.target.value as PartyT['rule'] })} aria-label="Rule"><option value="exempt">No TDS</option><option value="lower">Lower rate</option></Select>
              {p.rule === 'lower' && <Input className="w-24" type="number" step="0.01" min={0} placeholder="Rate %" value={p.rate ?? ''} disabled={!edit} onChange={(e) => setParty(i, { rate: e.target.value === '' ? null : Number(e.target.value) })} aria-label="Rate" />}
              <Select className="w-40" value={p.section} disabled={!edit} onChange={(e) => setParty(i, { section: e.target.value })} aria-label="Section"><option value="">All sections</option>{s.sections.map((x) => <option key={x.code} value={x.code}>{x.code}</option>)}</Select>
              <Input className="w-40" type="date" value={p.from ?? ''} disabled={!edit} onChange={(e) => setParty(i, { from: e.target.value || null })} aria-label="From" />
              <Input className="w-40" type="date" value={p.to ?? ''} disabled={!edit} onChange={(e) => setParty(i, { to: e.target.value || null })} aria-label="To" />
              <Input className="w-56" placeholder="Certificate no. or reason" value={p.note} disabled={!edit} onChange={(e) => setParty(i, { note: e.target.value })} aria-label="Note" />
              {edit && <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Remove" onClick={() => { touch(); setParties(parties.filter((_, j) => j !== i)) }}><X className="h-4 w-4" /></button>}
            </div>
          ))}
          {edit && <Button size="sm" variant="outline" onClick={() => { touch(); setParties([...parties, { party: '', rule: 'exempt', section: '', rate: null, from: null, to: null, note: '' }]) }}><Plus className="h-4 w-4" /> Add a party</Button>}
        </CardContent>
      </Card>

      <div className="flex flex-wrap items-center gap-3">
        {edit && <Button disabled={save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save setup'}</Button>}
        {s.can_confirm && <Button variant="outline" disabled={dirty || !!s.confirmed || confirm.isPending || !s.ledgers.length} onClick={() => confirm.mutate()}><CheckCircle2 className="h-4 w-4" /> Confirm mapping</Button>}
        <span className="text-sm">{msg || (dirty ? 'Unsaved changes' : '')}</span>
      </div>
    </div>
  )
}

// ---- limits and rates --------------------------------------------------------------------------------
function Rates() {
  const qc = useQueryClient()
  const q = useQuery<{ rows: RateT[]; can_edit: boolean }>({ queryKey: ['tds-rates'], queryFn: () => api('/api/tds-rates') })
  const [own, setOwn] = useState<RateT[]>([])
  const [msg, setMsg] = useState('')
  useEffect(() => { if (q.data) setOwn(q.data.rows.filter((r) => r.own)) }, [q.data])
  const save = useMutation({
    mutationFn: () => api('/api/tds-rates', { method: 'PUT', body: { rows: own.map(({ section, from, single, limit, period, ind, other, excess }) => ({ section, from, single, limit, period, ind, other, excess })) } }),
    onSuccess: (d) => { qc.setQueryData(['tds-rates'], d); setMsg('Saved. The next run uses these rates.') }, onError: (e: Error) => setMsg(e.message),
  })
  if (!q.data) return <p className="text-sm text-muted-foreground">Loading…</p>
  const edit = q.data.can_edit
  const set = (i: number, p: Partial<RateT>) => setOwn(own.map((r, j) => (j === i ? { ...r, ...p } : r)))
  const n = (v: number | null) => (v === null ? '' : v.toLocaleString('en-IN'))
  const num = (i: number, k: 'single' | 'limit' | 'ind' | 'other', l: string) => (
    <Input className="w-28" type="number" min={0} step="0.01" value={own[i][k] ?? ''} aria-label={l} onChange={(e) => set(i, { [k]: e.target.value === '' ? (k === 'single' ? null : 0) : Number(e.target.value) })} />)
  const codes = [...new Map(q.data.rows.map((r) => [r.section, r.about])).entries()]
  return (
    <Card>
      <CardHeader><CardTitle>Limits and rates</CardTitle><span className="text-xs text-muted-foreground">For every client of the firm</span></CardHeader>
      <CardContent className="space-y-3">
        <p className="text-xs text-muted-foreground">The row with the latest start date on or before an entry's date applies. When a Budget changes a limit or rate, {edit ? 'add a row with its start date' : 'a firm admin adds a row here'}. TDS is due once the limit is crossed, not when it is reached.</p>
        <div className="overflow-x-auto rounded-md border border-border">
          <table className="w-full text-sm">
            <thead className={HEAD}><tr><th className={TH}>Section</th><th className={TH}>From</th><th className={cn(TH, 'text-right')}>One sum over</th><th className={cn(TH, 'text-right')}>Total over</th><th className={cn(TH, 'text-right')}>Individual/HUF %</th><th className={cn(TH, 'text-right')}>Others %</th></tr></thead>
            <tbody>
              {q.data.rows.filter((r) => !r.own).map((r) => (
                <tr key={r.section + r.from} className="border-t border-border">
                  <td className="px-3 py-1.5"><b className="font-medium">{r.cite}</b> <span className="text-muted-foreground">{r.about}</span></td><td className="whitespace-nowrap px-3 py-1.5">{fmtDate(r.from)}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{n(r.single)}</td><td className="whitespace-nowrap px-3 py-1.5 text-right tabular-nums">{r.limit ? `${n(r.limit)} a ${r.period}` : 'no limit'}{r.excess ? ', on the excess' : ''}</td>
                  <td className="px-3 py-1.5 text-right tabular-nums">{r.section === '192' ? 'slab' : r.ind}</td><td className="px-3 py-1.5 text-right tabular-nums">{r.section === '192' ? '' : r.other}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {own.length > 0 && <div className="text-sm font-medium">Added by your firm</div>}
        {own.map((r, i) => edit ? (
          <div key={i} className="flex flex-wrap items-end gap-2">
            <div><Label>Section</Label><Select className="w-72" value={r.section} onChange={(e) => set(i, { section: e.target.value })} aria-label="Section">{codes.map(([c, a]) => <option key={c} value={c}>{c} · {a}</option>)}</Select></div>
            <div><Label>From</Label><Input className="w-40" type="date" value={r.from} onChange={(e) => set(i, { from: e.target.value })} aria-label="From" /></div>
            <div><Label>One sum over</Label>{num(i, 'single', 'One sum over')}</div><div><Label>Total over</Label>{num(i, 'limit', 'Total over')}</div>
            <div><Label>In a</Label><Select value={r.period} onChange={(e) => set(i, { period: e.target.value as RateT['period'] })} aria-label="Period"><option value="year">year</option><option value="month">month</option></Select></div>
            <div><Label>Individual/HUF %</Label>{num(i, 'ind', 'Individual or HUF rate')}</div><div><Label>Others %</Label>{num(i, 'other', 'Others rate')}</div>
            <button className="mb-2 cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Remove" onClick={() => setOwn(own.filter((_, j) => j !== i))}><X className="h-4 w-4" /></button>
          </div>
        ) : <div key={i} className="text-sm">{r.cite} {r.about}: from {fmtDate(r.from)}, over {n(r.limit)} a {r.period}, {r.ind}% / {r.other}%</div>)}
        {edit && <div className="flex items-center gap-2">
          <Button size="sm" variant="outline" onClick={() => { const b = q.data!.rows[0]; setOwn([...own, { ...b, from: `${fyNow() + 1}-04-01`, own: true }]) }}><Plus className="h-4 w-4" /> Add a row</Button>
          <Button size="sm" disabled={save.isPending} onClick={() => { setMsg(''); save.mutate() }}>{save.isPending ? 'Saving…' : 'Save'}</Button>
          {msg && <span className="text-xs">{msg}</span>}</div>}
      </CardContent>
    </Card>
  )
}

// ---- one run ------------------------------------------------------------------------------------------
export function TdsRunPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [tab, setTab] = useState('')
  const [section, setSection] = useState('')
  const [find, setFind] = useState('')
  const [hide, setHide] = useState(false)
  const [err, setErr] = useState('')
  const q = useQuery<TdsRunT>({
    queryKey: ['audit-run', id], queryFn: () => api(`/api/audit-runs/${id}`),
    refetchInterval: (s) => (s.state.data?.status === 'running' ? 1500 : false),
  })
  const r = q.data
  const rerun = useMutation({
    mutationFn: () => api<RunT>(`/api/clients/${r!.client_id}/audit-runs`, { body: { org_id: r!.org_id, area: 'income_tax', period_from: r!.period_from, period_to: r!.period_to } }),
    onSuccess: (n) => nav(`/income-tax/tds/${n.id}`), onError: (e: Error) => setErr(e.message),
  })
  const lock = useMutation({
    mutationFn: () => api(`/api/audit-runs/${id}/tds-lock`, { method: 'POST' }),
    onSuccess: () => { setErr(''); qc.invalidateQueries({ queryKey: ['audit-run', id] }); qc.invalidateQueries({ queryKey: ['tds-setup'] }) }, onError: (e: Error) => setErr(e.message),
  })
  const del = useMutation({
    mutationFn: () => api(`/api/audit-runs/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['audit-runs'] }); nav('/income-tax/tds') }, onError: (e: Error) => setErr(e.message),
  })
  if (q.error) return <p className="text-sm text-danger">{(q.error as Error).message}</p>
  if (!r) return <p className="text-sm text-muted-foreground">Loading…</p>
  const st = r.stats
  const check = r.checks.find((c) => c.code === tab) ?? r.checks.find((c) => c.count) ?? r.checks[0]
  const sum = st.tds_summary ?? []
  const ready = r.status === 'ready' || r.status === 'partial'
  const edit = can('compliance:prepare') && !r.lock
  const rows = r.findings.filter((f) => f.check === check.code && (!hide || !f.reviewed) && (!section || !f.data.section || f.data.section === section)
    && (!find || [f.data.party, f.doc_no, f.data.account, f.data.text].some((x) => String(x ?? '').toLowerCase().includes(find.toLowerCase()))))
  const tot = (k: 'amount' | 'liable' | 'due' | 'deducted' | 'shortfall' | 'disallow' | 'flags') => sum.reduce((n, x) => n + x[k], 0)
  const R = 'px-3 py-2 text-right tabular-nums'
  return (
    <div className="mx-auto max-w-[90rem] space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/income-tax/tds" className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3 w-3" /> TDS check</Link>
          <h1 className="flex items-center gap-2 text-xl font-semibold">TDS check · FY {fyLabel(Number(r.period_from.slice(0, 4)))} {r.lock && <Badge tone="high">Finalised by {r.lock.by}</Badge>}</h1>
          <p className="text-sm text-muted-foreground">{r.client_name} · {r.org_name} · entries up to {fmtDate(r.as_of)} · {st.source === ('tally' as string) ? 'vouchers read from Tally' : 'read from Zoho'} · run {fmtDateTime(r.created_at)}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {r.status !== 'running' && edit && !r.locked_run && <Button variant="outline" disabled={rerun.isPending} onClick={() => rerun.mutate()}><Play className="h-4 w-4" /> Run again</Button>}
          {r.status === 'ready' && edit && !r.locked_run && <Button variant="outline" disabled={lock.isPending} onClick={() => lock.mutate()}><Lock className="h-4 w-4" /> Finalise and lock</Button>}
          {ready && <Button onClick={() => download(`/api/audit-runs/${r.id}/excel`, `TDS check ${r.client_name} FY ${st.fy ?? ''}${r.lock ? '' : ' DRAFT'}.xlsx`).catch((e) => setErr(e.message))}><Download className="h-4 w-4" /> Download Excel</Button>}
        </div>
      </div>
      {err && <p className="text-sm text-danger">{err}</p>}
      {r.status === 'running' && <Card><CardContent className="space-y-2 p-4"><div className="text-sm">{r.job?.message ?? 'Starting…'}</div>
        <div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${r.job?.progress ?? 0}%` }} /></div></CardContent></Card>}
      {r.status === 'failed' && <Card><CardContent className="p-4 text-sm text-danger">The run failed: {st.error ?? r.job?.message}</CardContent></Card>}
      {r.status === 'partial' && <Note>Not everything could be read ({st.stopped}). Run again later to read the rest: limits may look uncrossed until then.</Note>}
      {ready && !st.mapping_confirmed && <Note>This run used a ledger mapping no firm admin has confirmed.</Note>}
      {(st.notes ?? []).map((n) => <Note key={n}>{n}</Note>)}
      {ready && (
        <>
          <Card className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className={HEAD}><tr><th className={TH}>Section</th><th className={cn(TH, 'text-right')}>Parties</th><th className={cn(TH, 'text-right')}>Amount before GST</th><th className={cn(TH, 'text-right')}>Liable to TDS</th>
                <th className={cn(TH, 'text-right')}>TDS due</th><th className={cn(TH, 'text-right')}>On the entries</th><th className={cn(TH, 'text-right')}>Shortfall</th><th className={cn(TH, 'text-right')}>Expense at risk (30%)</th><th className={cn(TH, 'text-right')}>Flags</th></tr></thead>
              <tbody>
                {sum.length === 0 && <tr><td colSpan={9} className="px-3 py-6 text-muted-foreground">No sums to a party were found on the ledgers mapped to a TDS section. Check the mapping in Setup before relying on this.</td></tr>}
                {sum.map((x) => (
                  <tr key={x.section} className="border-t border-border"><td className="px-3 py-2"><b className="font-medium">{x.cite}</b><div className="text-xs text-muted-foreground">{x.label}{x.code ? ` · payment code ${x.code}` : ''}</div></td>
                    <td className={R}>{x.parties}</td><td className={R}>{money(x.amount)}</td><td className={R}>{money(x.liable)}</td><td className={R}>{money(x.due)}</td><td className={R}>{money(x.deducted)}</td>
                    <td className={cn(R, x.shortfall > 0 && 'font-medium text-danger')}>{money(x.shortfall)}</td><td className={R}>{money(x.disallow)}</td><td className={R}>{x.flags}</td></tr>
                ))}
                {sum.length > 1 && <tr className="border-t border-border font-medium"><td className="px-3 py-2">Total</td><td /><td className={R}>{money(tot('amount'))}</td><td className={R}>{money(tot('liable'))}</td><td className={R}>{money(tot('due'))}</td>
                  <td className={R}>{money(tot('deducted'))}</td><td className={R}>{money(tot('shortfall'))}</td><td className={R}>{money(tot('disallow'))}</td><td className={R}>{tot('flags')}</td></tr>}
              </tbody>
            </table>
          </Card>
          <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-5">
            {r.checks.map((c) => {
              const s = st.checks?.[c.code] ?? { count: 0, amount: 0, tax: 0 }
              return <button key={c.code} onClick={() => { setTab(c.code); setSection('') }} className={cn('cursor-pointer rounded-lg border bg-card p-3 text-left shadow-sm', check.code === c.code ? 'border-primary ring-1 ring-primary' : 'border-border hover:border-primary/50')}>
                <div className="text-xs text-muted-foreground">{c.title}</div><div className={cn('text-2xl font-semibold tabular-nums', !s.count && 'text-muted-foreground')}>{s.count}</div>
                <div className="text-xs tabular-nums text-muted-foreground">{s.count ? `on ${money(s.amount)}` : 'none found'}{s.tax ? ` · TDS ${money(s.tax)}` : ''}</div></button>
            })}
          </div>
          <Card>
            <CardHeader className="flex-col items-start gap-1">
              <div className="flex w-full flex-wrap items-center justify-between gap-2"><CardTitle>{check.title}</CardTitle>
                <div className="flex flex-wrap items-center gap-2 text-xs font-normal">
                  <Input className="h-8 w-52 text-xs" placeholder="Find party, entry or ledger" value={find} onChange={(e) => setFind(e.target.value)} aria-label="Find" />
                  <Select className="h-8 w-56 text-xs" value={section} onChange={(e) => setSection(e.target.value)} aria-label="Section"><option value="">All sections</option>
                    {[...new Set(r.findings.filter((f) => f.check === check.code && f.data.section).map((f) => String(f.data.section)))].map((x) => <option key={x} value={x}>{x}</option>)}</Select>
                  <label className="flex items-center gap-1.5 text-muted-foreground"><input type="checkbox" checked={hide} onChange={(e) => setHide(e.target.checked)} /> Hide reviewed</label>
                </div></div>
              <p className="text-xs font-normal text-muted-foreground">{check.about}</p>
            </CardHeader>
            <div className="overflow-x-auto"><table className="w-full text-sm">
              <thead className={HEAD}><tr>{check.columns.map((c) => <th key={c.key} className={cn('whitespace-nowrap px-3 py-2 font-medium', c.type === 'money' && 'text-right')}>{c.label}</th>)}<th className={TH}>Reviewed</th><th className={TH}>Remark</th></tr></thead>
              <tbody>
                {rows.length === 0 && <tr><td colSpan={check.columns.length + 2} className="px-3 py-6 text-muted-foreground">{check.count ? 'Nothing matches the filters.' : 'No deviations found.'}</td></tr>}
                {rows.map((f) => <FindingRow key={f.id} f={f} cols={check.columns} zohoUrl={st.zoho_url ?? null} runId={r.id} edit={edit} />)}
              </tbody></table></div>
          </Card>
          <p className="text-xs text-muted-foreground">{st.docs?.entries ?? 0} entries read.{st.carried ? ` ${st.carried} reviews carried over from the last run.` : ''}</p>
        </>
      )}
      {r.status !== 'running' && edit && <div className="flex justify-end"><button className="cursor-pointer text-xs text-muted-foreground hover:text-danger" onClick={() => del.mutate()}>Delete this run</button></div>}
    </div>
  )
}
