import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Download, Plus, Trash2, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { monthName, usePayroll, type Employee, type Part, type PaySettings, type Rules } from '@/lib/payroll'
import { money } from '@/lib/utils'
import { Dialog, Problem } from '../Registrations'
import { Tick } from './Employees'
import { Head, PayrollOf, Refused, Said, TH, n } from './shared'

type Form = Omit<Employee, 'id' | 'client_id' | 'salaries' | 'months'>
const BLANK: Form = { code: '', name: '', state: '', joined: '', left: null, designation: '', gender: '', dob: null, father: '', address: '', home_address: '', work: '', email: '', mobile: '', pan: '', uan: '', esi_no: '', account: '', ifsc: '', pay_by: 'bank', pf: true, pf_on_full: false, pension: true, esi: 'auto', disability: false, pt_exempt: false, min_wage: '' }

export const PayEmployeePage = () => <PayrollOf><Loaded /></PayrollOf>

function Loaded() {
  const { id } = useParams()
  const { cid } = usePayroll()
  const one = useQuery<Employee>({ queryKey: ['pay-employee', id], queryFn: () => api(`/api/payroll/employees/${id}`), enabled: id !== 'new' })
  const settings = useQuery<PaySettings>({ queryKey: ['pay-settings', cid], queryFn: () => api(`/api/payroll/clients/${cid}/settings`) })
  const back = <Link to="/payroll/employees" className="inline-flex items-center gap-1 text-sm text-primary hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> Employees</Link>
  if (one.error || settings.error) return <div className="space-y-3">{back}<Refused e={one.error ?? settings.error} /></div>
  if (!settings.data || (id !== 'new' && !one.data)) return <p className="text-sm text-muted-foreground">Loading…</p>
  // the company in the top bar was changed while an employee of another one is open
  if (one.data && id !== 'new' && one.data.client_id !== cid) return <div className="space-y-3">{back}<p className="text-sm">This employee is of another company. Open the list to see the employees of the company chosen above.</p></div>
  return <div className="mx-auto max-w-6xl space-y-5">{back}<EmployeeForm key={id} e={id === 'new' ? undefined : one.data} settings={settings.data} /></div>
}

