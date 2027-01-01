import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Download, Trash2, Upload } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { PageTabs } from '@/components/PageTabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { monthName, usePayMonth, usePayroll } from '@/lib/payroll'
import type { AnnualReturn, Field, Registers } from '@/lib/registers'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { DaysTab } from './RegisterDays'
import { Empty, Head, MonthPick, PayrollOf, Refused, Said, TH, n } from './shared'

export const PayRegistersPage = () => <PayrollOf><Loaded /></PayrollOf>
const TABS = [['forms', 'Registers and forms'], ['days', 'Daily attendance'], ['display', 'What to display'], ['return', 'Yearly return']] as const
type Tab = (typeof TABS)[number][0]
type Done = (t: string) => Promise<void>

function Loaded() {
  const { cid, client, prepare } = usePayroll()
  const [month] = usePayMonth()
  const qc = useQueryClient()
  const [q] = useSearchParams()
  const [tab, setTab] = useState<Tab>(TABS.find(([k]) => k === q.get('tab'))?.[0] ?? 'forms')
  const [said, setSaid] = useState('')
  const [set, setSet] = useState(false)
  const { data, error } = useQuery<Registers>({ queryKey: ['pay-registers', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/registers?month=${month}`), placeholderData: (x, q) => (q?.queryKey[1] === cid ? x : undefined) })
  const done: Done = async (t) => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); setSaid(t) }
  const change = prepare && <Button variant="outline" onClick={() => setSet(true)}>Settings</Button>
  if (!data) return <div className="mx-auto max-w-6xl space-y-5"><PageTabs /><Head title="Registers"><MonthPick /></Head><Refused e={error} /></div>
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <PageTabs />
      <Head title="Registers" about={`${client?.name}. Karnataka Shops and Commercial Establishments Act.`}>{(tab === 'forms' || tab === 'days') && <MonthPick />}{change}</Head>
      <Said text={said} /><Refused e={error} />
      {data.law === 'codes' ? <Empty title="This company is marked as not under the Karnataka Shops Act">So its registers are not prepared here. To change this, press Settings above.</Empty> : (
        <>
          <nav aria-label="Parts of registers" className="flex gap-1 overflow-x-auto">{TABS.map(([k, l]) => <button key={k} type="button" aria-current={tab === k ? 'page' : undefined} onClick={() => { setTab(k); setSaid('') }} className={cn('cursor-pointer whitespace-nowrap rounded-full px-3 py-1.5 text-sm font-medium', tab === k ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground')}>{l}</button>)}</nav>
          {tab === 'forms' && <FormsTab key={`${cid}-${month}`} data={data} month={month} done={done} go={setTab} settings={() => setSet(true)} />}
          {tab === 'days' && <DaysTab key={`${cid}-${month}`} month={month} done={done} />}
          {tab === 'display' && <DisplayTab key={cid} data={data} month={month} done={done} />}
          {tab === 'return' && <ReturnTab key={cid} done={done} />}
        </>
      )}
      {set && <SettingsForm data={data} close={() => setSet(false)} done={done} />}
    </div>
  )
}

const Note = ({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) => (
  <div className="flex flex-wrap items-start gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" /><div className="min-w-0 flex-1"><p className="font-medium">{title}</p>{children}</div>{action}</div>
)

function useSave() {
  return useMutation({ mutationFn: ({ url, name }: { url: string; name: string }) => download(url, name) })
}

function FormsTab({ data: d, month, done, go, settings }: { data: Registers; month: string; done: Done; go: (t: Tab) => void; settings: () => void }) {
  const { cid, client, prepare } = usePayroll()
  const [fill, setFill] = useState(false)
  const get = useSave()
  const url = `/api/payroll/clients/${cid}/registers/form/`
  const save = (key: string, name: string, kind = 'pdf') => get.mutate({ url: `${url}${key}?month=${month}`, name: `${name} ${client?.name} ${monthName(month)}.${kind}` })
  const btn = (key: string, name: string, label = 'PDF', kind = 'pdf', off = false) => <Button size="sm" variant="outline" aria-label={`${name}, ${label}`} disabled={off || get.isPending} onClick={() => save(key, name, kind)}><Download className="h-3.5 w-3.5" /> {label}</Button>
  const t = d.attendance === 'confirmed' && d.approved
  const count = (k: 'T' | 'F' | 'H' | 'Q') => (d.ready[k] < d.people ? <Badge tone="medium">{d.people - d.ready[k]} with details missing</Badge> : <Badge tone="high">Ready</Badge>)
  const todo = [!d.ended && `${monthName(month)} is not over yet`, d.ended && d.attendance !== 'confirmed' && (d.attendance === 'changed' ? 'Confirm attendance again' : 'Confirm attendance'), !d.approved && 'Approve the salary'].filter(Boolean) as string[]
  const row = (name: string, about: string, from: ReactNode, now: ReactNode, act: ReactNode) => <tr className="[&>td]:px-3 [&>td]:py-3 [&>td]:align-top"><td><span className="font-medium">{name}</span><span className="block text-xs text-muted-foreground">{about}</span></td><td>{from}</td><td>{now}</td><td><div className="flex justify-end gap-2">{act}</div></td></tr>
  const link = (to: string, l: string) => <Link className="text-primary hover:underline" to={to}>{l}</Link>
  if (!d.people) return <Empty title={`No employee in Karnataka in ${monthName(month)}`}>These registers are only for employees who work in Karnataka.</Empty>
  return (
    <>
      <Refused e={get.error as Error | null} />
      {d.missing.length > 0 && <Note title={`${d.missing.length} ${d.missing.length === 1 ? 'employee has' : 'employees have'} details missing`} action={prepare && <Button size="sm" variant="outline" onClick={() => setFill(true)}>Complete</Button>}><p>The forms ask for the father's or husband's name, gender, date of birth, designation and address. Without them, those places stay empty.</p></Note>}
      {(!d.employer || !d.address) && <Note title={!d.address ? "The company's address is missing" : "The employer's name is missing"} action={prepare && (d.address ? <Button size="sm" variant="outline" onClick={settings}>Add</Button> : <Link className="text-sm font-medium text-primary hover:underline" to="/payroll/employees">Employees</Link>)}><p>{d.address ? 'The forms ask for the name and address of the employer.' : 'Open Employees, then Company settings, and type the address.'}</p></Note>}
      <Card className="relative overflow-x-auto"><table className="w-full text-sm">
        <thead><tr className={TH}><th>Register or form</th><th>Filled from</th><th>Now</th><th><span className="sr-only">Download</span></th></tr></thead>
        <tbody className="divide-y divide-border">
          {row('Form T, muster roll and register of wages', 'One for each month, on A3 paper', <><button type="button" className="cursor-pointer text-primary hover:underline" onClick={() => go('days')}>Daily attendance</button> and {link('/payroll/month', 'Monthly pay')}</>, t ? count('T') : <span className="flex flex-wrap gap-1">{todo.map((x) => <Badge key={x} tone="medium">{x}</Badge>)}</span>, <>{btn('t', 'Form T', 'PDF', 'pdf', !t)}{btn('t-sheet', 'Form T', 'Excel', 'xlsx', !t)}</>)}
          {row('Form F, register of leave with wages', 'One page for each employee, kept for 3 years after the last entry', link('/payroll/leave', 'Leave'), d.leave ? count('F') : <Badge tone="medium">Start leave first</Badge>, btn('f', 'Form F', 'PDF', 'pdf', !d.leave))}
          {row('Form H, leave with wages book', 'For each employee to keep', link('/payroll/leave', 'Leave'), d.leave ? count('H') : <Badge tone="medium">Start leave first</Badge>, btn('h', 'Form H', 'PDF', 'pdf', !d.leave))}
          {row('Form Q, appointment order', 'Once, when a person joins', link('/payroll/employees', 'Employees'), count('Q'), btn('q', 'Form Q'))}
          {row('Visit book', "For the Inspector's remarks, written by hand", 'Empty pages with the company name', <Badge>Print and keep</Badge>, btn('visit', 'Visit book'))}
        </tbody></table></Card>
      <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-xs text-muted-foreground">{d.others > 0 && `${d.others} ${d.others === 1 ? 'employee who works' : 'employees who work'} in another state ${d.others === 1 ? 'is' : 'are'} left out. `}Other registers are kept till the end of the next calendar year.</p>
        <Button disabled={!t || get.isPending} onClick={() => save('month', 'Registers', 'zip')}><Download className="h-4 w-4" /> Registers of {monthName(month)}</Button></div>
      {fill && <Details month={month} close={() => setFill(false)} done={done} />}
    </>
  )
}

type Detail = { id: number; code: string; name: string; father: string; address: string; designation: string; gender: string; dob: string }
function Details({ month, close, done }: { month: string; close: () => void; done: Done }) {
  const { cid } = usePayroll()
  const { data } = useQuery<Detail[]>({ queryKey: ['pay-register-details', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/registers/details?month=${month}`) })
  const [f, setF] = useState<Record<number, Partial<Detail>>>({})
  const save = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/registers/details`, { method: 'PUT', body: { rows: Object.entries(f).map(([id, v]) => ({ id: Number(id), ...v, dob: v.dob || null })) } }), onSuccess: async () => { await done('Saved.'); close() } })
  const put = (id: number, v: Partial<Detail>) => setF({ ...f, [id]: { ...f[id], ...v } })
  return (
    <Dialog title="Details for the forms" close={close} wide>
      <div className="space-y-4 text-sm">
        <div className="relative max-h-[55vh] overflow-auto rounded-md border border-border"><table className="w-full min-w-[56rem]"><thead><tr className={TH}><th className="sticky left-0 z-10 bg-card">Employee</th><th>Father's or husband's name</th><th>Gender</th><th>Date of birth</th><th>Designation</th><th>Address</th></tr></thead>
          <tbody className="divide-y divide-border">{data?.map((r) => <tr key={r.id} className="[&>td]:px-3 [&>td]:py-1.5"><td className="sticky left-0 z-10 whitespace-nowrap bg-card"><Link className="font-medium hover:underline" to={`/payroll/employees/${r.id}`}>{r.name}</Link></td>
            <td><Input className="h-8" maxLength={120} aria-label={`Father's or husband's name of ${r.name}`} value={f[r.id]?.father ?? r.father} onChange={(e) => put(r.id, { father: e.target.value })} /></td>
            <td><Select className="h-8 w-28" aria-label={`Gender of ${r.name}`} value={f[r.id]?.gender ?? r.gender} onChange={(e) => put(r.id, { gender: e.target.value })}><option value="">Choose</option><option value="F">Female</option><option value="M">Male</option><option value="O">Other</option></Select></td>
            <td><Input type="date" className="h-8 w-36" aria-label={`Date of birth of ${r.name}`} value={f[r.id]?.dob ?? r.dob} onChange={(e) => put(r.id, { dob: e.target.value })} /></td><td><Input className="h-8" maxLength={80} aria-label={`Designation of ${r.name}`} value={f[r.id]?.designation ?? r.designation} onChange={(e) => put(r.id, { designation: e.target.value })} /></td>
            <td><Input className="h-8" maxLength={300} aria-label={`Address of ${r.name}`} value={f[r.id]?.address ?? r.address} onChange={(e) => put(r.id, { address: e.target.value })} /></td></tr>)}</tbody></table></div>
        <p className="text-xs text-muted-foreground">For many employees, the Excel sheet under Employees has all of these columns too.</p>
        <Refused e={save.error} />
        <div className="flex gap-2"><Button disabled={save.isPending || !Object.keys(f).length} onClick={() => save.mutate()}>Save</Button><Button variant="ghost" onClick={close}>Cancel</Button></div>
      </div>
    </Dialog>
  )
}

function SettingsForm({ data, close, done }: { data: Registers; close: () => void; done: Done }) {
  const { cid } = usePayroll()
  const [f, setF] = useState({ law: data.law, hours: data.hours, employer: data.employer, employer_address: data.employer_address })
  const save = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/registers`, { method: 'PUT', body: f }), onSuccess: async () => { await done('Saved.'); close() } })
  return (
    <Dialog title="Settings of the registers" close={close}>
      <form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <div><Label>Law for this company</Label><Select aria-label="Law for this company" value={f.law} onChange={(e) => setF({ ...f, law: e.target.value as Registers['law'] })}><option value="shops">Karnataka Shops Act</option><option value="codes">Not under it, such as a company under the labour codes</option></Select>
          <p className="mt-1 text-xs text-muted-foreground">Since 4 September 2026, the Act exempts establishments of 10 or more workers that are registered under the OSH Code. Confirm this with the Labour Department before you stop any register.</p></div>
        {f.law === 'shops' && <><div><Label hint="such as a partner, director or owner">Name of the employer</Label><Input aria-label="Name of the employer" maxLength={200} value={f.employer} onChange={(e) => setF({ ...f, employer: e.target.value })} /></div>
          <div><Label>Address of the employer</Label><Input aria-label="Address of the employer" maxLength={300} value={f.employer_address} onChange={(e) => setF({ ...f, employer_address: e.target.value })} /></div>
          <div className="w-44"><Label>Hours of work in a day</Label><Input type="number" aria-label="Hours of work in a day" min={0.5} max={12} step={0.5} value={f.hours || ''} onChange={(e) => setF({ ...f, hours: Number(e.target.value) })} /></div></>}
        <Refused e={save.error} />
        <div className="flex gap-2"><Button type="submit" disabled={save.isPending || !f.hours}>Save</Button><Button type="button" variant="ghost" onClick={close}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}

