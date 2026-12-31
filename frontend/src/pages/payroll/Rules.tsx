import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink, Plus, X } from 'lucide-react'
import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { MONTHS, usePayroll, type Rule, type Rules, type Slab } from '@/lib/payroll'
import { cn, money } from '@/lib/utils'
import { Dialog, Problem } from '../Registrations'
import { Tick } from './Employees'
import { Head, Refused, TH } from './shared'

const TABS = [['pt', 'Professional tax'], ['lwf', 'Labour welfare fund'], ['minwage', 'Minimum wages'], ['india', 'PF and ESI (all India)']] as const
const BASIS: Record<string, string> = { month: 'a month', half_year: 'a half-year', year: 'a year' }
const slabs = (s: Slab[], b: string) => (s.length ? s.map((x) => `${money(x.from)} and above: ${x.tax ? money(x.tax) : 'nil'}${b === 'month' ? '' : ` ${BASIS[b]}`}${x.feb !== null && x.feb !== undefined ? ` (February ${money(x.feb)})` : ''}`) : ['Nothing to deduct'])
function lines(r: Rule): string[] {
  const d = r.data
  if (r.kind === 'pt') return [...slabs(d.slabs ?? [], d.basis ?? 'month'), ...(d.women?.length ? ['Women:', ...slabs(d.women, d.basis ?? 'month')] : [])]
  if (r.kind === 'lwf') return [`Employee ${money(d.employee)}, company ${money(d.employer)}`, ...(d.min_employees ? [`From ${d.min_employees} employees`] : [])]
  return [`${d.rows?.length ?? 0} rates, ${money(Math.min(...(d.rows ?? []).map((x) => x.amount)))} to ${money(Math.max(...(d.rows ?? []).map((x) => x.amount)))} a month`]
}
function when(r: Rule) {
  const d = r.data
  if (r.kind === 'minwage' || (r.kind === 'pt' && !d.slabs?.length)) return ''
  const at = r.kind === 'lwf' || d.basis === 'half_year' ? (d.months ?? []).map((m) => MONTHS[m - 1]).join(' and ') + ' salary' : 'Every month'
  return d.due_day ? `${at}, pay by day ${d.due_day} of the next month` : at
}

