import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Download, PenLine, Plus, Trash2, X } from 'lucide-react'
import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { DAYS, howGiven, yearEnd, type Balances, type How, type LeavePage, type LeaveRule, type LeaveSetup, type LeaveType } from '@/lib/leave'
import { MONTHS, monthList, monthName, usePayMonth, usePayroll } from '@/lib/payroll'
import { Dialog } from '../Registrations'
import { Tick } from './Employees'
import { Empty, Head, Refused, TH, UploadButton } from './shared'

type Done = (t: string) => Promise<void>
type SetForm = { start: string; year_start: number; weekly_off: number[]; sat24: boolean }

function SetFields({ f, put }: { f: SetForm; put: (v: Partial<SetForm>) => void }) {
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <div><Label hint="the first month to keep here">Start from</Label><Select aria-label="Start from" value={f.start} onChange={(e) => put({ start: e.target.value })}>{[...new Set([f.start, ...monthList()])].map((m) => <option key={m} value={m}>{monthName(m)}</option>)}</Select></div>
        <div><Label>The leave year starts in</Label><Select aria-label="The leave year starts in" value={f.year_start} onChange={(e) => put({ year_start: Number(e.target.value) })}>{[1, 4, 7, 10].map((m) => <option key={m} value={m}>{MONTHS[m - 1]}</option>)}</Select></div>
      </div>
      <fieldset className="space-y-2"><legend className="mb-2 text-sm font-medium">Weekly off</legend>
        <div className="flex flex-wrap gap-x-5 gap-y-2">{DAYS.map((d, i) => <Tick key={d} on={f.weekly_off.includes(i)} set={(v) => put({ weekly_off: v ? [...f.weekly_off, i] : f.weekly_off.filter((x) => x !== i) })}>{d}</Tick>)}</div>
        {!f.weekly_off.includes(5) && <Tick on={f.sat24} set={(v) => put({ sat24: v })}>Also the second and fourth Saturday</Tick>}</fieldset>
    </>
  )
}

