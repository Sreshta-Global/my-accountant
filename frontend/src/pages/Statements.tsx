import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, BarChart3, Check, CheckCircle2, Download, FileSpreadsheet, Lock, Plus, RefreshCw, Trash2, Unlock, X } from 'lucide-react'
import { Fragment, useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { FileDrop } from '@/components/FileDrop'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime } from '@/lib/utils'

// ---- types ------------------------------------------------------------------------------------------
type Signatory = { name: string; designation: string; din: string; share: string | number | null; current_ledger: string | null; drawings_ledger: string | null }
type Profile = { id_no: string; id_label: string; address: string; auditor: { firm?: string; frn?: string; name?: string; designation?: string; membership_no?: string }
  signatories: Signatory[] }
type EntityT = { client_id: number; name: string; entity_type: string | null; small_company: boolean; format: string | null; can_edit: boolean
  types: { value: string; label: string; format: string }[]; profile: Profile }
type Issue = { kind: string; text: string }
type TbT = { id: number; which: 'cur' | 'pri'; status: 'pending' | 'active'; source: 'zoho' | 'upload'; filename: string | null; ledgers: number
  totals: { debit: string; credit: string; difference: string }; issues: Issue[]; created_at: string; period_to: string | null }
type Settings = { layout?: 'vertical' | 't'; unit?: number; profit_to?: string | null; opening_stock?: { cur?: string | null; pri?: string | null }
  sign?: { udin?: string; place?: string; date?: string } }
type SetT = { id: number; client_id: number; org_id: number; org_name: string | null; period_from: string; period_to: string
  prior_from: string | null; prior_to: string | null; settings: Settings; status: 'draft' | 'final'; created_at: string
  finalised_at: string | null; tb: { cur: TbT | null; pri: TbT | null } }
type Row = { id: string; kind: 'section' | 'group' | 'line' | 'total' | 'subtotal' | 'blank'; label: string; no?: string; sched?: string; note?: number
  note_sched?: string
  calc?: string; cur: string; pri: string; level?: number }
type Stmt = { title: string; layout: 'vertical' | 't'; rows?: Row[]; left?: Row[]; right?: Row[]; left_title?: string; right_title?: string }
type LedgerLine = { key: string; name: string; cur: string; pri: string }
type Extra = { label: string; calc: string; coef: number; cur: string; pri: string }
type Sub = { sub: string; label: string; ledgers: LedgerLine[]; cur: string; pri: string }
type Head = { head: string; title: string; subs: Sub[]; extras: Extra[]; cur: string; pri: string }
type PartnerBlock = { name: string; share: string; lines: { label: string; ledger?: LedgerLine; calc?: string; cur: string; pri: string }[]; cur: string; pri: string }
type Sched = { code: string; no: number; title: string; heads: Head[]; extras: Extra[]; cur: string; pri: string; nature: 'bs' | 'pl'
  partners?: PartnerBlock[] }
type Result = { format: 'schedule3' | 'llp' | 'firm'; schedules: Sched[]; statements: { bs: Stmt; pl: Stmt }; unmapped: string[]
  warnings: string[]; checks: { tb_difference: Record<string, string>; bs_difference: Record<string, string>; unmapped: number }
  calc: Record<string, Record<string, any>>; unit: number; profit_head: string }
type Suggestion = { sub: string; score: number; why: string }
type Ledger = { key: string; name: string; code: string | null; type: string | null; group: string | null; zoho_id: string | null
  in_coa: boolean | null; tb: string; adj: string; cur: string; pri: string; sub: string | null; mapped: boolean; sub_allowed: boolean | null
  suggestion: Suggestion | null }
type AdjT = { id: number; entry_no: number; date: string; narration: string; lines: { name: string; debit: string | null; credit: string | null }[]; by: string | null }
type DetailT = SetT & { pending: { cur: TbT | null; pri: TbT | null }; can_prepare: boolean; adjustments: AdjT[]; ledgers: Ledger[]
  result: Result | null; client: { id: number; name: string; entity_type: string | null; format: string | null; entity_label: string } }
type CatalogT = { subs: { code: string; label: string; head: string; head_title: string; nature: string }[]; units: { value: number; label: string }[] }

const ZERO = (v: string | number | null | undefined) => !v || Number(v) === 0
function fyNow() {
  const d = new Date()
  return d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1
}
const fyLabel = (y: number) => `${y}-${String(y + 1).slice(2)}`

function amount(v: string | number | null | undefined, unit = 1) {
  if (v === null || v === undefined || v === '') return ''
  const n = Number(v) / unit
  if (n === 0) return '–'
  const s = Math.abs(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return n < 0 ? `(${s})` : s
}

function Modal({ title, children, onClose, actions, wide }: { title: string; children: React.ReactNode; onClose: () => void; actions?: React.ReactNode; wide?: boolean }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className={cn('flex max-h-[85vh] w-full flex-col rounded-lg border border-border bg-card shadow-xl', wide ? 'max-w-5xl' : 'max-w-2xl')}>
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <h2 className="text-base font-semibold">{title}</h2>
          <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 py-3 text-sm">{children}</div>
        {actions && <div className="flex justify-end gap-2 border-t border-border px-4 py-3">{actions}</div>}
      </div>
    </div>
  )
}