function EmployeeForm({ e, settings }: { e?: Employee; settings: PaySettings }) {
  const { cid, prepare } = usePayroll()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [f, setF] = useState<Form>(() => ({ ...BLANK, state: settings.state, ...(e ? Object.fromEntries(Object.keys(BLANK).map((k) => [k, (e as any)[k] ?? (BLANK as any)[k]])) : {}) } as Form))
  const [parts, setParts] = useState<Part[]>([{ kind: 'basic', name: 'Basic', amount: 0 }, { kind: 'hra', name: 'House rent allowance', amount: 0 }])
  const [said, setSaid] = useState('')
  const [change, setChange] = useState(false)
  const [drop, setDrop] = useState(false)
  const { data: rules } = useQuery<Rules>({ queryKey: ['pay-rules'], queryFn: () => api('/api/payroll/rules') })
  const put = (v: Partial<Form>) => { setF({ ...f, ...v }); setSaid('') }
  const whole = parts.some((p) => p.amount > 0)
  const save = useMutation({
    mutationFn: () => api<{ id: number }>(e ? `/api/payroll/employees/${e.id}` : `/api/payroll/clients/${cid}/employees`, { method: e ? 'PUT' : 'POST', body: { ...f, left: f.left || null, dob: f.dob || null, ...(!e && whole ? { salary: { starts: f.joined, parts } } : {}) } }),
    onSuccess: async (r) => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); if (e) setSaid('Saved.'); else nav(`/payroll/employees/${r.id}`, { replace: true }) },
  })
  const del = useMutation({ mutationFn: () => api(`/api/payroll/employees/${e!.id}`, { method: 'DELETE' }), onSuccess: async () => { await qc.invalidateQueries({ queryKey: ['pay-employees'] }); nav('/payroll/employees') } })
  const text = (k: keyof Form, label: string, hint?: string, type = 'text') => <div><Label hint={hint}>{label}</Label><Input type={type} aria-label={label} value={(f[k] as string) ?? ''} onChange={(x) => put({ [k]: x.target.value })} /></div>
  const now = e?.salaries.filter((s) => s.from <= new Date().toLocaleDateString('en-CA')).at(-1) ?? e?.salaries[0]
  const minimum = [...new Set(rules?.rules.filter((r) => r.kind === 'minwage' && r.state === f.state && r.in_use).flatMap((r) => r.data.rows?.map((x) => x.name) ?? []))]
  const off = [!settings.pf_on && 'PF', !settings.esi_on && 'ESI', !settings.pt_on && 'professional tax'].filter(Boolean) as string[]
  const box = (title: string, body: ReactNode, side?: ReactNode) => <Card><CardHeader><CardTitle>{title}</CardTitle>{side}</CardHeader>{body}</Card>
  return (
    <form className="space-y-5" onSubmit={(x) => { x.preventDefault(); save.mutate() }}>
      <Head title={e ? e.name : 'New employee'} about={e ? `Employee number ${e.code}. Joined ${dmy(e.joined)}.` : 'Only the number, name, state and joining day are needed to start.'}>
        {e && prepare && <Button type="button" variant="ghost" onClick={() => setDrop(true)}><Trash2 className="h-4 w-4" /> Delete</Button>}
        {prepare && <Button type="submit" disabled={save.isPending || !f.code || !f.name || !f.joined}>Save</Button>}
      </Head>
      <Said text={said} /><Refused e={save.error} />
      <fieldset disabled={!prepare} className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
        <div className="space-y-5">
          {box('Details', <CardContent className="grid gap-4 sm:grid-cols-2">
            {text('code', 'Employee number')}{text('name', 'Name')}{text('designation', 'Designation')}
            <div><Label hint="decides professional tax">State of work</Label><Select aria-label="State of work" value={f.state} onChange={(x) => put({ state: x.target.value, min_wage: '' })}>{settings.all_states.map((s) => <option key={s}>{s}</option>)}</Select></div>
            {text('joined', 'Joined on', undefined, 'date')}{text('left', 'Last working day', 'only when leaving', 'date')}
            <div><Label>Gender</Label><Select aria-label="Gender" value={f.gender} onChange={(x) => put({ gender: x.target.value })}><option value="">Not entered</option><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option></Select></div>
            {text('dob', 'Date of birth', undefined, 'date')}{text('mobile', 'Mobile')}{text('email', 'Email', undefined, 'email')}
          </CardContent>)}
          {box('For the registers', <CardContent className="grid gap-4 sm:grid-cols-2">
            {text('father', "Father's or husband's name")}{text('work', 'Nature of work', 'if more than the designation')}{text('address', 'Address')}{text('home_address', 'Permanent address', 'if another')}
          </CardContent>)}
          {box('PF, ESI and tax', <CardContent className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">{text('uan', 'UAN')}{text('esi_no', 'ESI number')}{text('pan', 'PAN')}
              {settings.esi_on && <div><Label>ESI</Label><Select aria-label="ESI" value={f.esi} onChange={(x) => put({ esi: x.target.value as Form['esi'] })}><option value="auto">By the wage limit</option><option value="yes">Always in ESI</option><option value="no">Not in ESI</option></Select></div>}</div>
            {off.length > 0 && <p className="rounded-md bg-muted px-3 py-2 text-sm">{off.join(', ').replace(/, ([^,]*)$/, ' and $1').replace(/^p(?=r)/, 'P')} {off.length > 1 ? 'do' : 'does'} not apply to this company, so nothing is cut for {off.length > 1 ? 'them' : 'it'}. To change this, open Company settings in the list of employees.</p>}
            {settings.pf_on && <Tick on={f.pf} set={(v) => put({ pf: v })}>In PF</Tick>}
            {settings.pf_on && f.pf && <><Tick on={f.pension} set={(v) => put({ pension: v })} about="Untick for those not in the pension scheme, or 58 and over">Pension member</Tick><Tick on={f.pf_on_full} set={(v) => put({ pf_on_full: v })} about="Otherwise PF is worked out up to the limit, ₹25,000 now">PF on the full wages</Tick></>}
            {settings.esi_on && <Tick on={f.disability} set={(v) => put({ disability: v })} about="The ESI wage limit is ₹25,000 instead of ₹21,000">Person with disability</Tick>}
            {settings.pt_on && <Tick on={f.pt_exempt} set={(v) => put({ pt_exempt: v })}>Exempt from professional tax</Tick>}
            {(minimum.length > 0 || f.min_wage) && <div><Label hint="a warning shows if the wages are lower">Minimum wage to check against</Label><Select aria-label="Minimum wage to check against" value={f.min_wage} onChange={(x) => put({ min_wage: x.target.value })}><option value="">Do not check</option>{[...new Set([...minimum, ...(f.min_wage ? [f.min_wage] : [])])].map((m) => <option key={m}>{m}</option>)}</Select></div>}
          </CardContent>)}
          {box('Salary is paid', <CardContent className="grid gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2"><Select aria-label="Salary is paid" value={f.pay_by} onChange={(x) => put({ pay_by: x.target.value as Form['pay_by'] })}><option value="bank">To a bank account</option><option value="other">In cash or by cheque</option></Select></div>
            {f.pay_by === 'bank' && <>{text('account', 'Account number')}{text('ifsc', 'IFSC')}</>}
          </CardContent>)}
        </div>
        <div className="space-y-5">
          {!e && box('Salary each month', <CardContent><Parts parts={parts} set={setParts} kinds={settings.part_kinds} /><Works cid={cid} parts={parts} f={f} /></CardContent>)}
          {e && box('Salary each month', now ? <><table className="w-full text-sm"><thead><tr className={TH}><th>Part of salary</th><th>Counts as wages by law?</th><th className="text-right">Amount</th></tr></thead>
            <tbody className="divide-y divide-border [&_td]:px-3 [&_td]:py-2">{now.parts.map((p) => <tr key={p.kind + p.name}><td>{p.name}</td><td>{settings.part_kinds.find((k) => k.kind === p.kind)?.wages ? 'Yes' : 'No'}</td><td className="text-right tabular-nums">{n(p.amount)}</td></tr>)}
              <tr className="font-semibold"><td colSpan={2}>Total</td><td className="text-right tabular-nums">{n(now.parts.reduce((a, p) => a + p.amount, 0))}</td></tr></tbody></table>
            <CardContent className="border-t border-border"><Works cid={cid} parts={now.parts} f={f} />
              {e.salaries.length > 1 && <ul className="mt-4 space-y-1 border-t border-border pt-3 text-sm">{[...e.salaries].reverse().map((s) => <SalaryLine key={s.id} e={e} s={s} here={s.id === now.id} />)}</ul>}</CardContent></>
            : <CardContent className="text-sm text-danger">No salary entered yet.</CardContent>,
          <>{now && <Badge tone="info" className="ml-auto mr-2">From {dmy(now.from)}</Badge>}{prepare && <Button type="button" size="sm" variant="outline" onClick={() => setChange(true)}>{now ? 'Change salary' : 'Add salary'}</Button>}</>)}
          {e && e.months.length > 0 && box('Payslips', <table className="w-full text-sm"><thead><tr className={TH}><th>Month</th><th className="text-right">Total pay</th><th className="text-right">Net pay</th><th /></tr></thead>
            <tbody className="divide-y divide-border [&_td]:px-3 [&_td]:py-2">{e.months.map((m) => <tr key={m.id}><td>{monthName(m.month)}</td><td className="text-right tabular-nums">{n(m.gross)}</td><td className="text-right tabular-nums">{n(m.net)}</td>
              <td className="text-right"><Button type="button" size="sm" variant="ghost" aria-label={`Payslip of ${monthName(m.month)}`} onClick={() => download(`/api/payroll/months/${m.id}/file/payslip-${e.id}`, `Payslip ${e.name} ${monthName(m.month)}.${settings.own_payslip ? 'docx' : 'pdf'}`)}><Download className="h-4 w-4" /></Button></td></tr>)}</tbody></table>)}
        </div>
      </fieldset>
      {change && e && <ChangeSalary e={e} f={f} parts={now?.parts ?? parts} kinds={settings.part_kinds} close={() => setChange(false)} />}
      {drop && e && <Dialog title={`Delete ${e.name}?`} close={() => setDrop(false)}><div className="space-y-4 text-sm"><p>Only for someone added by mistake. For someone who is leaving, type the last working day instead: the last salary and the records stay.</p><Problem e={del.error} /><div className="flex gap-2"><Button type="button" variant="danger" disabled={del.isPending} onClick={() => del.mutate()}>Delete</Button><Button type="button" variant="ghost" onClick={() => setDrop(false)}>Cancel</Button></div></div></Dialog>}
    </form>
  )
}