export function StartLeave({ data, done }: { data: LeavePage; done: Done }) {
  const { cid, client, prepare } = usePayroll()
  const [month] = usePayMonth()
  const [f, setF] = useState<SetForm>({ start: month, year_start: 1, weekly_off: [6], sat24: false })
  const [from, setFrom] = useState('')
  const go = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/leave/start`, { body: { ...f, copy_from: from ? Number(from) : null } }), onSuccess: () => done('Leave is started. Check the types of leave, then type the opening balances under Balances.') })
  return (
    <>
      <Head title="Leave" about={client?.name} />
      {!prepare ? <Empty title="Leave is not started for this company">Someone who prepares its payroll can start it.</Empty> : (
        <Card className="max-w-3xl"><CardHeader><CardTitle>Start leave for this company</CardTitle></CardHeader><CardContent className="space-y-5 text-sm">
          <p>Once started, days taken over the balance are cut from the salary as loss of pay, unless you waive them. Until then, nothing changes in the salary.</p>
          <SetFields f={f} put={(v) => setF({ ...f, ...v })} />
          <div className="max-w-sm"><Label>Types of leave to begin with</Label><Select aria-label="Types of leave to begin with" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">The usual types</option>{data.others.map((o) => <option key={o.id} value={o.id}>The types and holidays of {o.name}</option>)}</Select></div>
          {!from && <p className="text-xs text-muted-foreground">The usual types are 12 days of casual and sick leave a year, 1 day of earned leave for every 20 days worked, maternity leave, compensatory off, and leave without pay. You can change them, or add your own.</p>}
          <Refused e={go.error} />
          <Button disabled={go.isPending} onClick={() => go.mutate()}>Start leave</Button>
        </CardContent></Card>
      )}
    </>
  )
}

// ---- types ------------------------------------------------------------------------------------------------------------------
const NEW: LeaveRule = { name: '', how: 'yearly', days: 0, per: 20, part_year: true, carry: false, carry_max: null, paid: true, women: false, after: 0, all_days: false, note: '', off: false }

export function TypesTab({ data, done }: { data: LeavePage; done: Done }) {
  const { cid, prepare } = usePayroll()
  const [open, setOpen] = useState<LeaveType | 'new' | null>(null)
  const [from, setFrom] = useState('')
  const copy = useMutation({ mutationFn: () => api<{ types: number; holidays: number }>(`/api/payroll/clients/${cid}/leave/copy`, { body: { client_id: Number(from) } }), onSuccess: (r) => { setFrom(''); return done(r.types || r.holidays ? `${r.types} types of leave and ${r.holidays} holidays added.` : 'Everything that company has is already here.') } })
  return (
    <>
      <Refused e={copy.error} />
      {prepare && <div className="flex flex-wrap items-end justify-end gap-2">
        {data.others.length > 0 && <><Select aria-label="Copy from" className="w-64 max-w-full" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Copy from another company</option>{data.others.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select>{from && <Button variant="outline" disabled={copy.isPending} onClick={() => copy.mutate()}><Copy className="h-4 w-4" /> Add its types and holidays</Button>}</>}
        <Button onClick={() => setOpen('new')}><Plus className="h-4 w-4" /> New type</Button></div>}
      <Card className="relative overflow-x-auto"><table className="w-full text-sm">
        <thead><tr className={TH}><th>Type</th><th>How it is given</th><th>Left at the year end</th><th>Salary</th><th><span className="sr-only">Change</span></th></tr></thead>
        <tbody className="divide-y divide-border">{data.types.map((t) => <tr key={t.id} className="[&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top"><td className="font-medium">{t.name}{t.off && <Badge className="ml-2">Not given now</Badge>}</td><td>{howGiven(t)}</td><td>{yearEnd(t)}</td><td>{t.paid ? <Badge tone="high">Paid</Badge> : <Badge tone="medium">Loss of pay</Badge>}</td>
          <td className="text-right">{prepare && <Button size="sm" variant="outline" aria-label={`Change ${t.name}`} onClick={() => setOpen(t)}>Change</Button>}</td></tr>)}</tbody>
      </table></Card>
      <p className="text-xs text-muted-foreground">The usual types follow the Karnataka Shops Act as a starting point. Check them for each company, as factories and other states differ.</p>
      {open && <TypeForm t={open === 'new' ? null : open} close={() => setOpen(null)} done={done} />}
    </>
  )
}

function TypeForm({ t, close, done }: { t: LeaveType | null; close: () => void; done: Done }) {
  const { cid } = usePayroll()
  const [f, setF] = useState<LeaveRule>(t ?? NEW)
  const put = (v: Partial<LeaveRule>) => setF({ ...f, ...v })
  const numbered = f.how !== 'none'
  const save = useMutation({ mutationFn: (off: boolean) => api(t ? `/api/payroll/leave-types/${t.id}` : `/api/payroll/clients/${cid}/leave/types`, { method: t ? 'PUT' : 'POST', body: { ...f, off, carry: numbered && f.carry, carry_max: numbered && f.carry ? f.carry_max : null, paid: numbered || f.paid } }), onSuccess: async () => { await done('Saved.'); close() } })
  const drop = useMutation({ mutationFn: () => api(`/api/payroll/leave-types/${t!.id}`, { method: 'DELETE' }), onSuccess: async () => { await done('Deleted.'); close() } })
  return (
    <Dialog title={t ? t.name : 'New type of leave'} close={close}>
      <form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); save.mutate(f.off) }}>
        <div><Label>Name</Label><Input aria-label="Name" maxLength={60} value={f.name} onChange={(e) => put({ name: e.target.value })} /></div>
        <div><Label>How it is given</Label><Select aria-label="How it is given" value={f.how} onChange={(e) => put({ how: e.target.value as How })}><option value="yearly">A number of days a year, all at the start</option><option value="monthly">A number of days a year, a part each month</option><option value="worked">By the days worked</option><option value="hand">Added by hand when earned</option><option value="none">No number, no balance is kept</option></Select></div>
        {(f.how === 'yearly' || f.how === 'monthly') && <div className="w-40"><Label>Days a year</Label><Input type="number" aria-label="Days a year" min={0.5} step={0.5} value={f.days || ''} onChange={(e) => put({ days: Number(e.target.value) })} /></div>}
        {f.how === 'worked' && <div className="w-60"><Label>1 day for how many days worked?</Label><Input type="number" aria-label="1 day for how many days worked?" min={1} value={f.per || ''} onChange={(e) => put({ per: Number(e.target.value) })} /></div>}
        {f.how === 'yearly' && <Tick on={f.part_year} set={(v) => put({ part_year: v })} about="For those who join during the year, and for the year in which leave is started here">Fewer days for a part of a year</Tick>}
        {numbered && <div className="grid gap-4 sm:grid-cols-2"><div><Label>Left at the year end</Label><Select aria-label="Left at the year end" value={f.carry ? 'on' : 'end'} onChange={(e) => put({ carry: e.target.value === 'on' })}><option value="end">Ends</option><option value="on">Goes to the next year</option></Select></div>
          {f.carry && <div><Label hint="empty: no limit">Up to how many days</Label><Input type="number" aria-label="Up to how many days" min={0} step={0.5} value={f.carry_max ?? ''} onChange={(e) => put({ carry_max: e.target.value === '' ? null : Number(e.target.value) })} /></div>}</div>}
        {numbered && <div className="w-60"><Label hint="0: from the first day">Can be used after months of work</Label><Input type="number" aria-label="Can be used after months of work" min={0} max={60} value={f.after} onChange={(e) => put({ after: Number(e.target.value) })} /></div>}
        {!numbered && <Tick on={f.paid} set={(v) => put({ paid: v })} about="Untick for leave without pay: all of it is loss of pay">Paid leave</Tick>}
        <Tick on={f.women} set={(v) => put({ women: v })}>Only for women</Tick>
        <Tick on={f.all_days} set={(v) => put({ all_days: v })}>Count weekly offs and holidays between the dates too</Tick>
        <div><Label hint="shown when this leave is added">Reminder</Label><Input aria-label="Reminder" maxLength={300} value={f.note} onChange={(e) => put({ note: e.target.value })} /></div>
        {t && <p className="text-xs text-muted-foreground">Balances are worked out again with the changed rule. Leave of approved months stays as it was.</p>}
        <Refused e={save.error ?? drop.error} />
        <div className="flex flex-wrap gap-2"><Button type="submit" disabled={save.isPending || !f.name.trim()}>{t ? 'Save' : 'Add'}</Button>
          {t && <Button type="button" variant="outline" disabled={save.isPending} onClick={() => save.mutate(!t.off)}>{t.off ? 'Give it again' : 'Stop giving it'}</Button>}
          {t && <Button type="button" variant="ghost" className="ml-auto" disabled={drop.isPending} onClick={() => { if (window.confirm(`Delete ${t.name}?`)) drop.mutate() }}><Trash2 className="h-4 w-4" /> Delete</Button>}</div>
      </form>
    </Dialog>
  )
}

// ---- holidays and the weekly off ----------------------------------------------------------------------------------------------
export function HolidaysTab({ data, done }: { data: LeavePage; done: Done }) {
  const { cid, prepare } = usePayroll()
  const s: LeaveSetup = data.setup
  const [list, setList] = useState(s.holidays)
  const [on, setOn] = useState('')
  const [name, setName] = useState('')
  const [f, setF] = useState<SetForm>({ start: s.from!.slice(0, 7), year_start: s.year_start, weekly_off: s.weekly_off, sat24: s.sat24 })
  const keep = useMutation({ mutationFn: (holidays: typeof list) => api(`/api/payroll/clients/${cid}/leave/holidays`, { method: 'PUT', body: { holidays } }), onSuccess: () => done('Saved.') })
  const set = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/leave/setup`, { method: 'PUT', body: f }), onSuccess: () => done('Saved.') })
  const change = (next: typeof list) => { setList(next); keep.mutate(next, { onError: () => setList(list) }) }
  return (
    <div className="grid grid-cols-1 items-start gap-5 lg:grid-cols-2">
      <Card><CardHeader><CardTitle>Holidays</CardTitle></CardHeader><CardContent className="space-y-4 text-sm">
        {prepare && <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (on) { change([...list, { on, name }].sort((a, b) => a.on.localeCompare(b.on))); setOn(''); setName('') } }}>
          <div><Label>Day</Label><Input type="date" aria-label="Day" value={on} onChange={(e) => setOn(e.target.value)} /></div><div className="min-w-32 flex-1"><Label>Name</Label><Input aria-label="Name of the holiday" maxLength={60} value={name} onChange={(e) => setName(e.target.value)} /></div><Button type="submit" variant="outline" disabled={!on || keep.isPending}><Plus className="h-4 w-4" /> Add</Button></form>}
        <Refused e={keep.error} />
        {list.length ? <ul className="divide-y divide-border">{list.map((h) => <li key={h.on} className="flex items-center gap-3 py-2"><span className="w-28 tabular-nums">{dmy(h.on)}</span><span>{h.name}</span>{prepare && <button type="button" className="ml-auto cursor-pointer p-1 text-muted-foreground hover:text-danger" aria-label={`Remove ${h.name || dmy(h.on)}`} disabled={keep.isPending} onClick={() => change(list.filter((x) => x.on !== h.on))}><X className="h-3.5 w-3.5" /></button>}</li>)}</ul> : <p className="text-muted-foreground">No holidays yet.</p>}
      </CardContent></Card>
      <Card><CardHeader><CardTitle>Weekly off and leave year</CardTitle></CardHeader><CardContent className="text-sm"><fieldset disabled={!prepare} className="space-y-5"><SetFields f={f} put={(v) => { setF({ ...f, ...v }); set.reset() }} /><Refused e={set.error} />{prepare && <Button disabled={set.isPending} onClick={() => set.mutate()}>Save</Button>}</fieldset></CardContent></Card>
      <p className="text-xs text-muted-foreground lg:col-span-2">A change here is used for leave added after it. Leave already added keeps its number of days.</p>
    </div>
  )
}

