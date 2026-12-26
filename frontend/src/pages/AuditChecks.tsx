import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, Download, ExternalLink, Play, Plus, ShieldCheck, Trash2, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'
import { BooksFilesHome, BooksSource, sourceOf, useBooksFiles } from './BooksFiles'
import { GstReturnsHome } from './GstReturns'
import { IncomeTaxArea } from './TdsCheck'
import { GstinSelect, regLabel, useGstin } from '@/components/GstinPicker'

type CheckStat = { count: number; amount: number; tax: number }
export type RunT = {
  id: number; client_id: number; org_id: number; org_name: string | null; area: string; period_from: string; period_to: string; as_of: string
  status: 'running' | 'ready' | 'partial' | 'failed'; created_at: string
  stats: { checks?: Record<string, CheckStat>; read?: number; cached?: number; pending?: number; stopped?: string | null; error?: string
    rule42?: { turnover: number; exempt_turnover: number; exempt_share: number }; zoho_url?: string | null; carried?: number
    docs?: Record<string, number>; source?: 'zoho' | 'upload'; upload?: { files: number; gaps: string[]; coverage: string[] }; gstin?: string; reg_notes?: string[] }
  job: { status: string; progress: number; message: string | null } | null
}
type Col = { key: string; label: string; type: 'text' | 'date' | 'money' | 'int' }
export type CheckT = { code: string; title: string; about: string; columns: Col[]; count: number }
export type FindingT = { id: number; check: string; level: string | null; doc_kind: string; zoho_id: string | null; doc_no: string | null
  amount: string; tax: string; data: Record<string, any>; reviewed: boolean; remark: string | null; reviewed_by: string | null
  treat?: TreatT | null; treat_rule?: CheckRuleT | null; effective?: number | null }
type TreatT = { status: string; reason?: string; amount?: number; month?: string; by?: string; at?: string; bulk?: string }
type CheckRuleT = TreatT & { id: string; check: string; match: 'account' | 'vendor' | 'hsn'; value: string }
type RunDetailT = RunT & { client_name: string | null; checks: CheckT[]; findings: FindingT[]; treat_statuses?: Record<string, Record<string, string>> }
const TREATED = new Set(['rule37', 'blocked'])
const MATCH_LABEL = { account: 'Ledger', vendor: 'Vendor', hsn: 'HSN/SAC' } as const
type Lut = { fy: string; lut: string; filed_on: string | null }
type RuleT = { code: string; match: 'hsn' | 'account'; pattern: string; category: string; level: 'blocked' | 'restricted'; section: string
  note: string; builtin: boolean; is_active: boolean; id: number | null }

const AREAS = [
  { value: 'gst', label: 'GST' },
  { value: 'income_tax', label: 'Income Tax' },
  { value: 'labour', label: 'Labour Law' },
  { value: 'accounting', label: 'Accounting' },
] as const
type Area = (typeof AREAS)[number]['value']
const SOON: Record<string, string> = {
  labour: 'PF, ESI and professional tax worked out against payroll, and paid on time.',
  accounting: 'Ledger hygiene: suspense balances, negative cash, unreconciled bank and duplicate entries.',
}
const NOWRAP = new Set(['doc_no', 'gstin', 'hsn', 'sac', 'section', 'currency', 'fy', 'level', 'doc_type', 'lut_found', 'lut_expected', 'treatment', 'pan', 'rate'])
const ZOHO_PATH: Record<string, string> = { bill: 'bills', invoice: 'invoices', expense: 'expenses' }

export function fyNow() {
  const d = new Date()
  return d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1
}
export const fyLabel = (y: number) => `${y}-${String(y + 1).slice(2)}`
const lastDay = (ym: string) => { const [y, m] = ym.split('-').map(Number); return new Date(Date.UTC(y, m, 0)).toISOString().slice(0, 10) }

function total(r: RunT) {
  return Object.values(r.stats.checks ?? {}).reduce((s, c) => s + c.count, 0)
}

export function StatusBadge({ r }: { r: RunT }) {
  if (r.status === 'running') return <Badge tone="info">Reading {r.job?.progress ?? 0}%</Badge>
  if (r.status === 'failed') return <Badge tone="low">Failed</Badge>
  if (r.status === 'partial') return <Badge tone="medium">Part read</Badge>
  return <Badge tone="high">Ready</Badge>
}

// ---- the Audit home: areas, GST run form, runs, LUT numbers, credit rules -------------------------
export function AuditChecksPage() {
  const { client, can } = useAuth()
  const [params, setParams] = useSearchParams()
  const area: Area = AREAS.find((a) => a.value === params.get('area'))?.value ?? 'gst'
  const setArea = (a: Area) => setParams(a === 'gst' ? {} : { area: a }, { replace: true })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!can('compliance:view')) return <p className="text-sm text-muted-foreground">You do not have Audit access for {client.name}. Ask a firm admin.</p>
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Audit</h1>
        <p className="text-sm text-muted-foreground">Checks run on {client.name}'s books, read from Zoho, from Tally or from exported files. Nothing in the books is changed.</p>
      </div>
      <Tabs value={area} onChange={setArea} items={AREAS.map((a) => ({ value: a.value, label: a.value in SOON ? `${a.label} · soon` : a.label }))} />
      {area === 'gst' ? <GstArea /> : area === 'income_tax' ? <IncomeTaxArea /> : (
        <Card><CardContent className="p-6 text-sm text-muted-foreground">
          <div className="mb-1 font-medium text-foreground">{AREAS.find((a) => a.value === area)?.label} checks are coming next.</div>
          {SOON[area]}
        </CardContent></Card>
      )}
    </div>
  )
}