// ---- what to display ----------------------------------------------------------------------------------------------------------
function DisplayTab({ data, month, done }: { data: Registers; month: string; done: Done }) {
  const { cid, client, prepare } = usePayroll()
  const get = useSave()
  const url = `/api/payroll/clients/${cid}/registers`
  const board = useMutation({ mutationFn: (checked: boolean) => api(`${url}/board`, { method: 'PUT', body: { checked } }), onSuccess: () => done('Saved.') })
  const row = (name: string, about: string, now: ReactNode, act: ReactNode) => <tr className="[&>td]:px-3 [&>td]:py-3 [&>td]:align-top"><td><span className="font-medium">{name}</span><span className="block text-xs text-muted-foreground">{about}</span></td><td>{now}</td><td><div className="flex justify-end gap-2">{act}</div></td></tr>
  const file = (key: 'certificate' | 'extracts') => <FileOf key={key} url={`${url}/files/${key}`} name={data.files[key]} done={done} />
  return (
    <>
      <Refused e={(get.error ?? board.error) as Error | null} />
      <Card className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className={TH}><th>To put up where employees can read it</th><th>Now</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody className="divide-y divide-border">
        {row('Form P, weekly holiday notice', 'Filled from the weekly off under Leave', <Badge tone="high">Ready</Badge>, <Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/form/p?month=${month}`, name: `Form P ${client?.name}.pdf` })}><Download className="h-3.5 w-3.5" /> PDF</Button>)}
        {row('Form C, registration certificate', data.files.certificate ?? 'A copy of the certificate', data.files.certificate ? <Badge tone="high">Uploaded</Badge> : <Badge tone="medium">Not uploaded</Badge>, file('certificate'))}
        {row('Extracts of the Act and Rules', data.files.extracts ?? 'In Kannada and the language of most employees', data.files.extracts ? <Badge tone="high">Uploaded</Badge> : <Badge tone="medium">Not uploaded</Badge>, file('extracts'))}
        {row('Name board', 'Kannada on top and more prominent', data.board ? <><Badge tone="high">Checked</Badge><span className="block text-xs text-muted-foreground">{data.board.by}, {dmy(new Date(data.board.at).toLocaleDateString('en-CA'))}</span></> : <Badge>Not checked</Badge>, prepare && <Button size="sm" variant="outline" disabled={board.isPending} onClick={() => board.mutate(!data.board)}>{data.board ? 'Undo' : 'Mark as checked'}</Button>)}
      </tbody></table></Card>
    </>
  )
}

function FileOf({ url, name, done }: { url: string; name?: string; done: Done }) {
  const { prepare } = usePayroll()
  const ref = useRef<HTMLInputElement>(null)
  const go = useMutation({ mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api(url, { form }) }, onSuccess: () => done('Uploaded.') })
  const drop = useMutation({ mutationFn: () => api(url, { method: 'DELETE' }), onSuccess: () => done('Removed.') })
  const e = (go.error ?? drop.error) as Error | null
  return (
    <div className="space-y-2"><div className="flex justify-end gap-2">
      {name && <Button size="sm" variant="outline" onClick={() => download(url, name)}><Download className="h-3.5 w-3.5" /> Open</Button>}
      {prepare && <><input ref={ref} type="file" accept=".pdf,.png,.jpg,.jpeg" className="hidden" aria-label="Choose the file" onChange={(x) => { const f = x.target.files?.[0]; x.target.value = ''; if (f) go.mutate(f) }} /><Button size="sm" variant="outline" disabled={go.isPending} onClick={() => ref.current?.click()}><Upload className="h-3.5 w-3.5" /> {name ? 'Replace' : 'Upload'}</Button></>}
      {prepare && name && <Button size="sm" variant="ghost" aria-label={`Remove ${name}`} disabled={drop.isPending} onClick={() => { if (window.confirm(`Remove ${name}?`)) drop.mutate() }}><Trash2 className="h-3.5 w-3.5" /></Button>}
    </div>{e && <p role="alert" className="text-xs text-danger">{e.message}</p>}</div>
  )
}

// ---- the yearly return ----------------------------------------------------------------------------------------------------------
function ReturnTab({ done }: { done: Done }) {
  const { cid } = usePayroll()
  const now = new Date()
  const [q] = useSearchParams()
  const [year, setYear] = useState(Number(q.get('year')) || Math.max(2026, now.getMonth() === 0 ? now.getFullYear() - 1 : now.getFullYear()))
  const { data, error } = useQuery<AnnualReturn>({ queryKey: ['pay-return', cid, year], queryFn: () => api(`/api/payroll/clients/${cid}/registers/return?year=${year}`) })
  if (!data) return <Refused e={error} />
  return <ReturnForm key={`${year}-${JSON.stringify(data.typed)}`} r={data} year={year} setYear={setYear} done={done} />
}

const list = (xs: string[]) => xs.map(monthName).join(', ')
function ReturnForm({ r, year, setYear, done }: { r: AnnualReturn; year: number; setYear: (y: number) => void; done: Done }) {
  const { cid, client, prepare } = usePayroll()
  const [f, setF] = useState<Record<string, string | number>>(r.typed)
  const url = `/api/payroll/clients/${cid}/registers/return`
  const save = useMutation({ mutationFn: () => api(`${url}?year=${year}`, { method: 'PUT', body: { typed: f } }), onSuccess: () => done('Saved.') })
  const get = useSave()
  const dirty = JSON.stringify(f) !== JSON.stringify(r.typed)
  const v = r.values
  const field = (x: Field) => <div key={x.key} className={x.key === 'contractors' ? 'sm:col-span-2' : ''}><Label>{x.label}</Label>{x.kind === 'yesno' ? <Select aria-label={x.label} value={f[x.key] ?? ''} onChange={(e) => setF({ ...f, [x.key]: e.target.value })}><option value="">Not entered</option><option value="yes">Yes</option><option value="no">No</option></Select>
    : <Input type={x.kind === 'number' ? 'number' : 'text'} min={0} step="any" maxLength={600} aria-label={x.label} value={f[x.key] ?? ''} onChange={(e) => setF({ ...f, [x.key]: e.target.value })} />}</div>
  const row = (l: string, x: ReactNode) => <div key={l} className="flex justify-between gap-4 py-1.5"><span className="text-muted-foreground">{l}</span><span className="text-right font-medium tabular-nums">{x}</span></div>
  const by = (k: (s: string) => string) => `${n(v[k('men')])} men, ${n(v[k('women')])} women${v[k('unknown')] ? `, ${n(v[k('unknown')])} not entered` : ''}`
  return (
    <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
      <div className="flex flex-wrap items-center gap-3"><Select className="w-28" aria-label="Year" value={year} onChange={(e) => setYear(Number(e.target.value))}>{r.years.map((y) => <option key={y} value={y}>{y}</option>)}</Select><p className="text-sm">Form U, combined annual return. Due by {dmy(r.due)}.</p>
        <div className="ml-auto flex gap-2"><Button type="button" variant="outline" disabled={dirty || get.isPending} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}.pdf?year=${year}`, name: `Form U ${year} ${client?.name}.pdf` })}><Download className="h-4 w-4" /> PDF</Button>{prepare && <Button type="submit" disabled={save.isPending}>Save</Button>}</div></div>
      <Refused e={(save.error ?? get.error) as Error | null} />
      {(r.no_days.length > 0 || r.no_pay.length > 0) && <Note title="Some months are not counted yet">{r.no_days.length > 0 && <p>Attendance is not confirmed for {list(r.no_days)}.</p>}{r.no_pay.length > 0 && <p>The salary is not approved for {list(r.no_pay)}.</p>}</Note>}
      {v.unknown > 0 && <Note title={`${v.unknown} ${v.unknown === 1 ? 'employee has' : 'employees have'} no gender entered`}><p>The return asks for men and women separately. Add it under Employees.</p></Note>}
      <fieldset disabled={!prepare} className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
        <div className="space-y-5">
          <Card><CardHeader><CardTitle>Filled by the app</CardTitle></CardHeader><CardContent className="text-sm">
            {row('Employees at the start of the year', v.start)}{row('Employees at the end of the year', v.end)}{row('Employees who left', v.left)}{row('Persons who worked', by((s) => s))}{row('Days worked', by((s) => `${s}_days`))}{row('Hours worked', by((s) => `${s}_hours`))}{row('Total wages paid', `₹${n(Math.round(v.wages))}`)}
            {row('Took earned leave', by((s) => `el_${s}_took`))}{row('Days of earned leave', by((s) => `el_${s}_days`))}{row('Took sick or other leave', by((s) => `sl_${s}_took`))}{row('Days of sick or other leave', by((s) => `sl_${s}_days`))}
          </CardContent></Card>
          <Card><CardHeader><CardTitle>Not in Payroll</CardTitle></CardHeader><CardContent className="space-y-4 text-sm"><p>{r.early ? 'Payroll starts from April 2026. Type the totals of January to March 2026 here, and they are added to the figures above.' : 'If some months were paid outside Payroll, type their totals here, and they are added to the figures above.'}</p><div className="grid gap-4 sm:grid-cols-2">{r.before.map(field)}</div></CardContent></Card>
          <p className="text-xs text-muted-foreground">The app does not file the return. File it yourself on the Labour Department's website, and copy the figures from here.</p>
        </div>
        <div className="space-y-5">{r.sections.map((s) => <Card key={s.title}><CardHeader><CardTitle>{s.title}</CardTitle></CardHeader><CardContent className="grid items-end gap-4 sm:grid-cols-2">{s.fields.map(field)}</CardContent></Card>)}</div>
      </fieldset>
    </form>
  )
}