// ---- balances -------------------------------------------------------------------------------------------------------------------
export function BalancesTab({ data, month, done }: { data: LeavePage; month: string; done: Done }) {
  const { cid, client, prepare } = usePayroll()
  const qc = useQueryClient()
  const [edit, setEdit] = useState(false)
  const [hand, setHand] = useState(false)
  const { data: b, error } = useQuery<Balances>({ queryKey: ['pay-leave-balances', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/leave/balances?month=${month}`) })
  const up = UploadButton({ url: `/api/payroll/clients/${cid}/leave/opening-upload`, label: 'Upload opening balances', onDone: (r) => done(`Opening balances of ${r.employees} ${r.employees === 1 ? 'employee' : 'employees'} saved.`) })
  const drop = useMutation({ mutationFn: (id: number) => api(`/api/payroll/leave-credits/${id}`, { method: 'DELETE' }), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['pay-leave-balances'] }); return done('Removed.') } })
  if (!b) return <Refused e={error} />
  const edge = 'border-l border-border'
  return (
    <>
      <Refused e={up.error ?? drop.error} />
      {prepare && <div className="flex flex-wrap justify-end gap-2"><Button variant="outline" onClick={() => download(`/api/payroll/clients/${cid}/leave/opening.xlsx`, `Opening leave balances ${client?.name}.xlsx`)}><Download className="h-4 w-4" /> Excel sheet</Button>{up.button}<Button variant="outline" onClick={() => setHand(true)}><Plus className="h-4 w-4" /> Add days by hand</Button><Button onClick={() => setEdit(true)}><PenLine className="h-4 w-4" /> Opening balances</Button></div>}
      {!b.rows.length ? <Empty title={month < b.start ? `Leave is kept here from ${monthName(b.start)}` : `No employee in ${monthName(month)}`} /> : (
        <Card className="relative overflow-x-auto"><table className="w-full text-sm">
          <thead className="text-xs text-muted-foreground [&_th]:px-3 [&_th]:py-2 [&_th]:font-medium"><tr><th rowSpan={2} className="border-b border-border text-left align-bottom">Employee</th>{b.types.map((t) => <th key={t.id} colSpan={3} className={`${edge} text-center`}>{t.name}</th>)}</tr>
            <tr className="border-b border-border">{b.types.map((t) => ['Given', 'Taken', 'Left'].map((h, i) => <th key={t.id + h} className={`text-right ${i ? '' : edge}`}>{h}</th>))}</tr></thead>
          <tbody className="divide-y divide-border">{b.rows.map((r) => <tr key={r.employee_id} className="[&>td]:px-3 [&>td]:py-2"><td className="whitespace-nowrap"><span className="font-medium">{r.name}</span><span className="ml-2 text-xs text-muted-foreground">{r.code}</span></td>
            {b.types.map((t) => { const v = r.of[t.id]; return [v.given, v.taken, v.left].map((x, i) => <td key={`${t.id}-${i}`} className={`text-right tabular-nums ${i ? '' : edge} ${!v.given && !v.taken ? 'text-muted-foreground' : i === 2 ? (x > 0 ? 'font-semibold' : 'font-semibold text-danger') : ''}`}>{x}</td>) })}</tr>)}</tbody>
        </table></Card>
      )}
      <p className="text-xs text-muted-foreground">Given is since {monthName(b.year > `${b.start}-01` ? b.year : `${b.start}-01`)}, with what came from before. Earned leave is added at the end of each month and can be used from the next.</p>
      {b.credits.length > 0 && <Card className="relative overflow-x-auto"><CardHeader><CardTitle>Days added by hand</CardTitle></CardHeader><table className="w-full text-sm"><tbody className="divide-y divide-border">{b.credits.map((x) => <tr key={x.id} className="[&>td]:px-3 [&>td]:py-2"><td className="font-medium">{x.name}</td><td>{x.type}</td><td>{dmy(x.day)}</td><td className="text-right tabular-nums">{x.days}</td><td className="text-muted-foreground">{x.note}</td><td className="text-right">{prepare && <button type="button" className="cursor-pointer p-1 text-muted-foreground hover:text-danger" aria-label={`Remove the days of ${x.name}, ${dmy(x.day)}`} disabled={drop.isPending} onClick={() => { if (window.confirm('Remove these days?')) drop.mutate(x.id) }}><X className="h-3.5 w-3.5" /></button>}</td></tr>)}</tbody></table></Card>}
      {edit && <Opening b={b} close={() => setEdit(false)} done={done} />}
      {hand && <Hand data={data} close={() => setHand(false)} done={done} />}
    </>
  )
}

function Opening({ b, close, done }: { b: Balances; close: () => void; done: Done }) {
  const { cid } = usePayroll()
  const [f, setF] = useState<Record<string, string>>({})
  const rows = b.rows.filter((r) => r.old)
  const save = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/leave/opening`, { method: 'PUT', body: { rows: Object.entries(f).map(([k, v]) => { const [e, t] = k.split('-').map(Number); return { employee_id: e, type_id: t, days: v === '' ? null : Number(v) } }) } }), onSuccess: async () => { await done('Opening balances saved.'); close() } })
  return (
    <Dialog title={`Opening balances on 1 ${monthName(b.start)}`} close={close} wide>
      <div className="space-y-4 text-sm">
        <p>Type the days each person had left on that day, with this year's days included. Where nothing is typed, yearly leave is given for the rest of the year, and earned leave starts from 0.</p>
        {rows.length ? <div className="relative max-h-[55vh] overflow-auto rounded-md border border-border"><table className="w-full"><thead><tr className={TH}><th>Employee</th>{b.types.map((t) => <th key={t.id} className="text-right">{t.name}</th>)}</tr></thead>
          <tbody className="divide-y divide-border">{rows.map((r) => <tr key={r.employee_id} className="[&>td]:px-3 [&>td]:py-1.5"><td className="font-medium">{r.name}</td>{b.types.map((t) => { const k = `${r.employee_id}-${t.id}`; return <td key={t.id}><Input type="number" min={0} step={0.5} aria-label={`${t.name} of ${r.name}`} className="ml-auto block h-8 w-24 text-right" value={f[k] ?? r.opening[t.id] ?? ''} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></td> })}</tr>)}</tbody></table></div> : <p>Everyone in this month joined after leave was started here, so there are no opening balances.</p>}
        <Refused e={save.error} />
        <div className="flex gap-2"><Button disabled={save.isPending || !Object.keys(f).length} onClick={() => save.mutate()}>Save</Button><Button variant="ghost" onClick={close}>Cancel</Button></div>
      </div>
    </Dialog>
  )
}