// ---- the nature of the entity ----------------------------------------------------------------------
function EntityCard({ clientId }: { clientId: number }) {
  const qc = useQueryClient()
  const { data } = useQuery<EntityT>({ queryKey: ['fs-entity', clientId], queryFn: () => api(`/api/clients/${clientId}/entity`) })
  const [edit, setEdit] = useState(false)
  const [picked, setType] = useState<string | null>(null)
  const [tick, setSmall] = useState<boolean | null>(null)
  const [ask, setAsk] = useState(false)
  const [err, setErr] = useState('')
  if (!data) return null
  const type = picked ?? data.entity_type ?? ''
  const small = tick ?? data.small_company
  const label = data.types.find((t) => t.value === data.entity_type)?.label
  const chosen = data.types.find((t) => t.value === type)
  const save = async () => {
    setErr('')
    try {
      await api(`/api/clients/${clientId}/entity`, { method: 'PUT', body: { entity_type: type, small_company: small } })
      setAsk(false); setEdit(false)
      qc.invalidateQueries({ queryKey: ['fs-entity'] })
      qc.invalidateQueries({ queryKey: ['fs-set'] })
    } catch (e: any) { setErr(e.message); setAsk(false) }
  }
  const FORMAT: Record<string, string> = {
    schedule3: 'Schedule III (Division I) Balance Sheet and Statement of Profit and Loss, with notes to accounts.',
    llp: 'LLP format (Partners\' funds, as in Form 8 and the ICAI technical guide), with notes to accounts.',
    firm: 'Trading and Profit and Loss Account and Balance Sheet in the usual Indian form (T-form or vertical), with schedules. No notes to accounts.',
  }
  if (data.entity_type && !edit) {
    return (
      <div className="flex flex-wrap items-center gap-2 rounded-md border border-border bg-card px-3 py-2 text-sm">
        <span className="text-muted-foreground">Nature of entity:</span><span className="font-medium">{label}</span>
        {data.small_company && <Badge>Small company</Badge>}
        <span className="text-xs text-muted-foreground">{FORMAT[data.format ?? '']}</span>
        {data.can_edit && <Button size="sm" variant="ghost" className="ml-auto" onClick={() => setEdit(true)}>Change</Button>}
      </div>
    )
  }
  return (
    <div className="space-y-2 rounded-md border border-warning/50 bg-warning/10 px-3 py-2 text-sm">
      <div className="flex items-start gap-2 font-medium"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <span>{data.entity_type ? `Change the nature of ${data.name}?` : `Pick the nature of ${data.name}. The format of its financial statements depends on it, so the app never guesses it.`}</span>
      </div>
      {data.can_edit ? (
        <>
          <div className="flex flex-wrap items-center gap-2">
            <Select className="h-8 w-72 text-xs" value={type} onChange={(e) => setType(e.target.value)} aria-label="Nature of entity">
              <option value="">Pick…</option>
              {data.types.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
            </Select>
            {chosen?.format === 'schedule3' && (
              <label className="flex items-center gap-1.5 text-xs"><input type="checkbox" checked={small} onChange={(e) => setSmall(e.target.checked)} />
                Small company (Sec 2(85)): cash flow statement not needed</label>
            )}
            <Button size="sm" disabled={!type} onClick={() => setAsk(true)}>Save</Button>
            {data.entity_type && <Button size="sm" variant="ghost" onClick={() => setEdit(false)}>Cancel</Button>}
          </div>
          {chosen && <div className="text-xs text-muted-foreground">{FORMAT[chosen.format]}</div>}
          {ask && (
            <div className="flex flex-wrap items-center gap-2 text-xs">
              <span>Save {data.name} as a {chosen?.label.toLowerCase()}? Statements not yet final will be redrawn in that format.</span>
              <Button size="sm" variant="outline" onClick={() => setAsk(false)}>Cancel</Button>
              <Button size="sm" onClick={save}>Yes, save it</Button>
            </div>
          )}
        </>
      ) : <div className="text-xs">Ask a firm admin to set it.</div>}
      {err && <div className="text-xs text-danger">{err}</div>}
    </div>
  )
}

// ---- the home: entity, new set, list ----------------------------------------------------------------
export function StatementsPage() {
  const none = useNoBooks()
  const { client, org, can } = useAuth()
  const nav = useNavigate()
  const [mode, setMode] = useState<'fy' | 'custom'>('fy')
  const [fy, setFy] = useState(fyNow() - 1)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [err, setErr] = useState('')
  const sets = useQuery<SetT[]>({ queryKey: ['fs-sets', client?.id], queryFn: () => api(`/api/clients/${client!.id}/fs-sets`), enabled: !!client })
  const entity = useQuery<EntityT>({ queryKey: ['fs-entity', client?.id], queryFn: () => api(`/api/clients/${client!.id}/entity`), enabled: !!client })
  const create = useMutation({
    mutationFn: () => {
      const body = mode === 'fy' ? { period_from: `${fy}-04-01`, period_to: `${fy + 1}-03-31` } : { period_from: from, period_to: to }
      return api<SetT>(`/api/clients/${client!.id}/fs-sets`, { body: { org_id: org!.id, ...body } })
    },
    onSuccess: (s) => nav(`/statements/${s.id}`),
    onError: (e: Error) => setErr(e.message),
  })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!can('statements:view')) return <p className="text-sm text-muted-foreground">You do not have Financial statements access for {client.name}. Ask a firm admin.</p>
  const years = Array.from({ length: 6 }, (_, i) => fyNow() - i)
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Financial statements</h1>
        <p className="text-sm text-muted-foreground">From {client.name}'s trial balance{none ? '' : ' in Zoho'}: sub-schedules, schedules, Balance Sheet and Profit and Loss with comparatives, every figure linked back to its ledgers.</p>
      </div>
      <EntityCard clientId={client.id} />
      {can('statements:prepare') && (
        <Card>
          <CardHeader><CardTitle>Prepare financial statements</CardTitle><span className="text-xs text-muted-foreground">{org?.name}</span></CardHeader>
          <CardContent className="space-y-3">
            <div className="flex flex-wrap items-end gap-3">
              <div>
                <Label>Period</Label>
                <Select className="w-44" value={mode} onChange={(e) => setMode(e.target.value as 'fy' | 'custom')}>
                  <option value="fy">Financial year</option><option value="custom">Other dates</option>
                </Select>
              </div>
              {mode === 'fy' ? (
                <div><Label>Year</Label>
                  <Select className="w-40" value={fy} onChange={(e) => setFy(Number(e.target.value))}>
                    {years.map((y) => <option key={y} value={y}>FY {fyLabel(y)}</option>)}
                  </Select></div>
              ) : (
                <>
                  <div><Label>From</Label><Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} /></div>
                  <div><Label>To</Label><Input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></div>
                </>
              )}
              <Button disabled={!entity.data?.entity_type || !org || (mode === 'custom' && (!from || !to)) || create.isPending} onClick={() => { setErr(''); create.mutate() }}>
                <Plus className="h-4 w-4" /> Start
              </Button>
            </div>
            <p className="text-xs text-muted-foreground">
              {mode === 'fy' ? `Comparatives: FY ${fyLabel(fy - 1)}. ` : 'Comparatives: the same dates a year earlier. '}
              Next you load both years' trial balances {none ? '(an Excel or CSV file)' : '(from Zoho, or Zoho\'s Trial Balance export)'}, confirm how each ledger maps, and add any year-end adjustments.
            </p>
            {!entity.data?.entity_type && <p className="text-xs text-danger">Set the nature of the entity first.</p>}
            {err && <p className="text-xs text-danger">{err}</p>}
          </CardContent>
        </Card>
      )}
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr><th className="px-4 py-2 font-medium">Period</th><th className="px-4 py-2 font-medium">Books</th><th className="px-4 py-2 font-medium">Trial balances</th>
              <th className="px-4 py-2 font-medium">Status</th><th className="px-4 py-2 font-medium">Started</th></tr>
          </thead>
          <tbody>
            {sets.data?.map((s) => (
              <tr key={s.id} className="cursor-pointer border-t border-border hover:bg-muted/40" onClick={() => nav(`/statements/${s.id}`)}>
                <td className="px-4 py-2 font-medium">{fmtDate(s.period_from)} – {fmtDate(s.period_to)}</td>
                <td className="px-4 py-2 text-xs text-muted-foreground">{s.org_name}</td>
                <td className="px-4 py-2 text-xs">{s.tb.cur ? 'This year ✓' : 'This year –'} · {s.tb.pri ? 'Last year ✓' : 'Last year –'}</td>
                <td className="px-4 py-2">{s.status === 'final' ? <Badge tone="high">Final</Badge> : <Badge tone="info">Draft</Badge>}</td>
                <td className="px-4 py-2 text-xs text-muted-foreground">{fmtDateTime(s.created_at)}</td>
              </tr>
            ))}
            {sets.data?.length === 0 && <tr><td colSpan={5} className="px-4 py-6 text-center text-sm text-muted-foreground">None yet.</td></tr>}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

// ---- one set ---------------------------------------------------------------------------------------------
type Tab = 'tb' | 'map' | 'adj' | 'bs' | 'pl' | 'notes'