function SalaryLine({ e, s, here }: { e: Employee; s: Employee['salaries'][number]; here: boolean }) {
  const { prepare } = usePayroll()
  const qc = useQueryClient()
  const del = useMutation({ mutationFn: () => api(`/api/payroll/employees/${e.id}/salary/${s.id}`, { method: 'DELETE' }), onSuccess: () => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }) })
  return <li className="flex items-center gap-2"><span className={here ? 'font-medium' : ''}>From {dmy(s.from)}</span><span className="ml-auto tabular-nums">{money(s.parts.reduce((a, p) => a + p.amount, 0))}</span>
    {prepare && <button type="button" className="cursor-pointer p-1 text-muted-foreground hover:text-danger" aria-label={`Remove the salary from ${dmy(s.from)}`} onClick={() => { if (window.confirm(`Remove the salary from ${dmy(s.from)}? Approved months do not change.`)) del.mutate() }}><X className="h-3.5 w-3.5" /></button>}</li>
}

export function Parts({ parts, set, kinds, narrow }: { parts: Part[]; set: (p: Part[]) => void; kinds: PaySettings['part_kinds']; narrow?: boolean }) {
  const put = (i: number, v: Partial<Part>) => set(parts.map((p, k) => (k === i ? { ...p, ...v } : p)))
  return (
    <div className="space-y-2">
      {parts.map((p, i) => (
        <div key={i} className="flex flex-wrap items-center gap-2 sm:flex-nowrap">
          <Select aria-label={`Kind of part ${i + 1}`} className={narrow ? 'w-28 shrink-0' : 'w-40 shrink-0 sm:w-44'} value={p.kind} onChange={(e) => { const old = kinds.find((k) => k.kind === p.kind)?.name; const k = kinds.find((x) => x.kind === e.target.value)!; put(i, { kind: k.kind, name: p.name === old || !p.name ? k.name : p.name }) }}>{kinds.map((k) => <option key={k.kind} value={k.kind}>{k.name}</option>)}</Select>
          <Input aria-label={`Name of part ${i + 1}`} className="order-last sm:order-none" value={p.name} onChange={(e) => put(i, { name: e.target.value })} />
          <Input aria-label={`Amount of ${p.name || `part ${i + 1}`}`} type="number" min={0} step="any" className={narrow ? 'w-24 shrink-0 text-right' : 'w-28 shrink-0 text-right'} value={p.amount || ''} placeholder="0" onChange={(e) => put(i, { amount: Number(e.target.value) })} />
          <Button type="button" size="icon" variant="ghost" aria-label={`Remove ${p.name || `part ${i + 1}`}`} disabled={parts.length === 1} onClick={() => set(parts.filter((_, k) => k !== i))}><X className="h-4 w-4" /></Button>
        </div>
      ))}
      <div className="flex items-center justify-between"><Button type="button" size="sm" variant="outline" onClick={() => { const k = kinds.find((x) => !parts.some((p) => p.kind === x.kind)) ?? kinds[0]; set([...parts, { kind: k.kind, name: k.name, amount: 0 }]) }}><Plus className="h-3.5 w-3.5" /> Add a part</Button>
        <span className="pr-12 text-sm font-semibold tabular-nums">Total {money(parts.reduce((a, p) => a + p.amount, 0))}</span></div>
    </div>
  )
}