function Hand({ data, close, done }: { data: LeavePage; close: () => void; done: Done }) {
  const { cid } = usePayroll()
  const types = data.types.filter((t) => t.how !== 'none' && !t.off)
  const [f, setF] = useState({ employee_id: 0, type_id: (types.find((t) => t.how === 'hand') ?? types[0])?.id ?? 0, day: '', days: '1', note: '' })
  const put = (v: Partial<typeof f>) => setF({ ...f, ...v })
  const save = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/leave/credits`, { body: { ...f, days: Number(f.days) } }), onSuccess: async () => { await done('Saved.'); close() } })
  return (
    <Dialog title="Add days by hand" close={close}>
      <form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <p>For example a compensatory off for work on a Sunday. Type a number below 0, such as -1, to take days away.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div><Label>Employee</Label><Select aria-label="Employee" value={f.employee_id || ''} onChange={(e) => put({ employee_id: Number(e.target.value) })}><option value="" disabled>Choose</option>{data.people.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.code})</option>)}</Select></div>
          <div><Label>Type of leave</Label><Select aria-label="Type of leave" value={f.type_id} onChange={(e) => put({ type_id: Number(e.target.value) })}>{types.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></div>
          <div><Label>Can be used from</Label><Input type="date" aria-label="Can be used from" value={f.day} onChange={(e) => put({ day: e.target.value })} /></div>
          <div><Label>Days</Label><Input type="number" aria-label="Days" step={0.5} value={f.days} onChange={(e) => put({ days: e.target.value })} /></div>
          <div className="sm:col-span-2"><Label>Note</Label><Input aria-label="Note" maxLength={200} value={f.note} onChange={(e) => put({ note: e.target.value })} /></div>
        </div>
        <Refused e={save.error} />
        <div className="flex gap-2"><Button type="submit" disabled={save.isPending || !f.employee_id || !f.day || !Number(f.days)}>Save</Button><Button type="button" variant="ghost" onClick={close}>Cancel</Button></div>
      </form>
    </Dialog>
  )
}