export function StatementSetPage() {
  const { id } = useParams()
  const qc = useQueryClient()
  const { data: d, error } = useQuery<DetailT>({ queryKey: ['fs-set', Number(id)], queryFn: () => api(`/api/fs-sets/${id}`) })
  const [picked, setTab] = useState<Tab | null>(null)
  const [note, setNote] = useState<string | null>(null)
  const [ledger, setLedger] = useState<{ key: string; which: 'cur' | 'pri' } | null>(null)
  const [msg, setMsg] = useState('')
  const [ask, setAsk] = useState<'final' | 'reopen' | 'delete' | null>(null)
  const nav = useNavigate()
  const refresh = () => qc.invalidateQueries({ queryKey: ['fs-set', Number(id)] })
  // a set that is ready opens on the Balance Sheet; one still being prepared on the trial balance
  const tab: Tab = picked ?? (d && d.tb.cur && d.result && d.result.unmapped.length === 0 && !d.pending.cur && !d.pending.pri ? 'bs' : 'tb')
  useEffect(() => {
    if (tab === 'notes' && note) {
      const el = document.getElementById(`note-${note}`)
      el?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  }, [tab, note])
  if (error) return <p className="text-sm text-danger">{(error as Error).message}</p>
  if (!d) return <p className="text-sm text-muted-foreground">Loading…</p>
  const r = d.result
  const draft = d.status === 'draft'
  const edit = draft && d.can_prepare
  const unit = r?.unit ?? d.settings.unit ?? 1
  const wordNote = r?.format === 'schedule3' ? 'Note' : 'Schedule'
  const openNote = (code: string) => { setNote(code); setTab('notes') }
  const act = async (what: 'final' | 'reopen' | 'delete') => {
    setMsg('')
    try {
      if (what === 'delete') { await api(`/api/fs-sets/${d.id}`, { method: 'DELETE' }); nav('/statements'); return }
      await api(`/api/fs-sets/${d.id}/${what === 'final' ? 'finalise' : 'reopen'}`, { method: 'POST' })
      refresh()
    } catch (e: any) { setMsg(e.message) } finally { setAsk(null) }
  }
  const unmappedN = r?.unmapped.length ?? 0
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <Link to="/statements" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="h-4 w-4" /> Financial statements</Link>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{d.client.name}: {fmtDate(d.period_from)} – {fmtDate(d.period_to)}</h1>
          <p className="text-sm text-muted-foreground">{d.client.entity_label || 'Nature of entity not set'} · {d.org_name} · comparatives {d.prior_from ? `${fmtDate(d.prior_from)} – ${fmtDate(d.prior_to)}` : 'none'}
            {' · '}{draft ? <Badge tone="info">Draft</Badge> : <Badge tone="high">Final {d.finalised_at ? fmtDateTime(d.finalised_at) : ''}</Badge>}</p>
        </div>
        <div className="flex flex-wrap gap-2">
          {r && <Button variant="outline" onClick={() => download(`/api/fs-sets/${d.id}/excel`, `financial-statements-${d.period_to}.xlsx`).catch((e) => setMsg(e.message))}>
            <FileSpreadsheet className="h-4 w-4" /> Excel</Button>}
          {edit && <Button onClick={() => setAsk('final')} disabled={!d.tb.cur}><Lock className="h-4 w-4" /> Finalise</Button>}
          {!draft && d.can_prepare && <Button variant="outline" onClick={() => setAsk('reopen')}><Unlock className="h-4 w-4" /> Reopen</Button>}
          {edit && <Button variant="danger" size="icon" aria-label="Delete" title="Delete these statements" onClick={() => setAsk('delete')}><Trash2 className="h-4 w-4" /></Button>}
        </div>
      </div>
      {!d.client.entity_type && <EntityCard clientId={d.client.id} />}
      {msg && <p className="text-sm text-danger">{msg}</p>}
      {r && <SettingsBar d={d} r={r} edit={edit} onSaved={refresh} onError={setMsg} />}
      {r && d.client.entity_type && <ProfileCard d={d} fmt={r.format} edit={d.can_prepare} />}
      <Tabs value={tab} onChange={setTab} items={[
        { value: 'tb', label: 'Trial balance' },
        { value: 'map', label: 'Mapping', count: unmappedN || undefined },
        { value: 'adj', label: 'Adjustments', count: d.adjustments.length || undefined },
        { value: 'bs', label: 'Balance Sheet' },
        { value: 'pl', label: r?.format === 'firm' ? (d.settings.layout === 't' ? 'Trading and P&L' : 'Profit and Loss') : 'Profit and Loss' },
        { value: 'notes', label: r?.format === 'schedule3' ? 'Notes' : 'Schedules' },
      ]} />
      {tab === 'tb' && <TbTab d={d} edit={edit} onDone={refresh} />}
      {tab === 'map' && r && <MapTab d={d} r={r} edit={edit} onDone={refresh} onLedger={(key) => setLedger({ key, which: 'cur' })} />}
      {tab === 'adj' && <AdjTab d={d} edit={edit} onDone={refresh} />}
      {(tab === 'bs' || tab === 'pl') && r && (
        <div className="space-y-3">
          <Checks r={r} onMap={() => setTab('map')} />
          <StatementView s={tab === 'bs' ? r.statements.bs : r.statements.pl} unit={unit} d={d} which={tab} wordNote={wordNote} onNote={openNote} />
        </div>
      )}
      {tab === 'notes' && r && <NotesView r={r} unit={unit} d={d} wordNote={wordNote} onLedger={(key, which) => setLedger({ key, which })} />}
      {!r && tab !== 'tb' && tab !== 'adj' && <p className="text-sm text-muted-foreground">Set the nature of the entity to see the statements.</p>}
      {ledger && <LedgerModal sid={d.id} k={ledger.key} which={ledger.which} unit={1} onClose={() => setLedger(null)} />}
      {ask && (
        <Modal title={ask === 'final' ? 'Finalise these statements?' : ask === 'reopen' ? 'Reopen these statements?' : 'Delete these statements?'}
          onClose={() => setAsk(null)} actions={<>
            <Button variant="outline" onClick={() => setAsk(null)}>Cancel</Button>
            <Button variant={ask === 'delete' ? 'danger' : 'default'} onClick={() => act(ask)}>
              {ask === 'final' ? 'Yes, finalise' : ask === 'reopen' ? 'Yes, reopen' : 'Yes, delete'}</Button></>}>
          {ask === 'final' && <p>The figures are frozen as they are now, so later changes to the mapping or to Zoho don't alter them. The app refuses if any ledger is unmapped or the Balance Sheet doesn't tally.</p>}
          {ask === 'reopen' && <p>They go back to draft, worked out again from the trial balances, mappings and adjustments as they are now.</p>}
          {ask === 'delete' && <p>The trial balances loaded and the adjustments of these statements are removed from the app. The ledger mappings stay for the next time. Nothing in Zoho changes.</p>}
        </Modal>
      )}
    </div>
  )
}