type Tried = { gross: number; left_out: number; added_back: number; wages: number; pf: number; esi: number; esi_co: number; pt: number; net: number; points: string[] }
/** What the salary gives in a full month, worked out by the server while it is typed. */
function Works({ cid, parts, f }: { cid: number; parts: Part[]; f: Form }) {
  const ask = JSON.stringify({ parts: parts.filter((p) => p.name), state: f.state, pf: f.pf, pf_on_full: f.pf_on_full, pension: f.pension, esi: f.esi, disability: f.disability, pt_exempt: f.pt_exempt, gender: f.gender })
  const [calm, setCalm] = useState(ask)
  useEffect(() => { const t = setTimeout(() => setCalm(ask), 400); return () => clearTimeout(t) }, [ask])
  const { data: r } = useQuery<Tried>({ queryKey: ['try-pay', cid, calm], queryFn: () => api(`/api/payroll/clients/${cid}/try`, { body: JSON.parse(calm) }), enabled: parts.some((p) => p.amount > 0), placeholderData: (x) => x, retry: false })
  if (!r || !parts.some((p) => p.amount > 0)) return null
  const row = (l: string, v: number, strong?: boolean) => <div className={`flex justify-between py-1 ${strong ? 'font-semibold' : ''}`}><span>{l}</span><span className="tabular-nums">{n(v)}</span></div>
  return (
    <div className="mt-4 border-t border-border pt-3 text-sm first:mt-0 first:border-0 first:pt-0">
      <p className="mb-1 font-medium">In a full month</p>
      {row('Total pay', r.gross)}{row('Wages for PF and ESI', r.wages)}{r.pf > 0 && row('PF', -r.pf)}{r.esi > 0 && row('ESI', -r.esi)}{r.pt > 0 && row('Professional tax', -r.pt)}{row('Net pay before TDS', r.net, true)}
      {r.points.map((p) => <p key={p} className="mt-1 text-xs text-warning">{p}</p>)}
    </div>
  )
}