export function PayRulesPage() {
  const { admin } = usePayroll()
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('pt')
  const [old, setOld] = useState(false)
  const [edit, setEdit] = useState<Rule | 'new' | null>(null)
  const { data, error } = useQuery<Rules>({ queryKey: ['pay-rules'], queryFn: () => api('/api/payroll/rules') })
  const all = data?.rules.filter((r) => r.kind === tab) ?? []
  const rows = all.filter((r) => old || r.in_use || (r.from && r.from > new Date().toLocaleDateString('en-CA')))
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Rules by state" about="Each rule has a start date, so a new rule never changes an old month.">{admin && tab !== 'india' && <Button onClick={() => setEdit('new')}><Plus className="h-4 w-4" /> New rule</Button>}</Head>
      <nav aria-label="Kinds of rules" className="flex gap-1 overflow-x-auto border-b border-border">{TABS.map(([k, l]) => <button key={k} type="button" aria-current={tab === k ? 'page' : undefined} onClick={() => setTab(k)} className={cn('-mb-px cursor-pointer whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', tab === k ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{l}</button>)}</nav>
      <Refused e={error} />
      {data && tab !== 'india' && (
        <>
          <Card className="relative overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className={TH}><th>State</th><th>From</th><th>Rule</th><th>When</th><th>Checked</th><th><span className="sr-only">Open</span></th></tr></thead>
              <tbody className="divide-y divide-border">
                {rows.map((r) => (
                  <tr key={`${r.state}-${r.from}`} className="[&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
                    <td className="font-medium">{r.state}{r.note && <span className="block max-w-56 text-xs font-normal text-muted-foreground">{r.note}</span>}</td><td className="whitespace-nowrap">{r.from ? dmy(r.from) : <span className="text-muted-foreground">Not known</span>}</td>
                    <td className="min-w-72">{lines(r).map((l) => <span key={l} className="block">{l}</span>)}</td><td>{when(r)}</td>
                    <td><Badge tone={r.confirmed ? 'high' : 'medium'} className="whitespace-nowrap">{r.confirmed ? 'Confirmed' : 'To confirm'}</Badge>{r.source && <a href={r.source} target="_blank" rel="noopener noreferrer" className="mt-1 flex items-center gap-1 text-xs text-primary hover:underline">Source <ExternalLink className="h-3 w-3" /></a>}</td>
                    <td className="text-right">{admin && <Button size="sm" variant="outline" aria-label={`Change the rule of ${r.state}`} onClick={() => setEdit(r)}>Change</Button>}</td>
                  </tr>
                ))}
                {!rows.length && <tr><td colSpan={6} className="p-6 text-center text-muted-foreground">No rule yet.</td></tr>}
              </tbody>
            </table>
          </Card>
          {all.length > rows.length || old ? <button type="button" className="cursor-pointer text-sm text-primary hover:underline" onClick={() => setOld(!old)}>{old ? 'Hide the earlier rules' : 'Show the earlier rules'}</button> : null}
          <p className="text-xs text-muted-foreground">{admin ? '' : 'Only a firm admin can change a rule. '}A rule marked To confirm is used, but shows a warning on every salary, until a firm admin reads the state's notification and confirms it.{tab === 'pt' ? ' A state that is not in this list stops the month from being approved.' : ''}</p>
        </>
      )}
      {data && tab === 'india' && <India d={data.india} />}
      {edit && data && <EditRule r={edit === 'new' ? undefined : edit} kind={tab as Rule['kind']} states={data.states} close={() => setEdit(null)} />}
    </div>
  )
}

function India({ d }: { d: Rules['india'] }) {
  const pc = (v: string | number) => `${+(Number(v) * 100).toFixed(2)}%`
  const rows: [string, string][] = [
    ...d.pf_limits.map((x): [string, string] => [`PF wage limit from ${dmy(x.from)}`, `${money(x.limit)} a month`]),
    ['PF, employee and company', `${pc(d.pf.employee)} each. ${pc(d.pf.pension)} of the company's share goes to pension`], ['PF insurance, company', pc(d.pf.insurance)], ['PF charges, company', `${pc(d.pf.charges)}, at least ${money(d.pf.charges_min)} a month`],
    ['ESI wage limit', `${money(d.esi.limit)} a month, ${money(d.esi.limit_disability)} for a person with disability`], ['ESI', `Employee ${pc(d.esi.employee)}, company ${pc(d.esi.employer)}, each to the next rupee`], ['ESI, low wages', `No employee share up to ${money(d.esi.free_daily)} a day`],
    ['Wages for PF and ESI', 'House rent, conveyance, overtime, incentive, bonus and expenses are left out, but only up to half of the pay. The rest is added back.'],
  ]
  return <Card><table className="w-full text-sm"><tbody className="divide-y divide-border">{rows.map(([a, b]) => <tr key={a} className="[&>td]:px-4 [&>td]:py-2.5 [&>td]:align-top"><td className="w-72 font-medium">{a}</td><td>{b}</td></tr>)}</tbody></table><CardContent className="border-t border-border text-xs text-muted-foreground">These are the same in every state and are changed by an update of the app.</CardContent></Card>
}

function EditRule({ r, kind, states, close }: { r?: Rule; kind: Rule['kind']; states: string[]; close: () => void }) {
  const qc = useQueryClient()
  const [state, setState] = useState(r?.state ?? '')
  const [starts, setStarts] = useState(r?.from ?? '')
  const [d, setD] = useState<Rule['data']>(() => structuredClone(r?.data ?? (kind === 'pt' ? { basis: 'month', slabs: [{ from: 0, tax: 0, feb: null }], women: null, due_day: null, months: null } : kind === 'lwf' ? { employee: 0, employer: 0, months: [12], min_employees: 0, due_day: null } : { rows: [{ name: '', amount: 0 }] })))
  const [confirmed, setConfirmed] = useState(r?.confirmed ?? false)
  const [source, setSource] = useState(r?.source ?? '')
  const [note, setNote] = useState(r?.note ?? '')
  const put = (v: Partial<Rule['data']>) => setD({ ...d, ...v })
  const fresh = async () => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); close() }
  const save = useMutation({ mutationFn: () => api('/api/payroll/rules', { method: 'PUT', body: { kind, state, starts: starts || null, data: d, confirmed, source, note } }), onSuccess: fresh })
  const drop = useMutation({ mutationFn: () => api(`/api/payroll/rules/${r!.id}`, { method: 'DELETE' }), onSuccess: fresh })
  const num = (label: string, v: number | null | undefined, set: (x: number | null) => void, hint?: string) => <div><Label hint={hint}>{label}</Label><Input type="number" min={0} step="any" aria-label={label} value={v ?? ''} onChange={(e) => set(e.target.value === '' ? null : Number(e.target.value))} /></div>
  const months = (n: number) => <div><Label>{n === 2 ? 'Deduct in the salary of (one month of each half-year)' : 'Deduct in the salary of'}</Label><div className="grid grid-cols-3 gap-x-4 gap-y-1 sm:grid-cols-6">{MONTHS.map((m, i) => <Tick key={m} on={!!d.months?.includes(i + 1)} set={(v) => put({ months: v ? [...(d.months ?? []), i + 1] : d.months?.filter((x) => x !== i + 1) })}>{m.slice(0, 3)}</Tick>)}</div></div>
  return (
    <Dialog title={`${r ? 'Change' : 'New'} rule: ${TABS.find((t) => t[0] === kind)![1].toLowerCase()}`} close={close} wide>
      <form className="max-h-[75vh] space-y-4 overflow-y-auto pr-1" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <div className="grid gap-4 md:grid-cols-2">
          <div><Label>State</Label><Select aria-label="State" value={state} disabled={!!r} onChange={(e) => setState(e.target.value)}><option value="">Choose the state</option>{states.map((s) => <option key={s}>{s}</option>)}</Select></div>
          <div><Label hint="a new date adds a new rule and keeps the old one">Applies from</Label><Input type="date" aria-label="Applies from" value={starts} onChange={(e) => setStarts(e.target.value)} /></div>
        </div>
        {kind === 'pt' && <>
          <div className="grid gap-4 md:grid-cols-2">
            <div><Label>The tax goes by the pay of</Label><Select aria-label="The tax goes by the pay of" value={d.basis} onChange={(e) => put({ basis: e.target.value, months: e.target.value === 'half_year' ? [8, 1] : null })}><option value="month">The month</option><option value="half_year">The half-year (April to September, October to March)</option><option value="year">The year, deducted every month</option></Select></div>
            {num('Pay by day', d.due_day, (v) => put({ due_day: v }), 'of the next month')}
          </div>
          <Slabs rows={d.slabs ?? []} set={(s) => put({ slabs: s })} feb={d.basis === 'month'} />
          <Tick on={!!d.women} set={(v) => put({ women: v ? structuredClone(d.slabs ?? []) : null })}>Women have other amounts</Tick>
          {d.women && <Slabs rows={d.women} set={(s) => put({ women: s })} feb={d.basis === 'month'} />}
          {d.basis === 'half_year' && months(2)}
        </>}
        {kind === 'lwf' && <><div className="grid gap-4 md:grid-cols-4">{num("Employee's share", d.employee, (v) => put({ employee: v ?? 0 }))}{num("Company's share", d.employer, (v) => put({ employer: v ?? 0 }))}{num('From how many employees', d.min_employees, (v) => put({ min_employees: v ?? 0 }))}{num('Pay by day', d.due_day, (v) => put({ due_day: v }), 'of the next month')}</div>{months(12)}</>}
        {kind === 'minwage' && <div className="space-y-2"><Label>Lowest wages a month, for each kind of work</Label>
          {d.rows?.map((x, i) => <div key={i} className="flex gap-2"><Input aria-label={`Kind of work ${i + 1}`} placeholder="Shops and offices, Zone 1, skilled" value={x.name} onChange={(e) => put({ rows: d.rows!.map((y, k) => (k === i ? { ...y, name: e.target.value } : y)) })} /><Input type="number" min={0} step="any" aria-label={`Lowest wage ${i + 1}`} className="w-32 shrink-0 text-right" value={x.amount || ''} onChange={(e) => put({ rows: d.rows!.map((y, k) => (k === i ? { ...y, amount: Number(e.target.value) } : y)) })} /><Button type="button" size="icon" variant="ghost" aria-label={`Remove line ${i + 1}`} onClick={() => put({ rows: d.rows!.filter((_, k) => k !== i) })}><X className="h-4 w-4" /></Button></div>)}
          <Button type="button" size="sm" variant="outline" onClick={() => put({ rows: [...(d.rows ?? []), { name: '', amount: 0 }] })}><Plus className="h-3.5 w-3.5" /> Add a line</Button></div>}
        <div className="grid gap-4 md:grid-cols-2"><div><Label hint="web link to the notification">Source</Label><Input aria-label="Source" value={source} placeholder="https://" onChange={(e) => setSource(e.target.value)} /></div><div><Label hint="optional">Note</Label><Input aria-label="Note" value={note} onChange={(e) => setNote(e.target.value)} /></div></div>
        <Tick on={confirmed} set={setConfirmed} about="The warning on every salary of this state goes away">I have read the state's notification and this rule is right</Tick>
        <Problem e={save.error ?? drop.error} />
        <div className="flex gap-2"><Button type="submit" disabled={!state || save.isPending}>Save rule</Button>{r?.id && <Button type="button" variant="ghost" disabled={drop.isPending} onClick={() => { if (window.confirm('Remove this rule? If the app came with a rule for the same date, that one is used again. Approved months do not change.')) drop.mutate() }}>Remove</Button>}</div>
      </form>
    </Dialog>
  )
}