// ---- what the statements print about the company: number, address, auditor, partners / directors ----
function ProfileCard({ d, fmt, edit }: { d: DetailT; fmt: Result['format']; edit: boolean }) {
  const qc = useQueryClient()
  const { data } = useQuery<EntityT>({ queryKey: ['fs-entity', d.client.id], queryFn: () => api(`/api/clients/${d.client.id}/entity`) })
  const [open, setOpen] = useState(false)
  const [p, setP] = useState<Profile | null>(null)
  const [err, setErr] = useState('')
  const [ok, setOk] = useState(false)
  useEffect(() => { if (data && !p) setP(data.profile) }, [data, p])
  if (!data || !p) return null
  const partners = fmt !== 'schedule3'
  const who = fmt === 'schedule3' ? 'Directors' : fmt === 'llp' ? 'Designated partners' : 'Partners / proprietor'
  const didLabel = fmt === 'llp' ? 'DPIN' : fmt === 'schedule3' ? 'DIN' : ''
  const chart = d.ledgers.filter((l) => l.in_coa !== false && (l.sub?.startsWith('pc_') || l.sub?.startsWith('cap_')))
  const setS = (i: number, k: keyof Signatory, v: any) => setP({ ...p, signatories: p.signatories.map((x, j) => (j === i ? { ...x, [k]: v } : x)) })
  const filled = !!(p.id_no || p.address || p.auditor.firm || p.signatories.length)
  const save = async () => {
    setErr(''); setOk(false)
    try {
      const body = { ...p, signatories: p.signatories.map((x) => ({ ...x, share: x.share === '' || x.share === null ? null : x.share })) }
      await api(`/api/clients/${d.client.id}/fs-profile`, { method: 'PUT', body })
      qc.invalidateQueries({ queryKey: ['fs-entity', d.client.id] }); qc.invalidateQueries({ queryKey: ['fs-set', d.id] }); setOk(true)
    } catch (e: any) { setErr(e.message) }
  }
  if (!open) return (
    <div className="flex items-center justify-between rounded-md border border-border bg-card px-3 py-2 text-sm">
      <span className="text-muted-foreground">{filled ? `Printed on the statements: ${[p.id_no && `${p.id_label} ${p.id_no}`, p.auditor.firm, `${p.signatories.length} signator${p.signatories.length === 1 ? 'y' : 'ies'}`].filter(Boolean).join(' · ')}`
        : `Add ${data.name}'s ${p.id_label}, address, auditor and ${who.toLowerCase()} to print them on the statements.`}</span>
      <Button size="sm" variant="outline" onClick={() => setOpen(true)}>{filled ? 'Edit details' : 'Add details'}</Button>
    </div>
  )
  return (
    <Card>
      <CardHeader><CardTitle>Details printed on the statements</CardTitle></CardHeader>
      <CardContent className="space-y-4 text-sm">
        <div className="grid gap-3 sm:grid-cols-3">
          <div><Label>{p.id_label}</Label><Input disabled={!edit} value={p.id_no} onChange={(e) => setP({ ...p, id_no: e.target.value })} /></div>
          <div className="sm:col-span-2"><Label>Registered address</Label><Input disabled={!edit} value={p.address} onChange={(e) => setP({ ...p, address: e.target.value })} /></div>
        </div>
        <div>
          <p className="mb-1 font-medium">Auditor</p>
          <div className="grid gap-3 sm:grid-cols-5">
            {([['firm', 'Firm name'], ['frn', 'FRN'], ['name', 'Signing partner / proprietor'], ['designation', 'Partner or Proprietor'], ['membership_no', 'Membership No.']] as const).map(([k, l]) => (
              <div key={k}><Label>{l}</Label><Input disabled={!edit} value={p.auditor[k] ?? ''} onChange={(e) => setP({ ...p, auditor: { ...p.auditor, [k]: e.target.value } })} /></div>
            ))}
          </div>
        </div>
        <div>
          <p className="mb-1 font-medium">{who}</p>
          {partners && <p className="mb-2 text-xs text-muted-foreground">With profit-sharing ratios that add up to 100%, the partners' current account schedule is drawn up partner by partner: each partner's own current account and drawings ledger, a share of any other, and their share of the profit. Ledgers come from the Chart of Accounts.</p>}
          <table className="w-full text-xs">
            <thead className="text-muted-foreground"><tr>
              <th className="px-1 py-1 text-left font-medium">Name</th><th className="px-1 py-1 text-left font-medium">Designation</th>
              {didLabel && <th className="px-1 py-1 text-left font-medium">{didLabel}</th>}
              {partners && <><th className="px-1 py-1 text-left font-medium">Share %</th><th className="px-1 py-1 text-left font-medium">Current account ledger</th><th className="px-1 py-1 text-left font-medium">Drawings ledger</th></>}
              <th /></tr></thead>
            <tbody>
              {p.signatories.map((x, i) => (
                <tr key={i}>
                  <td className="px-1 py-1"><Input className="h-8 text-xs" disabled={!edit} value={x.name} onChange={(e) => setS(i, 'name', e.target.value)} /></td>
                  <td className="px-1 py-1"><Input className="h-8 text-xs" disabled={!edit} value={x.designation} onChange={(e) => setS(i, 'designation', e.target.value)} /></td>
                  {didLabel && <td className="px-1 py-1"><Input className="h-8 w-28 text-xs" disabled={!edit} value={x.din} onChange={(e) => setS(i, 'din', e.target.value)} /></td>}
                  {partners && <>
                    <td className="px-1 py-1"><Input className="h-8 w-20 text-xs" disabled={!edit} value={x.share ?? ''} onChange={(e) => setS(i, 'share', e.target.value)} /></td>
                    {(['current_ledger', 'drawings_ledger'] as const).map((k) => (
                      <td key={k} className="px-1 py-1"><Select className="h-8 w-48 text-xs" disabled={!edit} value={x[k] ?? ''} onChange={(e) => setS(i, k, e.target.value || null)}>
                        <option value="">None</option>
                        {chart.map((l) => <option key={l.key} value={l.key}>{l.name}</option>)}
                      </Select></td>
                    ))}
                  </>}
                  <td className="px-1 py-1">{edit && <Button size="icon" variant="ghost" aria-label="Remove" onClick={() => setP({ ...p, signatories: p.signatories.filter((_, j) => j !== i) })}><Trash2 className="h-4 w-4" /></Button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {edit && <Button size="sm" variant="outline" className="mt-2" onClick={() => setP({ ...p, signatories: [...p.signatories, { name: '', designation: '', din: '', share: null, current_ledger: null, drawings_ledger: null }] })}>
            <Plus className="h-4 w-4" /> Add</Button>}
        </div>
        {err && <p className="text-danger">{err}</p>}
        {ok && <p className="text-success">Saved. The statements and the Excel use these details now.</p>}
        <div className="flex gap-2">
          {edit && <Button onClick={save}>Save details</Button>}
          <Button variant="ghost" onClick={() => setOpen(false)}>Close</Button>
        </div>
      </CardContent>
    </Card>
  )
}

function SettingsBar({ d, r, edit, onSaved, onError }: { d: DetailT; r: Result; edit: boolean; onSaved: () => void; onError: (m: string) => void }) {
  const cat = useQuery<CatalogT>({ queryKey: ['fs-catalog', r.format], queryFn: () => api(`/api/fs/catalog?fmt=${r.format}`) })
  const [os, setOs] = useState({ cur: d.settings.opening_stock?.cur ?? '', pri: d.settings.opening_stock?.pri ?? '' })
  const save = async (body: Record<string, any>) => {
    try { await api(`/api/fs-sets/${d.id}`, { method: 'PATCH', body }); onSaved() } catch (e: any) { onError(e.message) }
  }
  const needsOpening = r.warnings.some((w) => w.startsWith('Opening stock')) || d.settings.opening_stock?.cur || d.settings.opening_stock?.pri
  const [sg, setSg] = useState({ udin: d.settings.sign?.udin ?? '', place: d.settings.sign?.place ?? '', date: d.settings.sign?.date ?? '' })
  return (
    <div className="flex flex-wrap items-end gap-3 rounded-md border border-border bg-card px-3 py-2 text-xs">
      <div><Label>UDIN</Label>
        <Input className="h-8 w-48 text-xs" disabled={!edit} value={sg.udin} onChange={(e) => setSg({ ...sg, udin: e.target.value })} onBlur={() => save({ udin: sg.udin })} /></div>
      <div><Label>Place of signing</Label>
        <Input className="h-8 w-32 text-xs" disabled={!edit} value={sg.place} onChange={(e) => setSg({ ...sg, place: e.target.value })} onBlur={() => save({ sign_place: sg.place })} /></div>
      <div><Label>Date of signing</Label>
        <Input className="h-8 w-32 text-xs" disabled={!edit} placeholder="dd-mm-yyyy" value={sg.date} onChange={(e) => setSg({ ...sg, date: e.target.value })} onBlur={() => save({ sign_date: sg.date })} /></div>
      {r.format === 'firm' && (
        <div><Label>Layout</Label>
          <Select className="h-8 w-40 text-xs" disabled={!edit} value={d.settings.layout ?? 't'} onChange={(e) => save({ layout: e.target.value })}>
            <option value="t">Horizontal (T-form)</option><option value="vertical">Vertical</option>
          </Select></div>
      )}
      <div><Label>Amounts in</Label>
        <Select className="h-8 w-40 text-xs" disabled={!edit} value={d.settings.unit ?? 1} onChange={(e) => save({ unit: Number(e.target.value) })}>
          {cat.data?.units.map((u) => <option key={u.value} value={u.value}>{u.label}</option>)}
        </Select></div>
      {r.format !== 'schedule3' && (
        <div><Label>Profit goes to</Label>
          <Select className="h-8 w-52 text-xs" disabled={!edit} value={d.settings.profit_to ?? ''} onChange={(e) => save({ profit_to: e.target.value || null })}>
            <option value="">Default ({r.profit_head === 'partner_current' ? "partners' current accounts" : r.profit_head === 'capital' ? 'capital accounts' : 'reserves'})</option>
            <option value="partner_current">Partners' current accounts</option>
            <option value="capital">Capital accounts</option>
            <option value="reserves">Reserves</option>
          </Select></div>
      )}
      {needsOpening && (
        <>
          <div><Label hint="leave blank to take last year's closing">Opening stock this year</Label>
            <Input className="h-8 w-36 text-xs" disabled={!edit} value={os.cur} onChange={(e) => setOs({ ...os, cur: e.target.value })} onBlur={() => save({ opening_stock_cur: os.cur })} /></div>
          <div><Label>Opening stock last year</Label>
            <Input className="h-8 w-36 text-xs" disabled={!edit} value={os.pri} onChange={(e) => setOs({ ...os, pri: e.target.value })} onBlur={() => save({ opening_stock_pri: os.pri })} /></div>
        </>
      )}
    </div>
  )
}

function Checks({ r, onMap }: { r: Result; onMap: () => void }) {
  const diff = Object.entries(r.checks.bs_difference).filter(([, v]) => !ZERO(v))
  const warn = r.warnings.filter((w) => !w.startsWith('The Balance Sheet does not tally'))
  if (!r.unmapped.length && !diff.length && !warn.length) {
    return <div className="flex items-center gap-2 text-sm text-[oklch(0.42_0.12_150)]"><CheckCircle2 className="h-4 w-4" /> Every ledger is mapped and the Balance Sheet tallies.</div>
  }
  return (
    <div className="space-y-1 rounded-md border border-warning/50 bg-warning/10 px-3 py-2 text-sm">
      {r.unmapped.length > 0 && <div className="flex items-center gap-2 font-medium"><AlertTriangle className="h-4 w-4" />
        {r.unmapped.length} ledger{r.unmapped.length > 1 ? 's are' : ' is'} not mapped, so the figures below leave {r.unmapped.length > 1 ? 'them' : 'it'} out.
        <Button size="sm" variant="outline" onClick={onMap}>Map them</Button></div>}
      {diff.length > 0 && <div className="text-xs">The Balance Sheet does not tally: {diff.map(([c, v]) => `${c === 'cur' ? 'this year' : 'last year'} by ${amount(v)}`).join(', ')}.</div>}
      {warn.map((w) => <div key={w} className="text-xs">• {w}</div>)}
    </div>
  )
}

// ---- trial balance tab --------------------------------------------------------------------------------
function TbTab({ d, edit, onDone }: { d: DetailT; edit: boolean; onDone: () => void }) {
  return (
    <div className="grid gap-4 md:grid-cols-2">
      {(['cur', 'pri'] as const).map((w) => <TbCard key={w} d={d} which={w} edit={edit} onDone={onDone} />)}
    </div>
  )
}

function TbCard({ d, which, edit, onDone }: { d: DetailT; which: 'cur' | 'pri'; edit: boolean; onDone: () => void }) {
  const none = useNoBooks()
  const t = d.tb[which]
  const pending = d.pending[which]
  const [file, setFile] = useState<File | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [err, setErr] = useState('')
  const to = which === 'cur' ? d.period_to : d.prior_to
  const from = which === 'cur' ? d.period_from : d.prior_from
  const run = async (how: 'zoho' | 'upload') => {
    setErr(''); setBusy(how)
    try {
      if (how === 'zoho') await api(`/api/fs-sets/${d.id}/tb/${which}/zoho`, { method: 'POST' })
      else {
        const fd = new FormData(); fd.append('file', file!)
        await api(`/api/fs-sets/${d.id}/tb/${which}/upload`, { form: fd })
        setFile(null)
      }
      onDone()
    } catch (e: any) { setErr(e.message) } finally { setBusy(null) }
  }
  const decide = async (accept: boolean) => {
    setErr('')
    try {
      await api(`/api/fs-tbs/${pending!.id}${accept ? '/accept' : ''}`, { method: accept ? 'POST' : 'DELETE' })
      onDone()
    } catch (e: any) { setErr(e.message) }
  }
  return (
    <Card>
      <CardHeader><CardTitle>{which === 'cur' ? 'This year' : 'Comparative year'}</CardTitle>
        <span className="text-xs text-muted-foreground">{from ? `${fmtDate(from)} – ${fmtDate(to)}` : ''}</span></CardHeader>
      <CardContent className="space-y-3">
        {t ? (
          <div className="space-y-1 text-sm">
            <div className="flex items-center gap-2"><CheckCircle2 className="h-4 w-4 text-success" />
              {t.ledgers} ledgers {t.source === 'zoho' ? 'read from Zoho' : `from ${t.filename}`} on {fmtDateTime(t.created_at)}</div>
            <div className="grid grid-cols-3 gap-2 text-xs text-muted-foreground">
              <div>Debit <span className="block font-medium text-foreground">{amount(t.totals.debit)}</span></div>
              <div>Credit <span className="block font-medium text-foreground">{amount(t.totals.credit)}</span></div>
              <div>Difference <span className={cn('block font-medium', ZERO(t.totals.difference) ? 'text-foreground' : 'text-danger')}>{amount(t.totals.difference)}</span></div>
            </div>
            {t.issues.length > 0 && <div className="text-xs text-muted-foreground">Accepted with: {t.issues.map((i) => i.kind.replace('_', ' ')).join(', ')}</div>}
          </div>
        ) : <p className="text-sm text-muted-foreground">{which === 'cur' ? 'Not loaded yet.' : 'Not loaded. Without it there are no comparatives, and opening stock is not known.'}</p>}
        {edit && (
          <div className="space-y-2 border-t border-border pt-3">
            {!none && <Button variant="outline" size="sm" disabled={!!busy} onClick={() => run('zoho')}><RefreshCw className={cn('h-3.5 w-3.5', busy === 'zoho' && 'animate-spin')} /> {t ? 'Read again from Zoho' : 'Read from Zoho'}</Button>}
            <FileDrop label={none ? 'Upload the trial balance' : "Or upload Zoho's Trial Balance export"} hint={none ? 'Excel or CSV with the columns Account, Debit and Credit' : 'Reports › Trial Balance › Export as XLSX or CSV'} file={file} onFile={setFile} />
            {file && <Button size="sm" disabled={!!busy} onClick={() => run('upload')}>Read {file.name}</Button>}
          </div>
        )}
        {err && <p className="text-xs text-danger">{err}</p>}
      </CardContent>
      {pending && (
        <Modal title={`Check the ${which === 'cur' ? "this year's" : "comparative year's"} trial balance`} onClose={() => decide(false)} actions={<>
          <Button variant="outline" onClick={() => decide(false)}>Discard it</Button>
          <Button onClick={() => decide(true)}>Use it anyway</Button></>}>
          <p className="mb-2">{pending.ledgers} ledgers {pending.source === 'zoho' ? 'read from Zoho' : `read from ${pending.filename}`}. Before it is used, please look at:</p>
          <ul className="space-y-2">
            {pending.issues.map((i, n) => <li key={n} className="flex items-start gap-2"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />{i.text}</li>)}
          </ul>
        </Modal>
      )}
    </Card>
  )
}

// ---- mapping tab --------------------------------------------------------------------------------------
function MapTab({ d, r, edit, onDone, onLedger }: { d: DetailT; r: Result; edit: boolean; onDone: () => void; onLedger: (k: string) => void }) {
  const none = useNoBooks()
  const cat = useQuery<CatalogT>({ queryKey: ['fs-catalog', r.format], queryFn: () => api(`/api/fs/catalog?fmt=${r.format}`) })
  const [show, setShow] = useState<'todo' | 'all'>(r.unmapped.length ? 'todo' : 'all')
  const [q, setQ] = useState('')
  const [err, setErr] = useState('')
  const [askAll, setAskAll] = useState(false)
  const label = useMemo(() => Object.fromEntries((cat.data?.subs ?? []).map((s) => [s.code, `${s.head_title} › ${s.label}`])), [cat.data])
  const groups = useMemo(() => {
    const g: Record<string, CatalogT['subs']> = {}
    for (const s of cat.data?.subs ?? []) (g[s.head_title] ??= []).push(s)
    return g
  }, [cat.data])
  const todo = new Set(r.unmapped)
  const rows = d.ledgers.filter((l) => (show === 'all' || todo.has(l.key) || (l.mapped && l.sub_allowed === false)) && (!q || l.name.toLowerCase().includes(q.toLowerCase())))
  const suggested = d.ledgers.filter((l) => (!l.mapped || l.sub === 'ppe_gross' || l.sub === 'int_gross') && l.suggestion)
  const save = async (key: string, sub: string | null) => {
    setErr('')
    try { await api(`/api/fs-sets/${d.id}/mappings`, { method: 'PUT', body: { items: [{ key, sub }] } }); onDone() } catch (e: any) { setErr(e.message) }
  }
  const acceptAll = async () => {
    setErr('')
    try { await api(`/api/fs-sets/${d.id}/mappings/accept-suggestions`, { body: {} }); onDone() } catch (e: any) { setErr(e.message) } finally { setAskAll(false) }
  }
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-md border border-border p-0.5 text-sm" role="tablist">
          {([['todo', `To map (${r.unmapped.length})`], ['all', `All ledgers (${d.ledgers.length})`]] as const).map(([v, l]) => (
            <button key={v} role="tab" aria-selected={show === v} onClick={() => setShow(v)}
              className={cn('cursor-pointer rounded px-3 py-1', show === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>{l}</button>
          ))}
        </div>
        <Input className="h-8 w-60" placeholder="Find a ledger" value={q} onChange={(e) => setQ(e.target.value)} />
        {edit && suggested.length > 0 && <Button size="sm" className="ml-auto" onClick={() => setAskAll(true)}><Check className="h-3.5 w-3.5" /> Accept all {suggested.length} suggestions</Button>}
      </div>
      <p className="text-xs text-muted-foreground">Suggestions come from the {none ? '' : 'Zoho '}account type and the ledger name. Nothing is mapped until you confirm it; your mapping is kept for {d.client.name} and used again next year.</p>
      {err && <p className="text-xs text-danger">{err}</p>}
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr><th className="px-3 py-2 font-medium">Ledger</th><th className="px-3 py-2 font-medium">{none ? 'Type' : 'Zoho type'}</th>
              <th className="px-3 py-2 text-right font-medium">This year</th><th className="px-3 py-2 text-right font-medium">Last year</th>
              <th className="px-3 py-2 font-medium">Mapped to</th></tr>
          </thead>
          <tbody>
            {rows.map((l) => (
              <tr key={l.key} className="border-t border-border align-top">
                <td className="px-3 py-2"><button className="cursor-pointer text-left hover:underline" onClick={() => onLedger(l.key)}>{l.name}</button>
                  {l.code && <span className="ml-1 text-xs text-muted-foreground">{l.code}</span>}
                  {l.in_coa === false && <div className="text-[11px] text-muted-foreground">not in the app's Chart of Accounts</div>}</td>
                <td className="px-3 py-2 text-xs text-muted-foreground">{l.type ?? (l.group ? `under ${l.group}` : '')}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums">{dc(l.cur)}</td>
                <td className="whitespace-nowrap px-3 py-2 text-right tabular-nums text-muted-foreground">{dc(l.pri)}</td>
                <td className="px-3 py-2">
                  <Select className="h-8 min-w-72 text-xs" disabled={!edit} value={l.sub ?? ''} onChange={(e) => save(l.key, e.target.value || null)} aria-label={`Map ${l.name}`}>
                    <option value="">{l.mapped ? 'Remove the mapping' : 'Not mapped'}</option>
                    {Object.entries(groups).map(([h, subs]) => (
                      <optgroup key={h} label={h}>{subs.map((s) => <option key={s.code} value={s.code}>{s.label}</option>)}</optgroup>
                    ))}
                  </Select>
                  {l.mapped && l.sub_allowed === false && <div className="mt-1 text-xs text-danger">This line isn't used for a {d.client.entity_label.toLowerCase()}; map it again.</div>}
                  {l.suggestion && (!l.mapped || l.sub === 'ppe_gross' || l.sub === 'int_gross') && (
                    <div className="mt-1 flex items-center gap-2 text-xs">
                      <span className="text-muted-foreground">Suggested: <span className="text-foreground">{label[l.suggestion.sub] ?? l.suggestion.sub}</span> ({l.suggestion.why})</span>
                      {edit && <Button size="sm" variant="outline" className="h-6 px-2" onClick={() => save(l.key, l.suggestion!.sub)}>Accept</Button>}
                    </div>
                  )}
                </td>
              </tr>
            ))}
            {rows.length === 0 && <tr><td colSpan={5} className="px-4 py-6 text-center text-sm text-muted-foreground">{d.ledgers.length ? 'Every ledger is mapped.' : 'Load the trial balance first.'}</td></tr>}
          </tbody>
        </table>
      </Card>
      {askAll && (
        <Modal title={`Accept ${suggested.length} suggestions?`} onClose={() => setAskAll(false)} wide actions={<>
          <Button variant="outline" onClick={() => setAskAll(false)}>Cancel</Button><Button onClick={acceptAll}>Yes, map them</Button></>}>
          <table className="w-full text-xs">
            <tbody>{suggested.map((l) => <tr key={l.key} className="border-t border-border"><td className="py-1 pr-3">{l.name}</td>
              <td className="py-1 pr-3">{label[l.suggestion!.sub]}</td><td className="py-1 text-muted-foreground">{l.suggestion!.why}</td></tr>)}</tbody>
          </table>
        </Modal>
      )}
    </div>
  )
}

function dc(v: string) {
  const n = Number(v)
  if (!n) return '–'
  return `${Math.abs(n).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${n > 0 ? 'Dr' : 'Cr'}`
}

// ---- adjustments tab ------------------------------------------------------------------------------------
function AdjTab({ d, edit, onDone }: { d: DetailT; edit: boolean; onDone: () => void }) {
  const none = useNoBooks()
  const names = useQuery<string[]>({ queryKey: ['fs-adj-ledgers', d.id], queryFn: () => api(`/api/fs-sets/${d.id}/adjustment-ledgers`), enabled: edit })
  const blank = () => ({ name: '', debit: '', credit: '' })
  const [form, setForm] = useState({ date: d.period_to, narration: '', lines: [blank(), blank()] })
  const [err, setErr] = useState('')
  const [del, setDel] = useState<AdjT | null>(null)
  const dr = form.lines.reduce((s, l) => s + (Number(l.debit) || 0), 0)
  const cr = form.lines.reduce((s, l) => s + (Number(l.credit) || 0), 0)
  const ok = form.narration.trim() && form.lines.filter((l) => l.name && (Number(l.debit) || Number(l.credit))).length >= 2 && dr === cr && dr > 0
  const add = async () => {
    setErr('')
    try {
      await api(`/api/fs-sets/${d.id}/adjustments`, { body: { ...form, lines: form.lines.filter((l) => l.name).map((l) => ({ name: l.name, debit: l.debit || null, credit: l.credit || null })) } })
      setForm({ date: d.period_to, narration: '', lines: [blank(), blank()] })
      onDone()
    } catch (e: any) { setErr(e.message) }
  }
  const remove = async () => {
    try { await api(`/api/fs-adjustments/${del!.id}`, { method: 'DELETE' }); onDone() } catch (e: any) { setErr(e.message) } finally { setDel(null) }
  }
  const setLine = (i: number, k: 'name' | 'debit' | 'credit', v: string) => setForm({ ...form, lines: form.lines.map((l, j) => (j === i ? { ...l, [k]: v } : l)) })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        <p className="text-sm text-muted-foreground">Year-end entries (depreciation, provisions, closing stock…). They show as their own column against the trial balance{none ? ', and can be downloaded as a journal sheet.' : ', and can go to Zoho as a Manual Journals import sheet.'}</p>
        {d.adjustments.length > 0 && <Button size="sm" variant="outline" className="ml-auto" onClick={() => download(`/api/fs-sets/${d.id}/journal-sheet`, `fs-${d.id}-manual-journals.xlsx`)}>
          <Download className="h-3.5 w-3.5" /> {none ? 'Journal sheet' : 'Zoho journal sheet'}</Button>}
      </div>
      {d.adjustments.map((a) => (
        <Card key={a.id}>
          <CardHeader><CardTitle>Entry {a.entry_no} · {fmtDate(a.date)}</CardTitle>
            <div className="flex items-center gap-2 text-xs text-muted-foreground">{a.by}
              {edit && <Button size="icon" variant="ghost" aria-label="Delete entry" onClick={() => setDel(a)}><Trash2 className="h-3.5 w-3.5" /></Button>}</div></CardHeader>
          <CardContent className="space-y-1 text-sm">
            <p className="text-xs text-muted-foreground">{a.narration}</p>
            <table className="w-full text-sm"><tbody>
              {a.lines.map((l, i) => <tr key={i}><td className="py-0.5">{l.credit ? <span className="pl-6">To {l.name}</span> : l.name}</td>
                <td className="w-36 text-right tabular-nums">{l.debit ? amount(l.debit) : ''}</td><td className="w-36 text-right tabular-nums">{l.credit ? amount(l.credit) : ''}</td></tr>)}
            </tbody></table>
          </CardContent>
        </Card>
      ))}
      {edit && (
        <Card>
          <CardHeader><CardTitle>New adjustment</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div className="grid gap-3 md:grid-cols-4">
              <div><Label>Date</Label><Input type="date" value={form.date} min={d.period_from} max={d.period_to} onChange={(e) => setForm({ ...form, date: e.target.value })} /></div>
              <div className="md:col-span-3"><Label>Narration</Label><Input value={form.narration} placeholder="e.g. Depreciation for the year as per the Income Tax Act" onChange={(e) => setForm({ ...form, narration: e.target.value })} /></div>
            </div>
            {form.lines.map((l, i) => (
              <div key={i} className="grid gap-2 md:grid-cols-[1fr_10rem_10rem_2rem]">
                <Select value={l.name} onChange={(e) => setLine(i, 'name', e.target.value)} aria-label="Ledger">
                  <option value="">Pick a ledger…</option>
                  {names.data?.map((n) => <option key={n} value={n}>{n}</option>)}
                </Select>
                <Input placeholder="Debit" inputMode="decimal" value={l.debit} onChange={(e) => setLine(i, 'debit', e.target.value)} />
                <Input placeholder="Credit" inputMode="decimal" value={l.credit} onChange={(e) => setLine(i, 'credit', e.target.value)} />
                <Button size="icon" variant="ghost" aria-label="Remove line" disabled={form.lines.length <= 2} onClick={() => setForm({ ...form, lines: form.lines.filter((_, j) => j !== i) })}><X className="h-3.5 w-3.5" /></Button>
              </div>
            ))}
            <div className="flex flex-wrap items-center gap-3">
              <Button size="sm" variant="outline" onClick={() => setForm({ ...form, lines: [...form.lines, blank()] })}><Plus className="h-3.5 w-3.5" /> Line</Button>
              <span className={cn('text-xs', dr === cr ? 'text-muted-foreground' : 'text-danger')}>Debit {amount(dr)} · Credit {amount(cr)}{dr !== cr ? ` · differ by ${amount(dr - cr)}` : ''}</span>
              <Button size="sm" className="ml-auto" disabled={!ok} onClick={add}>Add adjustment</Button>
            </div>
            <p className="text-xs text-muted-foreground">{none ? 'Ledgers come from the trial balance and the company\'s list of accounts.' : 'Ledgers come from the trial balance and the Chart of Accounts synced from Zoho. A new ledger needs to be created in Zoho first.'}</p>
            {err && <p className="text-xs text-danger">{err}</p>}
          </CardContent>
        </Card>
      )}
      {del && <Modal title={`Delete entry ${del.entry_no}?`} onClose={() => setDel(null)} actions={<>
        <Button variant="outline" onClick={() => setDel(null)}>Cancel</Button><Button variant="danger" onClick={remove}>Yes, delete</Button></>}>
        <p>{del.narration}</p></Modal>}
    </div>
  )
}

// ---- statements ------------------------------------------------------------------------------------------
function heads(d: DetailT, which: 'bs' | 'pl') {
  const cur = which === 'bs' ? `As at ${fmtDate(d.period_to)}` : `Year ended ${fmtDate(d.period_to)}`
  const pri = d.prior_to ? (which === 'bs' ? `As at ${fmtDate(d.prior_to)}` : `Year ended ${fmtDate(d.prior_to)}`) : 'Previous year'
  return { cur, pri }
}

function StatementView({ s, unit, d, which, wordNote, onNote }: { s: Stmt; unit: number; d: DetailT; which: 'bs' | 'pl'; wordNote: string; onNote: (c: string) => void }) {
  const h = heads(d, which)
  const unitLabel = unit === 1 ? '₹' : unit === 100000 ? '₹ in lakhs' : unit === 10000000 ? '₹ in crores' : unit === 1000 ? '₹ in thousands' : unit === 1000000 ? '₹ in millions' : '₹ in hundreds'
  return (
    <Card className="overflow-x-auto">
      <div className="border-b border-border px-4 py-3 text-center">
        <div className="font-semibold">{d.client.name}</div>
        <div className="text-sm">{s.title} {which === 'bs' ? `as at ${fmtDate(d.period_to)}` : `for the year ended ${fmtDate(d.period_to)}`}</div>
        <div className="text-xs text-muted-foreground">(Amounts in {unitLabel})</div>
      </div>
      {s.layout === 'vertical' ? (
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-xs text-muted-foreground">
            <tr><th className="w-12 px-3 py-2" /><th className="px-3 py-2 text-left font-medium">Particulars</th><th className="w-20 px-3 py-2 font-medium">{wordNote}</th>
              <th className="w-44 px-3 py-2 text-right font-medium">{h.cur}</th><th className="w-44 px-3 py-2 text-right font-medium">{h.pri}</th></tr>
          </thead>
          <tbody>{s.rows!.map((r) => <StmtRow key={r.id} r={r} unit={unit} onNote={onNote} />)}</tbody>
        </table>
      ) : (
        <div className="grid md:grid-cols-2 md:divide-x md:divide-border">
          {([['left', s.left_title], ['right', s.right_title]] as const).map(([side, title]) => (
            <table key={side} className="w-full text-sm">
              <thead className="bg-muted/60 text-xs text-muted-foreground">
                <tr><th className="w-32 px-2 py-2 text-right font-medium">{h.pri}</th><th className="px-2 py-2 text-left font-medium">{title}</th>
                  <th className="w-12 px-2 py-2 font-medium">{wordNote.slice(0, 3)}.</th><th className="w-32 px-2 py-2 text-right font-medium">{h.cur}</th></tr>
              </thead>
              <tbody>{(side === 'left' ? s.left! : s.right!).map((r) => <TRow key={r.id} r={r} unit={unit} onNote={onNote} />)}</tbody>
            </table>
          ))}
        </div>
      )}
    </Card>
  )
}

function NoteLink({ r, onNote }: { r: Row; onNote: (c: string) => void }) {
  const target = r.sched ?? r.note_sched
  if (!r.note || !target) return null
  return <button className="cursor-pointer text-primary underline-offset-2 hover:underline" onClick={() => onNote(target)}>{r.note}</button>
}

function Fig({ v, unit, r, onNote, muted }: { v: string; unit: number; r: Row; onNote: (c: string) => void; muted?: boolean }) {
  const text = amount(v, unit)
  return r.sched ? (
    <button className={cn('cursor-pointer tabular-nums hover:underline', muted && 'text-muted-foreground')} title="Open the schedule" onClick={() => onNote(r.sched!)}>{text}</button>
  ) : <span className={cn('tabular-nums', muted && 'text-muted-foreground')}>{text}</span>
}

function StmtRow({ r, unit, onNote }: { r: Row; unit: number; onNote: (c: string) => void }) {
  const bold = r.kind === 'section' || r.kind === 'group' || r.kind === 'total' || r.kind === 'subtotal'
  if (r.kind === 'blank') return <tr><td colSpan={5} className="py-1" /></tr>
  const figs = r.kind !== 'section' && r.kind !== 'group'
  return (
    <tr className={cn('border-t border-border/60', r.kind === 'section' && 'bg-muted/30', r.kind === 'total' && 'border-t-2 border-border', r.kind === 'subtotal' && 'border-t border-border')}>
      <td className="px-3 py-1.5 text-xs text-muted-foreground">{r.no}</td>
      <td className={cn('px-3 py-1.5', bold && 'font-semibold')} style={{ paddingLeft: `${0.75 + (r.level ?? 0) * 1.25}rem` }}>{r.label}</td>
      <td className="px-3 py-1.5 text-center text-xs"><NoteLink r={r} onNote={onNote} /></td>
      <td className={cn('px-3 py-1.5 text-right', bold && 'font-semibold')}>{figs && <Fig v={r.cur} unit={unit} r={r} onNote={onNote} />}</td>
      <td className={cn('px-3 py-1.5 text-right', bold && 'font-semibold')}>{figs && <Fig v={r.pri} unit={unit} r={r} onNote={onNote} muted />}</td>
    </tr>
  )
}

function TRow({ r, unit, onNote }: { r: Row; unit: number; onNote: (c: string) => void }) {
  if (r.kind === 'blank') return <tr><td colSpan={4} className="py-2" /></tr>
  const total = r.kind === 'total'
  return (
    <tr className={cn('border-t border-border/60', total && 'border-y-2 border-border')}>
      <td className={cn('px-2 py-1.5 text-right', total && 'font-semibold')}><Fig v={r.pri} unit={unit} r={r} onNote={onNote} muted /></td>
      <td className={cn('px-2 py-1.5', total && 'font-semibold')}>{r.label}</td>
      <td className="px-2 py-1.5 text-center text-xs"><NoteLink r={r} onNote={onNote} /></td>
      <td className={cn('px-2 py-1.5 text-right', total && 'font-semibold')}><Fig v={r.cur} unit={unit} r={r} onNote={onNote} /></td>
    </tr>
  )
}

function NotesView({ r, unit, d, wordNote, onLedger }: { r: Result; unit: number; d: DetailT; wordNote: string; onLedger: (k: string, w: 'cur' | 'pri') => void }) {
  const [only, setOnly] = useState<'all' | 'bs' | 'pl'>('all')
  const list = r.schedules.filter((s) => only === 'all' || s.nature === only)
  return (
    <div className="space-y-4">
      <div className="inline-flex rounded-md border border-border p-0.5 text-sm" role="tablist">
        {([['all', 'All'], ['bs', 'Balance Sheet'], ['pl', 'Profit and Loss']] as const).map(([v, l]) => (
          <button key={v} role="tab" aria-selected={only === v} onClick={() => setOnly(v)}
            className={cn('cursor-pointer rounded px-3 py-1', only === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>{l}</button>
        ))}
      </div>
      {r.format !== 'firm' && <p className="text-xs text-muted-foreground">{wordNote}s 1 and 2 (background and significant accounting policies) come in the next step, with the rest of the notes to accounts text.</p>}
      {list.map((s) => {
        const h = heads(d, s.nature)
        const shown = s.heads.filter((hd) => hd.subs.length || hd.extras.length || !ZERO(hd.cur) || !ZERO(hd.pri))
        const multi = shown.length > 1 || s.extras.length > 0
        return (
          <Card key={s.code} id={`note-${s.code}`} className="scroll-mt-4 overflow-x-auto">
            <CardHeader><CardTitle>{wordNote} {s.no}: {s.title}</CardTitle></CardHeader>
            <table className="w-full text-sm">
              <thead className="bg-muted/60 text-xs text-muted-foreground">
                <tr><th className="px-3 py-2 text-left font-medium">Particulars</th><th className="w-44 px-3 py-2 text-right font-medium">{h.cur}</th>
                  <th className="w-44 px-3 py-2 text-right font-medium">{h.pri}</th></tr>
              </thead>
              <tbody>
                {s.partners && s.partners.map((pb, i) => (
                  <Fragment key={pb.name}>
                    <tr className="border-t border-border bg-muted/20"><td colSpan={3} className="px-3 py-1.5 font-semibold">{pb.name} ({pb.share}%)</td></tr>
                    {pb.lines.map((ln) => (
                      <tr key={ln.label} className="hover:bg-muted/30">
                        <td className="py-1 pl-8 pr-3">{ln.ledger ? <button className="cursor-pointer text-left text-primary underline-offset-2 hover:underline" onClick={() => onLedger(ln.ledger!.key, 'cur')}>{ln.label}</button> : ln.label}</td>
                        <td className="px-3 py-1 text-right tabular-nums">{amount(ln.cur, unit)}</td>
                        <td className="px-3 py-1 text-right tabular-nums text-muted-foreground">{amount(ln.pri, unit)}</td>
                      </tr>
                    ))}
                    <tr className="font-semibold"><td className="px-3 py-1.5">Total ({String.fromCharCode(65 + i)})</td>
                      <td className="border-t border-border px-3 py-1.5 text-right tabular-nums">{amount(pb.cur, unit)}</td>
                      <td className="border-t border-border px-3 py-1.5 text-right tabular-nums">{amount(pb.pri, unit)}</td></tr>
                  </Fragment>
                ))}
                {s.partners && <tr className="bg-muted/30 font-semibold"><td className="px-3 py-2">Total</td>
                  <td className="border-t-2 border-border px-3 py-2 text-right tabular-nums">{amount(s.cur, unit)}</td>
                  <td className="border-t-2 border-border px-3 py-2 text-right tabular-nums">{amount(s.pri, unit)}</td></tr>}
                {!s.partners && shown.map((hd) => (
                  <Fragment key={hd.head}>
                    {multi && <tr className="border-t border-border bg-muted/20"><td colSpan={3} className="px-3 py-1.5 font-semibold">{hd.title}</td></tr>}
                    {hd.subs.map((sb) => (
                      <Fragment key={sb.sub}>
                        <tr className="border-t border-border/60"><td colSpan={3} className="px-3 py-1.5 italic">{sb.label}</td></tr>
                        {sb.ledgers.map((lg) => (
                          <tr key={lg.key} className="hover:bg-muted/30">
                            <td className="py-1 pl-8 pr-3"><button className="cursor-pointer text-left text-primary underline-offset-2 hover:underline" onClick={() => onLedger(lg.key, 'cur')}>{lg.name}</button></td>
                            <td className="px-3 py-1 text-right tabular-nums">{amount(lg.cur, unit)}</td>
                            <td className="px-3 py-1 text-right tabular-nums text-muted-foreground">{amount(lg.pri, unit)}</td>
                          </tr>
                        ))}
                        {sb.ledgers.length > 1 && <tr><td className="px-3 py-1 text-xs text-muted-foreground" /><td className="border-t border-border px-3 py-1 text-right font-medium tabular-nums">{amount(sb.cur, unit)}</td>
                          <td className="border-t border-border px-3 py-1 text-right font-medium tabular-nums text-muted-foreground">{amount(sb.pri, unit)}</td></tr>}
                      </Fragment>
                    ))}
                    {hd.extras.map((e) => <ExtraRow key={e.label} e={e} unit={unit} />)}
                    <tr className="font-semibold"><td className="px-3 py-1.5">{multi ? `Total: ${hd.title}` : 'Total'}</td>
                      <td className="border-t-2 border-border px-3 py-1.5 text-right tabular-nums">{amount(hd.cur, unit)}</td>
                      <td className="border-t-2 border-border px-3 py-1.5 text-right tabular-nums">{amount(hd.pri, unit)}</td></tr>
                  </Fragment>
                ))}
                {!s.partners && s.extras.map((e) => <ExtraRow key={e.label} e={e} unit={unit} />)}
                {!s.partners && multi && <tr className="bg-muted/30 font-semibold"><td className="px-3 py-2">Total: {s.title}</td>
                  <td className="border-t-2 border-border px-3 py-2 text-right tabular-nums">{amount(s.cur, unit)}</td>
                  <td className="border-t-2 border-border px-3 py-2 text-right tabular-nums">{amount(s.pri, unit)}</td></tr>}
              </tbody>
            </table>
          </Card>
        )
      })}
      {list.length === 0 && <p className="text-sm text-muted-foreground">Nothing mapped yet.</p>}
    </div>
  )
}

function ExtraRow({ e, unit }: { e: Extra; unit: number }) {
  return (
    <tr className="border-t border-border/60">
      <td className="px-3 py-1.5" title="Worked out by the app">{e.label} <BarChart3 className="inline h-3 w-3 text-muted-foreground" /></td>
      <td className="px-3 py-1.5 text-right tabular-nums">{amount(e.cur, unit)}</td>
      <td className="px-3 py-1.5 text-right tabular-nums text-muted-foreground">{amount(e.pri, unit)}</td>
    </tr>
  )
}

// ---- a ledger: TB figure, adjustments, and its transactions from Zoho ---------------------------------------
type LedgerDetail = { ledger: Ledger & { tb_debit: string; tb_credit: string }; adjustments: { entry_no: number; date: string; narration: string; debit: string | null; credit: string | null }[]
  transactions: { date: string; type: string; number: string; reference: string; party: string; description: string; debit: string; credit: string }[] | null
  zoho_error: string | null }

function LedgerModal({ sid, k, which, onClose }: { sid: number; k: string; which: 'cur' | 'pri'; unit: number; onClose: () => void }) {
  const [w, setW] = useState(which)
  const { data, isLoading } = useQuery<LedgerDetail>({ queryKey: ['fs-ledger', sid, k, w], queryFn: () => api(`/api/fs-sets/${sid}/ledger?key=${encodeURIComponent(k)}&which=${w}`) })
  const l = data?.ledger
  return (
    <Modal title={l?.name ?? 'Ledger'} onClose={onClose} wide>
      {isLoading && <p className="text-muted-foreground">Reading from Zoho…</p>}
      {l && (
        <div className="space-y-3">
          <div className="grid gap-2 text-xs sm:grid-cols-4">
            <div><span className="text-muted-foreground">Trial balance</span><div className="font-medium">{dc(l.tb)}</div></div>
            <div><span className="text-muted-foreground">Adjustments</span><div className="font-medium">{dc(l.adj)}</div></div>
            <div><span className="text-muted-foreground">Final this year</span><div className="font-medium">{dc(l.cur)}</div></div>
            <div><span className="text-muted-foreground">Last year</span><div className="font-medium">{dc(l.pri)}</div></div>
          </div>
          {data!.adjustments.length > 0 && (
            <div className="text-xs"><div className="mb-1 font-medium">Adjustments</div>
              {data!.adjustments.map((a, i) => <div key={i}>Entry {a.entry_no} · {fmtDate(a.date)} · {a.narration} · {a.debit ? `${amount(a.debit)} Dr` : `${amount(a.credit)} Cr`}</div>)}</div>
          )}
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium">Transactions in Zoho</span>
            <div className="inline-flex rounded-md border border-border p-0.5 text-xs">
              {(['cur', 'pri'] as const).map((v) => <button key={v} onClick={() => setW(v)} className={cn('cursor-pointer rounded px-2 py-0.5', w === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground')}>{v === 'cur' ? 'This year' : 'Last year'}</button>)}
            </div>
          </div>
          {data!.zoho_error && <p className="text-xs text-muted-foreground">{data!.zoho_error}</p>}
          {data!.transactions && (
            <table className="w-full text-xs">
              <thead className="bg-muted/60 text-left text-muted-foreground"><tr><th className="px-2 py-1">Date</th><th className="px-2 py-1">Type</th><th className="px-2 py-1">Number</th>
                <th className="px-2 py-1">Party / description</th><th className="px-2 py-1 text-right">Debit</th><th className="px-2 py-1 text-right">Credit</th></tr></thead>
              <tbody>{data!.transactions.map((t, i) => (
                <tr key={i} className="border-t border-border/60"><td className="whitespace-nowrap px-2 py-1">{fmtDate(t.date)}</td><td className="px-2 py-1">{t.type}</td>
                  <td className="px-2 py-1">{t.number}</td><td className="px-2 py-1">{[t.party, t.description].filter(Boolean).join(' · ')}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{ZERO(t.debit) ? '' : amount(t.debit)}</td><td className="px-2 py-1 text-right tabular-nums">{ZERO(t.credit) ? '' : amount(t.credit)}</td></tr>
              ))}
                {data!.transactions.length === 0 && <tr><td colSpan={6} className="px-2 py-3 text-center text-muted-foreground">No transactions in this period.</td></tr>}
              </tbody>
            </table>
          )}
        </div>
      )}
    </Modal>
  )
}