function GstArea() {
  type Sub = 'checks' | 'returns' | 'books'
  const [sub, setSub] = useState<Sub>(() => { const v = localGet('audit-gst-sub'); return v === 'returns' || v === 'books' ? v : 'checks' })
  const pick = (v: Sub) => { setSub(v); localSet('audit-gst-sub', v) }
  return (
    <div className="space-y-4">
      <div className="inline-flex rounded-md border border-border p-0.5 text-sm" role="tablist">
        {([['checks', 'Checks'], ['returns', 'Returns vs books'], ['books', 'Books files']] as const).map(([v, l]) => (
          <button key={v} role="tab" aria-selected={sub === v} onClick={() => pick(v)}
            className={cn('cursor-pointer rounded px-3 py-1', sub === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>{l}</button>
        ))}
      </div>
      {sub === 'checks' ? <GstHome /> : sub === 'returns' ? <GstReturnsHome /> : <BooksFilesHome onNext={(v) => { localSet('books-source', 'upload'); pick(v) }} />}
    </div>
  )
}

function localGet(k: string) { try { return localStorage.getItem(k) } catch { return null } }
function localSet(k: string, v: string) { try { localStorage.setItem(k, v) } catch { /* storage unavailable */ } }

function GstHome() {
  const { client, org, can } = useAuth()
  const nav = useNavigate()
  const [mode, setMode] = useState<'fy' | 'months'>('fy')
  const [fy, setFy] = useState(fyNow())
  const [from, setFrom] = useState(`${fyNow()}-04`)
  const [to, setTo] = useState(new Date().toISOString().slice(0, 7))
  const [err, setErr] = useState('')
  const [src, setSrc] = useState(() => { try { const v = localStorage.getItem('books-source') ?? ''; localStorage.removeItem('books-source'); return v } catch { return '' } })
  const books = useBooksFiles()
  const reg = useGstin(org?.id)
  const runs = useQuery<RunT[]>({
    queryKey: ['audit-runs', client?.id], queryFn: () => api(`/api/clients/${client!.id}/audit-runs?area=gst`), enabled: !!client,
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'running') ? 1500 : false),
  })
  const start = useMutation({
    mutationFn: () => {
      const body = mode === 'fy'
        ? { period_from: `${fy}-04-01`, period_to: `${fy + 1}-03-31` }
        : { period_from: `${from}-01`, period_to: lastDay(to) }
      return api<RunT>(`/api/clients/${client!.id}/audit-runs`, { body: { org_id: org!.id, area: 'gst', source: sourceOf(src, books.data), gstin: reg.gstin, ...body } })
    },
    onSuccess: (r) => nav(`/audit/runs/${r.id}`),
    onError: (e: Error) => setErr(e.message),
  })
  const years = Array.from({ length: 5 }, (_, i) => fyNow() - i)

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>Run GST checks</CardTitle><span className="text-xs text-muted-foreground">{org?.name}</span></CardHeader>
        <CardContent className="space-y-3">
          <div className="grid gap-3 text-xs text-muted-foreground sm:grid-cols-3">
            {['Rule 37: bills not paid within 180 days', 'Import of services not under RCM', 'Export invoices without an LUT',
              'Blocked and restricted credit', 'Nil-rated and exempt sales', 'Rule 96A: export payment after a year'].map((t) => (
              <div key={t} className="flex items-center gap-1.5"><ShieldCheck className="h-3.5 w-3.5 shrink-0 text-primary" />{t}</div>
            ))}
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <Label>Period</Label>
              <Select value={mode} onChange={(e) => setMode(e.target.value as 'fy' | 'months')} aria-label="Period type">
                <option value="fy">Financial year</option>
                <option value="months">Months</option>
              </Select>
            </div>
            {mode === 'fy' ? (
              <div>
                <Label>Year</Label>
                <Select value={fy} onChange={(e) => setFy(Number(e.target.value))} aria-label="Financial year">
                  {years.map((y) => <option key={y} value={y}>FY {fyLabel(y)}</option>)}
                </Select>
              </div>
            ) : (
              <>
                <div><Label>From</Label><Input type="month" value={from} onChange={(e) => setFrom(e.target.value)} aria-label="From month" /></div>
                <div><Label>To</Label><Input type="month" value={to} onChange={(e) => setTo(e.target.value)} aria-label="To month" /></div>
              </>
            )}
            <GstinSelect state={reg} allowAll />
            <BooksSource value={src} onChange={setSrc} />
            <Button disabled={!org || !can('compliance:prepare') || start.isPending} onClick={() => { setErr(''); start.mutate() }}>
              <Play className="h-4 w-4" /> {start.isPending ? 'Starting…' : 'Run GST checks'}
            </Button>
          </div>
          {err && <p className="text-sm text-danger">{err}</p>}
          <p className="text-xs text-muted-foreground">
            {sourceOf(src, books.data) === 'upload'
              ? 'The checks read the books files uploaded under Books files. Upload the bills from 18 months before the period, for Rule 37.'
              : 'The first run of a year reads every bill, expense and invoice from Zoho, which can take a while. Later runs only read what changed.'}
            Rule 37 and Rule 96A are checked as on the period end, or today if that is earlier.
          </p>
        </CardContent>
      </Card>

      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">Period</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 text-right font-medium">Exceptions</th>
              <th className="px-4 py-2 font-medium">Run</th>
            </tr>
          </thead>
          <tbody>
            {runs.isLoading && <tr><td colSpan={4} className="px-4 py-6 text-muted-foreground">Loading…</td></tr>}
            {runs.data?.length === 0 && <tr><td colSpan={4} className="px-4 py-6 text-muted-foreground">No GST checks run yet.</td></tr>}
            {runs.data?.map((r) => (
              <tr key={r.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-2.5 font-medium"><Link className="hover:underline" to={`/audit/runs/${r.id}`}>{fmtDate(r.period_from)} to {fmtDate(r.period_to)}</Link>
                  <div className="text-xs font-normal text-muted-foreground">{r.org_name}{reg.several && ` · ${regLabel(reg.list, r.stats.gstin || (reg.list.find((x) => x.main)?.gstin ?? ''))}`}</div></td>
                <td className="px-4 py-2.5"><StatusBadge r={r} /></td>
                <td className="px-4 py-2.5 text-right tabular-nums">{r.status === 'running' ? '' : total(r)}</td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {org && <LutSettings orgId={org.id} />}
      <CreditRules />
    </div>
  )
}

function LutSettings({ orgId }: { orgId: number }) {
  const { org, can } = useAuth()
  const qc = useQueryClient()
  const q = useQuery<{ luts: Lut[]; lut_on_template: boolean; current_fy: string }>({ queryKey: ['audit-settings', orgId], queryFn: () => api(`/api/orgs/${orgId}/audit-settings`) })
  const [rows, setRows] = useState<Lut[]>([])
  const [tpl, setTpl] = useState(false)
  const [msg, setMsg] = useState('')
  useEffect(() => { if (q.data) { setRows(q.data.luts); setTpl(q.data.lut_on_template) } }, [q.data])
  const save = useMutation({
    mutationFn: () => api(`/api/orgs/${orgId}/audit-settings`, { method: 'PUT', body: { luts: rows.map((r) => ({ ...r, filed_on: r.filed_on || null })), lut_on_template: tpl } }),
    onSuccess: () => { setMsg('Saved.'); qc.invalidateQueries({ queryKey: ['audit-settings', orgId] }) },
    onError: (e: Error) => setMsg(e.message),
  })
  const edit = can('compliance:prepare')
  const set = (i: number, k: keyof Lut, v: string) => setRows(rows.map((r, j) => (j === i ? { ...r, [k]: k === 'lut' ? v.toUpperCase() : v } : r)))
  return (
    <Card>
      <CardHeader><CardTitle>LUT numbers</CardTitle><span className="text-xs text-muted-foreground">{org?.name}: the LUT filed for each financial year, to check export invoices</span></CardHeader>
      <CardContent className="space-y-2">
        {rows.length === 0 && <p className="text-sm text-muted-foreground">No LUT recorded yet. Export invoices of a year with no LUT here are listed as exceptions.</p>}
        {rows.map((r, i) => (
          <div key={i} className="flex flex-wrap items-center gap-2">
            <Input className="w-24" value={r.fy} placeholder="2026-27" onChange={(e) => set(i, 'fy', e.target.value)} disabled={!edit} aria-label="Financial year" />
            <Input className="w-56 font-mono" value={r.lut} placeholder="AD2903260012345" onChange={(e) => set(i, 'lut', e.target.value)} disabled={!edit} aria-label="LUT ARN" />
            <span className="text-xs text-muted-foreground">filed on</span>
            <Input className="w-40" type="date" value={r.filed_on ?? ''} onChange={(e) => set(i, 'filed_on', e.target.value)} disabled={!edit} aria-label="Filed on" />
            {edit && <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Remove LUT" onClick={() => setRows(rows.filter((_, j) => j !== i))}><X className="h-4 w-4" /></button>}
          </div>
        ))}
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={tpl} disabled={!edit} onChange={(e) => setTpl(e.target.checked)} />
          Our invoice template prints the LUT, so don't look for it in each invoice's notes
        </label>
        {edit && (
          <div className="flex items-center gap-2">
            <Button size="sm" variant="outline" onClick={() => setRows([...rows, { fy: q.data?.current_fy ?? '', lut: '', filed_on: null }])}><Plus className="h-4 w-4" /> Add a year</Button>
            <Button size="sm" disabled={save.isPending} onClick={() => { setMsg(''); save.mutate() }}>{save.isPending ? 'Saving…' : 'Save'}</Button>
            {msg && <span className="text-xs">{msg}</span>}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function CreditRules() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const q = useQuery<RuleT[]>({ queryKey: ['itc-rules'], queryFn: () => api('/api/audit/itc-rules'), enabled: open })
  const [rules, setRules] = useState<RuleT[]>([])
  const [msg, setMsg] = useState('')
  useEffect(() => { if (q.data) setRules(q.data) }, [q.data])
  const admin = me?.user.role !== 'member'
  const save = useMutation({
    mutationFn: () => api<RuleT[]>('/api/audit/itc-rules', { method: 'PUT', body: {
      off: rules.filter((r) => r.builtin && !r.is_active).map((r) => r.code),
      own: rules.filter((r) => !r.builtin).map(({ id, match, pattern, category, level, section, note, is_active }) => ({ id, match, pattern, category, level, section, note, is_active })),
    } }),
    onSuccess: (r) => { setRules(r); setMsg('Saved. The next run uses these rules.'); qc.setQueryData(['itc-rules'], r) },
    onError: (e: Error) => setMsg(e.message),
  })
  const set = (i: number, patch: Partial<RuleT>) => setRules(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)))
  return (
    <Card>
      <CardHeader>
        <CardTitle>Blocked and restricted credit rules</CardTitle>
        <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show the rules'}</button>
      </CardHeader>
      {open && (
        <CardContent className="space-y-2">
          <p className="text-xs text-muted-foreground">A line is flagged when its HSN/SAC starts with a code below (the longest code wins), otherwise when its expense account's name contains one of the words. {admin ? 'Switch a rule off, or add your own.' : 'A firm admin can change these.'}</p>
          <div className="max-h-[28rem] overflow-y-auto rounded-md border border-border">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted text-left text-xs text-muted-foreground">
                <tr><th className="px-3 py-1.5 font-medium">On</th><th className="px-3 py-1.5 font-medium">Looks at</th><th className="px-3 py-1.5 font-medium">Codes or words</th>
                  <th className="px-3 py-1.5 font-medium">Category</th><th className="px-3 py-1.5 font-medium">Level</th><th className="px-3 py-1.5 font-medium">Section</th><th /></tr>
              </thead>
              <tbody>
                {rules.map((r, i) => (
                  <tr key={r.code + i} className={cn('border-t border-border align-top', !r.is_active && 'opacity-50')}>
                    <td className="px-3 py-1.5"><input type="checkbox" checked={r.is_active} disabled={!admin} onChange={(e) => set(i, { is_active: e.target.checked })} aria-label={`Use ${r.category}`} /></td>
                    {r.builtin ? (
                      <>
                        <td className="px-3 py-1.5 text-xs">{r.match === 'hsn' ? 'HSN/SAC' : 'Account'}</td>
                        <td className="px-3 py-1.5 text-xs">{r.match === 'hsn' ? r.pattern.split(',').join(', ') : r.pattern.split('|').join(', ')}</td>
                        <td className="px-3 py-1.5">{r.category}{r.note && <div className="text-xs text-muted-foreground">{r.note}</div>}</td>
                        <td className="px-3 py-1.5"><Badge tone={r.level === 'blocked' ? 'low' : 'medium'}>{r.level}</Badge></td>
                        <td className="px-3 py-1.5 text-xs">{r.section}</td>
                        <td />
                      </>
                    ) : (
                      <>
                        <td className="px-3 py-1.5"><Select value={r.match} disabled={!admin} onChange={(e) => set(i, { match: e.target.value as RuleT['match'] })} aria-label="Looks at">
                          <option value="account">Account</option><option value="hsn">HSN/SAC</option></Select></td>
                        <td className="px-3 py-1.5"><Input value={r.pattern} disabled={!admin} placeholder={r.match === 'hsn' ? '9963, 8703' : 'words|other words'} onChange={(e) => set(i, { pattern: e.target.value })} aria-label="Codes or words" /></td>
                        <td className="px-3 py-1.5"><Input value={r.category} disabled={!admin} placeholder="Category" onChange={(e) => set(i, { category: e.target.value })} aria-label="Category" /></td>
                        <td className="px-3 py-1.5"><Select value={r.level} disabled={!admin} onChange={(e) => set(i, { level: e.target.value as RuleT['level'] })} aria-label="Level">
                          <option value="blocked">blocked</option><option value="restricted">restricted</option></Select></td>
                        <td className="px-3 py-1.5"><Input className="w-24" value={r.section} disabled={!admin} placeholder="17(5)" onChange={(e) => set(i, { section: e.target.value })} aria-label="Section" /></td>
                        <td className="px-3 py-1.5">{admin && <button className="cursor-pointer text-muted-foreground hover:text-danger" aria-label="Remove rule" onClick={() => setRules(rules.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></button>}</td>
                      </>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {admin && (
            <div className="flex items-center gap-2">
              <Button size="sm" variant="outline" onClick={() => setRules([...rules, { code: `new-${rules.length}`, match: 'account', pattern: '', category: '', level: 'blocked', section: '17(5)', note: '', builtin: false, is_active: true, id: null }])}>
                <Plus className="h-4 w-4" /> Add a rule</Button>
              <Button size="sm" disabled={save.isPending} onClick={() => { setMsg(''); save.mutate() }}>{save.isPending ? 'Saving…' : 'Save rules'}</Button>
              {msg && <span className="text-xs">{msg}</span>}
            </div>
          )}
        </CardContent>
      )}
    </Card>
  )
}

// ---- one run: exceptions per check, reviewed tick and remark, Excel -------------------------------
function cell(v: any, t: Col['type']) {
  if (v === null || v === undefined || v === '') return ''
  if (t === 'money') return money(v)
  if (t === 'date') return fmtDate(String(v))
  return String(v)
}

export function AuditRunPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [tab, setTab] = useState('rule37')
  const [hideReviewed, setHideReviewed] = useState(false)
  const [err, setErr] = useState('')
  const q = useQuery<RunDetailT>({
    queryKey: ['audit-run', id], queryFn: () => api(`/api/audit-runs/${id}`),
    refetchInterval: (s) => (s.state.data?.status === 'running' ? 1500 : false),
  })
  const r = q.data
  const del = useMutation({
    mutationFn: () => api(`/api/audit-runs/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['audit-runs'] }); nav('/audit') },
    onError: (e: Error) => setErr(e.message),
  })
  const rerun = useMutation({
    mutationFn: () => api<RunT>(`/api/clients/${r!.client_id}/audit-runs`, { body: { org_id: r!.org_id, area: 'gst', period_from: r!.period_from, period_to: r!.period_to, source: r!.stats.source, gstin: r!.stats.gstin ?? '' } }),
    onSuccess: (n) => nav(`/audit/runs/${n.id}`),
    onError: (e: Error) => setErr(e.message),
  })
  const findings = useMemo(() => (r?.findings ?? []).filter((f) => f.check === tab && (!hideReviewed || !f.reviewed)), [r, tab, hideReviewed])
  if (q.isLoading || !r) return <p className="text-sm text-muted-foreground">Loading…</p>
  const check = r.checks.find((c) => c.code === tab) ?? r.checks[0]
  const st = r.stats
  const stat = (c: string) => st.checks?.[c] ?? { count: 0, amount: 0, tax: 0 }

  return (
    <div className="mx-auto max-w-[90rem] space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/audit" className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3 w-3" /> Audit</Link>
          <h1 className="text-xl font-semibold">GST checks · {fmtDate(r.period_from)} to {fmtDate(r.period_to)}</h1>
          <p className="text-sm text-muted-foreground">{r.client_name} · {r.org_name}{st.gstin ? ` · ${st.gstin === '*' ? 'All GSTINs added together' : `GSTIN ${st.gstin}`}` : ''} · as on {fmtDate(r.as_of)} · {st.source === 'upload' ? 'from the uploaded books files' : 'read from Zoho'} {fmtDateTime(r.created_at)}</p>
        </div>
        <div className="flex gap-2">
          {r.status !== 'running' && can('compliance:prepare') && <Button variant="outline" disabled={rerun.isPending} onClick={() => rerun.mutate()}><Play className="h-4 w-4" /> Run again</Button>}
          {(r.status === 'ready' || r.status === 'partial') && <Button onClick={() => download(`/api/audit-runs/${r.id}/excel`, `GST audit ${st.gstin && st.gstin !== '*' ? st.gstin + ' ' : ''}${r.period_from} to ${r.period_to}.xlsx`).catch((e) => setErr(e.message))}><Download className="h-4 w-4" /> Download Excel</Button>}
        </div>
      </div>
      {err && <p className="text-sm text-danger">{err}</p>}

      {r.status === 'running' && (
        <Card><CardContent className="space-y-2 p-4">
          <div className="text-sm">{r.job?.message ?? 'Starting…'}</div>
          <div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${r.job?.progress ?? 0}%` }} /></div>
        </CardContent></Card>
      )}
      {(st.reg_notes ?? []).map((n) => (
        <div key={n} className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /><div>{n}</div></div>
      ))}
      {r.status === 'failed' && <Card><CardContent className="p-4 text-sm text-danger">The run failed: {st.error ?? r.job?.message}</CardContent></Card>}
      {r.status === 'partial' && (
        <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>Not every document could be read: {st.pending} still to read ({st.stopped}). The checks below cover what was read. Run again later (tomorrow if Zoho's daily limit was reached); documents already read are not read again.</div>
        </div>
      )}

      {(r.status === 'ready' || r.status === 'partial') && (
        <>
          <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
            {r.checks.map((c) => {
              const s = stat(c.code)
              return (
                <button key={c.code} onClick={() => setTab(c.code)} className={cn('cursor-pointer rounded-lg border bg-card p-3 text-left shadow-sm',
                  tab === c.code ? 'border-primary ring-1 ring-primary' : 'border-border hover:border-primary/50')}>
                  <div className="text-xs text-muted-foreground">{c.title}</div>
                  <div className={cn('text-2xl font-semibold tabular-nums', s.count ? 'text-foreground' : 'text-muted-foreground')}>{s.count}</div>
                  <div className="text-xs tabular-nums text-muted-foreground">{s.count ? money(s.amount) : 'none found'}{s.tax ? ` · tax ${money(s.tax)}` : ''}</div>
                </button>
              )
            })}
          </div>
          <p className="text-xs text-muted-foreground">
            Read {(st.docs?.bills ?? 0)} bills, {(st.docs?.expenses ?? 0)} expenses and {(st.docs?.invoices ?? 0)} invoices
            {st.source === 'upload' ? `from ${st.upload?.files ?? 0} uploaded books files.` : `(${st.read ?? 0} from Zoho now, ${st.cached ?? 0} unchanged since the last run).`}
            {st.carried ? ` ${st.carried} reviews carried over from the last run.` : ''}
          </p>
          {st.source === 'upload' && ((st.upload?.coverage.length ?? 0) + (st.upload?.gaps.length ?? 0)) > 0 && (
            <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="space-y-0.5">
                <div className="font-medium">What the uploaded files can't show</div>
                {[...(st.upload?.coverage ?? []), ...(st.upload?.gaps ?? [])].map((t) => <div key={t}>{t}</div>)}
              </div>
            </div>
          )}

          <Card>
            <CardHeader className="flex-col items-start gap-1">
              <div className="flex w-full items-center justify-between gap-2">
                <CardTitle>{check.title}</CardTitle>
                <label className="flex items-center gap-1.5 text-xs text-muted-foreground"><input type="checkbox" checked={hideReviewed} onChange={(e) => setHideReviewed(e.target.checked)} /> Hide reviewed</label>
              </div>
              <p className="text-xs font-normal text-muted-foreground">{check.about}</p>
              {TREATED.has(tab) && r.treat_statuses && <BulkTreat r={r} check={tab} edit={can('compliance:prepare')} onErr={setErr} />}
              {tab === 'nil_exempt' && st.rule42 && st.rule42.exempt_turnover > 0 && (
                <p className="text-xs font-normal">Nil-rated, exempt and non-GST sales are <b>{st.rule42.exempt_share}%</b> of sales in the period ({money(st.rule42.exempt_turnover)} of {money(st.rule42.turnover)}). Common credit needs reversing in that share under Rules 42 and 43.</p>
              )}
            </CardHeader>
            <div className="overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
                  <tr>
                    {check.columns.map((c) => <th key={c.key} className={cn('whitespace-nowrap px-3 py-2 font-medium', (c.type === 'money' || c.type === 'int') && 'text-right')}>{c.label}</th>)}
                    {TREATED.has(tab) && <th className="px-3 py-2 font-medium">Treatment</th>}
                    <th className="px-3 py-2 font-medium">Reviewed</th>
                    <th className="px-3 py-2 font-medium">Remark</th>
                  </tr>
                </thead>
                <tbody>
                  {findings.length === 0 && <tr><td colSpan={check.columns.length + 3} className="px-3 py-6 text-muted-foreground">{hideReviewed && check.count ? 'All reviewed.' : 'No exceptions found.'}</td></tr>}
                  {findings.map((f) => <FindingRow key={f.id} f={f} cols={check.columns} zohoUrl={st.zoho_url ?? null} runId={r.id} edit={can('compliance:prepare')} statuses={TREATED.has(tab) ? r.treat_statuses?.[tab] : undefined} />)}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
      {r.status !== 'running' && can('compliance:prepare') && (
        <div className="flex justify-end">
          <button className="cursor-pointer text-xs text-muted-foreground hover:text-danger" onClick={() => del.mutate()}>Delete this run</button>
        </div>
      )}
    </div>
  )
}

function BulkTreat({ r, check, edit, onErr }: { r: RunDetailT; check: string; edit: boolean; onErr: (m: string) => void }) {
  const qc = useQueryClient()
  const statuses = r.treat_statuses![check]
  const [match, setMatch] = useState<'account' | 'vendor' | 'hsn'>(check === 'blocked' ? 'account' : 'vendor')
  const [value, setValue] = useState('')
  const [status, setStatus] = useState(Object.keys(statuses)[1])
  const [reason, setReason] = useState('')
  const [month, setMonth] = useState('')
  const [remember, setRemember] = useState(true)
  const rules = useQuery<{ rules: CheckRuleT[] }>({ queryKey: ['check-rules', r.org_id], queryFn: () => api(`/api/orgs/${r.org_id}/check-rules`) })
  const values = useMemo(() => {
    const out = new Map<string, number>()
    for (const f of r.findings) {
      if (f.check !== check) continue
      const v = match === 'account' ? f.data.account : match === 'vendor' ? (f.data.gstin || f.data.party) : f.data.hsn
      if (v) out.set(String(v), (out.get(String(v)) ?? 0) + 1)
    }
    return [...out.entries()].sort((a, b) => b[1] - a[1])
  }, [r.findings, check, match])
  const name = (v: string) => match === 'vendor' ? (r.findings.find((f) => f.data.gstin === v)?.data.party ?? v) : v
  const refresh = () => { qc.invalidateQueries({ queryKey: ['audit-run', String(r.id)] }); qc.invalidateQueries({ queryKey: ['check-rules', r.org_id] }); qc.invalidateQueries({ queryKey: ['gst-reco'] }); qc.invalidateQueries({ queryKey: ['gstr9'] }) }
  const apply = useMutation({
    mutationFn: () => api(`/api/audit-runs/${r.id}/treat`, { body: { check, match, value, status, reason, month: month || null, remember } }),
    onSuccess: () => { refresh(); setValue(''); setReason(''); onErr('') }, onError: (e: Error) => onErr(e.message),
  })
  const drop = useMutation({ mutationFn: (id: string) => api(`/api/orgs/${r.org_id}/check-rules/${id}`, { method: 'DELETE' }), onSuccess: refresh, onError: (e: Error) => onErr(e.message) })
  const mine = (rules.data?.rules ?? []).filter((x) => x.check === check)
  return (
    <div className="w-full space-y-2 rounded-md border border-border bg-muted/30 p-2 text-xs font-normal">
      <div className="font-medium">Treat in bulk</div>
      {edit && (
        <div className="flex flex-wrap items-end gap-2">
          <select className="h-8 rounded-md border border-border bg-card px-2" value={match} onChange={(e) => { setMatch(e.target.value as any); setValue('') }} aria-label="Match on">
            {(['account', 'vendor', 'hsn'] as const).map((m) => <option key={m} value={m}>{MATCH_LABEL[m]}</option>)}
          </select>
          <select className="h-8 max-w-72 rounded-md border border-border bg-card px-2" value={value} onChange={(e) => setValue(e.target.value)} aria-label="Value">
            <option value="">Pick a {MATCH_LABEL[match].toLowerCase()}…</option>
            {values.map(([v, n]) => <option key={v} value={v}>{name(v)} ({n})</option>)}
          </select>
          <select className="h-8 rounded-md border border-border bg-card px-2" value={status} onChange={(e) => setStatus(e.target.value)} aria-label="Treatment">
            {Object.entries(statuses).filter(([k]) => k !== 'partly').map(([k, lb]) => <option key={k} value={k}>{lb}</option>)}
          </select>
          {status === 'reversed_already' && <Input className="h-8 w-28 text-xs" placeholder="YYYY-MM" value={month} onChange={(e) => setMonth(e.target.value)} aria-label="Month reversed" />}
          <Input className="h-8 min-w-56 flex-1 text-xs" placeholder="Reason, e.g. software subscriptions, not club membership" value={reason} onChange={(e) => setReason(e.target.value)} aria-label="Reason" />
          <label className="flex items-center gap-1"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Remember for later runs</label>
          <Button size="sm" disabled={!value || apply.isPending} onClick={() => apply.mutate()}>Apply</Button>
        </div>
      )}
      {mine.length > 0 && (
        <div className="space-y-0.5">
          <div className="text-muted-foreground">Company rules (applied to lines with no choice of their own):</div>
          {mine.map((x) => (
            <div key={x.id} className="flex flex-wrap items-center gap-2">
              <span>{MATCH_LABEL[x.match]} “{x.value}” → <b>{statuses[x.status] ?? x.status}</b>{x.reason ? `: ${x.reason}` : ''} <span className="text-muted-foreground">({x.by}, {x.at ? fmtDateTime(x.at) : ''})</span></span>
              {edit && <button className="cursor-pointer text-muted-foreground hover:text-danger" onClick={() => drop.mutate(x.id)}>Remove</button>}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

function TreatCell({ f, runId, edit, statuses }: { f: FindingT; runId: number; edit: boolean; statuses: Record<string, string> }) {
  const qc = useQueryClient()
  const def = Object.keys(statuses)[0]
  const cur = f.treat?.status ?? def
  const [st, setSt] = useState(cur)
  const [reason, setReason] = useState(f.treat?.reason ?? '')
  const [amount, setAmount] = useState(f.treat?.amount != null ? String(f.treat.amount) : '')
  const [month, setMonth] = useState(f.treat?.month ?? '')
  const [err, setErr] = useState('')
  const save = useMutation({
    mutationFn: (body: Record<string, any>) => api<FindingT>(`/api/audit-findings/${f.id}/treat`, { method: 'PUT', body }),
    onSuccess: (n) => { setErr(''); qc.setQueryData<RunDetailT>(['audit-run', String(runId)], (d) => d && { ...d, findings: d.findings.map((x) => (x.id === n.id ? n : x)) }); qc.invalidateQueries({ queryKey: ['gst-reco'] }); qc.invalidateQueries({ queryKey: ['gstr9'] }) },
    onError: (e: Error) => setErr(e.message),
  })
  const needs = st !== def && (st !== (f.treat?.status ?? def) || reason !== (f.treat?.reason ?? '') || amount !== (f.treat?.amount != null ? String(f.treat.amount) : '') || month !== (f.treat?.month ?? ''))
  return (
    <div className="min-w-56 space-y-1 text-xs">
      <select className="h-8 w-full rounded-md border border-border bg-card px-2" disabled={!edit || save.isPending} value={st} aria-label={`Treatment ${f.doc_no ?? ''}`}
        onChange={(e) => { setSt(e.target.value); if (e.target.value === def) save.mutate({ status: null }) }}>
        {Object.entries(statuses).map(([k, lb]) => <option key={k} value={k}>{lb}</option>)}
      </select>
      {st !== def && (
        <>
          {st === 'partly' && <Input className="h-8 text-xs" type="number" step="0.01" placeholder="ITC to disallow / reverse" value={amount} disabled={!edit} onChange={(e) => setAmount(e.target.value)} />}
          {st === 'reversed_already' && <Input className="h-8 text-xs" placeholder="3B month, YYYY-MM" value={month} disabled={!edit} onChange={(e) => setMonth(e.target.value)} />}
          <Input className="h-8 text-xs" placeholder="Reason" value={reason} disabled={!edit} onChange={(e) => setReason(e.target.value)} />
          {edit && needs && <Button size="sm" disabled={save.isPending} onClick={() => save.mutate({ status: st, reason, amount: amount === '' ? null : Number(amount), month: month || null })}>Save</Button>}
        </>
      )}
      {f.treat_rule && !f.treat && <div className="text-muted-foreground">By company rule: {MATCH_LABEL[f.treat_rule.match]} “{f.treat_rule.value}”</div>}
      {f.treat?.by && <div className="text-muted-foreground">{f.treat.by}{f.treat.bulk ? ` (bulk, ${f.treat.bulk})` : ''}</div>}
      {f.effective != null && <div className="tabular-nums">Counts: {money(f.effective)}</div>}
      {err && <div className="text-danger">{err}</div>}
    </div>
  )
}

export function FindingRow({ f, cols, zohoUrl, runId, edit, statuses }: { f: FindingT; cols: Col[]; zohoUrl: string | null; runId: number; edit: boolean; statuses?: Record<string, string> }) {
  const qc = useQueryClient()
  const [remark, setRemark] = useState(f.remark ?? '')
  const save = useMutation({
    mutationFn: (body: { reviewed?: boolean; remark?: string }) => api<FindingT>(`/api/audit-findings/${f.id}`, { method: 'PUT', body }),
    onSuccess: (n) => qc.setQueryData<RunDetailT>(['audit-run', String(runId)], (d) => d && { ...d, findings: d.findings.map((x) => (x.id === n.id ? n : x)) }),
  })
  const link = zohoUrl && f.zoho_id && ZOHO_PATH[f.doc_kind] ? `${zohoUrl}/${ZOHO_PATH[f.doc_kind]}/${f.zoho_id}` : null
  return (
    <tr className={cn('border-t border-border align-top', f.reviewed && 'bg-muted/30 text-muted-foreground')}>
      {cols.map((c, i) => (
        <td key={c.key} className={cn('px-3 py-2', c.type !== 'text' || NOWRAP.has(c.key) ? 'whitespace-nowrap' : 'min-w-[9rem] max-w-[20rem]',
          (c.type === 'money' || c.type === 'int') && 'text-right tabular-nums', c.key === 'note' && 'text-xs', c.key === 'problem' && 'min-w-[16rem]')}>
          {c.key === 'level' ? <Badge tone={f.level === 'blocked' ? 'low' : 'medium'}>{cell(f.data[c.key], c.type)}</Badge>
            : i === 0 && link ? <a href={link} target="_blank" rel="noreferrer" className="inline-flex items-center gap-1 hover:underline">{cell(f.data[c.key], c.type)} <ExternalLink className="h-3 w-3" /></a>
            : <span className={c.key === 'problem' || c.key === 'status' ? 'font-medium' : ''}>{cell(f.data[c.key], c.type)}</span>}
          {c.key === 'doc_no' && i !== 0 && link && <a href={link} target="_blank" rel="noreferrer" className="ml-1 inline-block align-middle text-muted-foreground hover:text-foreground" aria-label="Open in Zoho"><ExternalLink className="h-3 w-3" /></a>}
        </td>
      ))}
      {statuses && <td className="px-3 py-2"><TreatCell key={`${f.id}:${f.treat?.status ?? ''}:${f.treat?.at ?? ''}`} f={f} runId={runId} edit={edit} statuses={statuses} /></td>}
      <td className="px-3 py-2"><input type="checkbox" checked={f.reviewed} disabled={!edit || save.isPending} onChange={(e) => save.mutate({ reviewed: e.target.checked })} aria-label={`Reviewed ${f.doc_no ?? ''}`} />
        {f.reviewed_by && <div className="mt-0.5 whitespace-nowrap text-[10px]">{f.reviewed_by}</div>}</td>
      <td className="min-w-48 px-3 py-2">
        <Input value={remark} disabled={!edit} placeholder="Remark" className="h-8 text-xs" onChange={(e) => setRemark(e.target.value)}
          onBlur={() => remark !== (f.remark ?? '') && save.mutate({ remark })} aria-label={`Remark ${f.doc_no ?? ''}`} />
      </td>
    </tr>
  )
}