function Slabs({ rows, set, feb }: { rows: Slab[]; set: (s: Slab[]) => void; feb: boolean }) {
  const put = (i: number, v: Partial<Slab>) => set(rows.map((x, k) => (k === i ? { ...x, ...v } : x)))
  const cell = (i: number, k: keyof Slab, label: string) => <Input type="number" min={0} step="any" className="text-right" aria-label={`${label}, line ${i + 1}`} value={rows[i][k] ?? ''} onChange={(e) => put(i, { [k]: e.target.value === '' ? (k === 'feb' ? null : 0) : Number(e.target.value) })} />
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-[1fr_1fr_1fr_2rem] gap-2 text-xs font-medium text-muted-foreground"><span>Pay of this much and above ₹</span><span>Tax ₹</span><span>{feb ? 'Tax in February ₹, if other' : ''}</span></div>
      {rows.map((_, i) => <div key={i} className="grid grid-cols-[1fr_1fr_1fr_2rem] gap-2">{cell(i, 'from', 'Pay from')}{cell(i, 'tax', 'Tax')}{feb ? cell(i, 'feb', 'Tax in February') : <span />}<Button type="button" size="icon" variant="ghost" aria-label={`Remove line ${i + 1}`} onClick={() => set(rows.filter((_, k) => k !== i))}><X className="h-4 w-4" /></Button></div>)}
      {!rows.length && <p className="text-sm text-muted-foreground">No tax in this state.</p>}
      <Button type="button" size="sm" variant="outline" onClick={() => set([...rows, { from: 0, tax: 0, feb: null }])}><Plus className="h-3.5 w-3.5" /> Add a line</Button>
    </div>
  )
}