function ChangeSalary({ e, f, parts: old, kinds, close }: { e: Employee; f: Form; parts: Part[]; kinds: PaySettings['part_kinds']; close: () => void }) {
  const { cid } = usePayroll()
  const qc = useQueryClient()
  const [parts, setParts] = useState(old)
  const [starts, setStarts] = useState(e.salaries.length ? '' : e.joined)
  const save = useMutation({ mutationFn: () => api(`/api/payroll/employees/${e.id}/salary`, { method: 'PUT', body: { starts, parts } }), onSuccess: async () => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); close() } })
  return (
    <Dialog title={e.salaries.length ? 'Change salary from a date' : 'Add salary'} close={close} wide>
      <div className="space-y-4">
        <div className="w-52"><Label>New salary from</Label><Input type="date" aria-label="New salary from" value={starts} onChange={(x) => setStarts(x.target.value)} /></div>
        <Parts parts={parts} set={setParts} kinds={kinds} />
        <Works cid={cid} parts={parts} f={f} />
        <p className="text-xs text-muted-foreground">Months already approved do not change. The same date as an earlier salary replaces that one.</p>
        <Problem e={save.error} />
        <Button type="button" disabled={!starts || save.isPending} onClick={() => save.mutate()}>Save salary</Button>
      </div>
    </Dialog>
  )
}
