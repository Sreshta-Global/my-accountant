import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { days, type LeaveEntry, type LeavePage, type LeaveTried } from '@/lib/leave'
import { monthName, usePayMonth, usePayroll } from '@/lib/payroll'
import { cn, money } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { BalancesTab, HolidaysTab, StartLeave, TypesTab } from './LeaveSetup'
import { Empty, Head, MonthPick, PayrollOf, Refused, Said, TH, UploadButton } from './shared'

export const PayLeavePage = () => <PayrollOf><Loaded /></PayrollOf>
const TABS = [['taken', 'Leave taken'], ['balances', 'Balances'], ['types', 'Types of leave'], ['holidays', 'Holidays']] as const
type Tab = (typeof TABS)[number][0]

function Loaded() {
  const { cid, client } = usePayroll()
  const [month] = usePayMonth()
  const qc = useQueryClient()
  const [tab, setTab] = useState<Tab>('taken')
  const [said, setSaid] = useState('')
  const { data, error } = useQuery<LeavePage>({ queryKey: ['pay-leave', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/leave?month=${month}`), placeholderData: (x, q) => (q?.queryKey[1] === cid ? x : undefined) })
  const done = async (text: string) => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); setSaid(text) }
  const about = { taken: `Who was on leave in ${monthName(month)}, and what is cut from the salary.`, balances: `What each person has left at the end of ${monthName(month)}.`, types: `The types of leave of ${client?.name}.`, holidays: 'Days that are not counted as leave.' }[tab]
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {!data ? <><Head title="Leave"><MonthPick /></Head><Refused e={error} /></> : !data.started ? <StartLeave key={cid} data={data} done={done} /> : (
        <>
          <Head title="Leave" about={about}>{(tab === 'taken' || tab === 'balances') && <MonthPick />}</Head>
          <nav aria-label="Parts of leave" className="flex gap-1 overflow-x-auto border-b border-border">{TABS.map(([k, l]) => <button key={k} type="button" aria-current={tab === k ? 'page' : undefined} onClick={() => { setTab(k); setSaid('') }} className={cn('-mb-px cursor-pointer whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', tab === k ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{l}</button>)}</nav>
          <Said text={said} /><Refused e={error} />
          {tab === 'taken' && <Taken key={`${cid}-${month}`} data={data} month={month} done={done} />}
          {tab === 'balances' && <BalancesTab key={`${cid}-${month}`} data={data} month={month} done={done} />}
          {tab === 'types' && <TypesTab key={cid} data={data} done={done} />}
          {tab === 'holidays' && <HolidaysTab key={`${cid}-${JSON.stringify(data.setup)}`} data={data} done={done} />}
        </>
      )}
    </div>
  )
}

const when = (x: LeaveEntry) => (x.start === x.end ? `${dmy(x.start)}${x.days === 0.5 ? ', half day' : ''}` : `${dmy(x.start)} to ${dmy(x.end)}`)
const sum = (xs: LeaveEntry[], k: 'days' | 'over' | 'paid' | 'paid_also' | 'lop' | 'waived' | 'cut' | 'kept') => xs.reduce((a, x) => a + x[k], 0)

function Taken({ data, month, done }: { data: LeavePage; month: string; done: (t: string) => Promise<void> }) {
  const { cid, client, prepare } = usePayroll()
  const [open, setOpen] = useState<LeaveEntry | 'new' | null>(null)
  const up = UploadButton({ url: `/api/payroll/clients/${cid}/leave/upload`, onDone: (r) => done(`${r.added} ${r.added === 1 ? 'leave' : 'leaves'} added from the sheet.`) })
  const xs = data.entries
  const people = new Set(xs.map((x) => x.employee_id)).size
  const early = !!data.setup.from && month < data.setup.from.slice(0, 7)
  const table = (rows: LeaveEntry[]) => (
    <Card className="relative overflow-x-auto">
      <table className="w-full text-sm">
        <thead><tr className={TH}><th>Employee</th><th>Leave</th><th>Dates</th><th className="text-right">Days</th><th className="text-right">From balance</th><th className="text-right">Loss of pay</th><th>Now</th><th><span className="sr-only">Change</span></th></tr></thead>
        <tbody className="divide-y divide-border">{rows.map((x) => (
          <tr key={x.id} className="[&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
            <td><span className="font-medium">{x.name}</span><span className="ml-2 text-xs text-muted-foreground">{x.code}</span></td>
            <td>{x.type}{x.paid_also > 0 && <span className="block text-xs text-muted-foreground">{days(x.paid_also)} from {x.also}</span>}{x.note && <span className="block text-xs text-muted-foreground">{x.note}</span>}</td>
            <td className="whitespace-nowrap">{when(x)}</td><td className="text-right tabular-nums">{x.days}</td><td className="text-right tabular-nums">{x.paid + x.paid_also}</td><td className="text-right tabular-nums">{x.lop}</td>
            <td>{x.lop > 0 ? <Badge tone="medium">{days(x.lop)} loss of pay</Badge> : x.waived > 0 ? null : <Badge tone="high">Paid</Badge>}
              {x.waived > 0 && <><Badge tone="info" className={x.lop > 0 ? 'ml-1' : ''}>{days(x.waived)} waived</Badge><span className="block text-xs text-muted-foreground">{x.waived_by}: {x.reason}</span></>}</td>
            <td className="text-right">{prepare && !x.locked && <Button size="sm" variant="outline" aria-label={`Change the leave of ${x.name}, ${when(x)}`} onClick={() => setOpen(x)}>{x.lop > 0 ? 'Waive or change' : 'Change'}</Button>}</td>
          </tr>))}</tbody>
      </table>
    </Card>
  )
  return (
    <>
      <Refused e={up.error} />
      {prepare && <div className="flex flex-wrap justify-end gap-2"><Button variant="outline" onClick={() => download(`/api/payroll/clients/${cid}/leave/template.xlsx`, `Leave ${client?.name}.xlsx`)}><Download className="h-4 w-4" /> Excel sheet</Button>{up.button}<Button onClick={() => setOpen('new')}><Plus className="h-4 w-4" /> Add leave</Button></div>}
      {data.locked && <p className="rounded-md border border-border bg-muted/50 px-3 py-2 text-sm">The salary of {monthName(month)} is approved, so its leave is locked.</p>}
      {xs.length > 0 && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{([['Days of leave', sum(xs, 'days'), `${people} ${people === 1 ? 'employee' : 'employees'}`], ['Paid from balance', sum(xs, 'paid') + sum(xs, 'paid_also'), ''], ['Loss of pay', sum(xs, 'lop'), `About ${money(sum(xs, 'cut'))} cut`], ['Loss of pay waived', sum(xs, 'waived'), sum(xs, 'kept') ? `About ${money(sum(xs, 'kept'))} paid all the same` : '']] as const).map(([l, v, s]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold tabular-nums">{v}</p>{s && <p className="text-xs text-muted-foreground">{s}</p>}</CardContent></Card>)}</div>}
      {xs.length ? table(xs) : <Empty title={early ? `Leave is kept here from ${monthName(data.setup.from!)}` : `No leave in ${monthName(month)}`}>{early ? 'Choose a later month above.' : 'Add leave one by one, or fill the Excel sheet and upload it.'}</Empty>}
      <p className="text-xs text-muted-foreground">Loss of pay goes into the salary by itself. Once the salary of a month is approved, its leave is locked with it.</p>
      {data.later.length > 0 && <><h2 className="font-semibold">In later months</h2>{table(data.later)}</>}
      {open && <LeaveForm data={data} month={month} x={open === 'new' ? null : open} close={() => setOpen(null)} done={done} />}
    </>
  )
}

function LeaveForm({ data, month, x, close, done }: { data: LeavePage; month: string; x: LeaveEntry | null; close: () => void; done: (t: string) => Promise<void> }) {
  const { cid } = usePayroll()
  const types = data.types.filter((t) => !t.off || t.id === x?.type_id)
  const [f, setF] = useState({ employee_id: x?.employee_id ?? 0, type_id: x?.type_id ?? types[0]?.id ?? 0, start: x?.start ?? '', end: x?.end ?? '', days: x ? String(x.days) : '', also_id: x?.also_id ?? null, note: x?.note ?? '' })
  const [way, setWay] = useState<'cut' | 'also' | 'waive'>(x?.asked ? 'waive' : x?.also_id ? 'also' : 'cut')
  const [waived, setWaived] = useState(x?.asked ? String(x.asked) : '')
  const [reason, setReason] = useState(x?.reason ?? '')
  const put = (v: Partial<typeof f>) => setF({ ...f, ...v })
  const ready = !!f.employee_id && !!f.type_id && !!f.start
  const plain = { ...f, end: f.end || f.start, days: f.days ? Number(f.days) : null, also_id: null as number | null }
  const body = (w = way) => ({ ...plain, also_id: w === 'also' ? f.also_id : null, waived: w === 'waive' ? Number(waived) || 0 : 0, reason: w === 'waive' ? reason : '' })
  // what it would do before any choice for the extra days, and with the choice
  const tail = x ? `?entry=${x.id}` : ''
  const ask = JSON.stringify([plain, way === 'cut' ? null : { ...body(), reason: 'x' }])
  const [calm, setCalm] = useState(ask)
  useEffect(() => { const t = setTimeout(() => setCalm(ask), 350); return () => clearTimeout(t) }, [ask])
  const { data: got, error } = useQuery<[LeaveTried, LeaveTried]>({
    queryKey: ['try-leave', cid, x?.id, calm], enabled: ready && !!JSON.parse(calm)[0].start && !!JSON.parse(calm)[0].employee_id, retry: false, placeholderData: (p) => p,
    queryFn: async () => { const [a, b] = JSON.parse(calm); const one = await api<LeaveTried>(`/api/payroll/clients/${cid}/leave/try${tail}`, { body: a }); return [one, b ? await api<LeaveTried>(`/api/payroll/clients/${cid}/leave/try${tail}`, { body: b }) : one] },
  })
  const over = got ? sum(got[0].entries, 'over') : 0
  const save = useMutation({
    mutationFn: () => api<{ months?: string[] }>(x ? `/api/payroll/leave/${x.id}` : `/api/payroll/clients/${cid}/leave`, { method: x ? 'PUT' : 'POST', body: over ? body() : body('cut') }),
    onSuccess: async (r) => { const other = [...new Set(r.months ?? [])].filter((m) => m !== month); await done(other.length ? `Saved. Part or all of it is in ${other.map(monthName).join(' and ')}.` : 'Saved.'); close() },
  })
  const drop = useMutation({ mutationFn: () => api(`/api/payroll/leave/${x!.id}`, { method: 'DELETE' }), onSuccess: async () => { await done('Removed.'); close() } })
  const shown = got?.[1].entries ?? []
  const type = data.types.find((t) => t.id === f.type_id)
  const pick = (k: typeof way, title: string, about: string) => <label className="flex cursor-pointer items-start gap-2.5"><input type="radio" name="extra" className="mt-0.5 h-4 w-4" checked={way === k} onChange={() => { setWay(k); if (k === 'waive' && !waived) setWaived(String(over)); if (k === 'also' && !f.also_id) put({ also_id: got?.[0].others[0]?.id ?? null }) }} /><span><span className="font-medium">{title}</span><span className="block text-xs text-muted-foreground">{about}</span></span></label>
  const problem = error ?? save.error ?? drop.error
  return (
    <Dialog title={x ? `Leave of ${x.name}` : 'Add leave'} close={close} wide>
      <form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <div className="grid grid-cols-1 items-start gap-5 md:grid-cols-2">
          <div className="space-y-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div><Label>Employee</Label><Select aria-label="Employee" disabled={!!x} value={f.employee_id || ''} onChange={(e) => put({ employee_id: Number(e.target.value) })}><option value="" disabled>Choose</option>{data.people.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.code})</option>)}</Select></div>
              <div><Label>Type of leave</Label><Select aria-label="Type of leave" value={f.type_id} onChange={(e) => put({ type_id: Number(e.target.value), also_id: null })}>{types.map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}</Select></div>
              <div><Label>From</Label><Input type="date" aria-label="From" value={f.start} onChange={(e) => put({ start: e.target.value, end: !f.end || f.end < e.target.value ? e.target.value : f.end })} /></div>
              <div><Label>To</Label><Input type="date" aria-label="To" min={f.start} value={f.end} onChange={(e) => put({ end: e.target.value })} /></div>
              <div><Label hint="empty: counted">Days</Label><Input type="number" aria-label="Days" min={0.5} step={0.5} placeholder={got && !f.days ? String(sum(got[0].entries, 'days')) : ''} value={f.days} onChange={(e) => put({ days: e.target.value })} /></div>
              <div><Label hint="if needed">Note</Label><Input aria-label="Note" maxLength={200} value={f.note} onChange={(e) => put({ note: e.target.value })} /></div>
            </div>
            <p className="text-xs text-muted-foreground">{type?.all_days ? 'All days between the dates are counted for this type.' : 'Weekly offs and holidays between the dates are not counted.'} Type 0.5 for a half day.</p>
            {type?.note && <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs">{type.note}</p>}
          </div>
          <div className="space-y-4">
            {got && !error && ready && <Card><CardHeader><CardTitle>What this does</CardTitle></CardHeader><CardContent className="space-y-3">{shown.map((e) => (
              <div key={e.start} className="space-y-1">{shown.length > 1 && <p className="font-medium">{monthName(e.month)}, {days(e.days)}</p>}
                {([[`${e.type} left before this`, e.left_before], ['Paid from the balance', e.paid], [`Taken from ${e.also}`, e.paid_also || null], ['Waived, paid all the same', e.waived || null]] as const).map(([l, v]) => v !== null && <div key={l} className="flex justify-between gap-3"><span className="text-muted-foreground">{l}</span><span className="whitespace-nowrap tabular-nums">{days(v)}</span></div>)}
                <div className="flex justify-between gap-3 border-t border-border pt-2 font-semibold"><span>Loss of pay in {monthName(e.month)}</span><span className="whitespace-nowrap tabular-nums">{e.lop ? `${days(e.lop)}, about ${money(e.cut)}` : 'None'}</span></div>
              </div>))}</CardContent></Card>}
            {over > 0 && !error && <fieldset className="space-y-3 rounded-lg border border-border p-4"><legend className="px-1 font-medium">For the {days(over)} over the balance</legend>
              {pick('cut', 'Cut as loss of pay', 'The usual choice')}
              {(got![0].others.length > 0 || way === 'also') && pick('also', 'Take from another leave', 'What is still over becomes loss of pay')}
              {way === 'also' && <Select aria-label="Take from" className="ml-6 w-auto max-w-full" value={f.also_id ?? ''} onChange={(e) => put({ also_id: Number(e.target.value) })}>{[...got![0].others, ...(f.also_id && !got![0].others.some((o) => o.id === f.also_id) ? [{ id: f.also_id, name: x?.also ?? '', left: 0 }] : [])].map((o) => <option key={o.id} value={o.id}>{o.name}, {days(o.left)} left</option>)}</Select>}
              {pick('waive', 'Waive the loss of pay', 'The salary is paid for these days. Your name and the reason are kept.')}
              {way === 'waive' && <div className="ml-6 grid grid-cols-[6rem_1fr] gap-3"><div><Label>Days</Label><Input type="number" aria-label="Days waived" min={0.5} max={over} step={0.5} value={waived} onChange={(e) => setWaived(e.target.value)} /></div><div><Label>Reason</Label><Input aria-label="Reason" maxLength={200} value={reason} onChange={(e) => setReason(e.target.value)} /></div></div>}
            </fieldset>}
          </div>
        </div>
        <Refused e={ready ? problem : null} />
        <div className="flex flex-wrap gap-2"><Button type="submit" disabled={!ready || !!error || save.isPending || calm !== ask || (over > 0 && way === 'waive' && (!reason.trim() || !Number(waived)))}>Save</Button><Button type="button" variant="ghost" onClick={close}>Cancel</Button>
          {x && <Button type="button" variant="ghost" className="ml-auto" disabled={drop.isPending} onClick={() => { if (window.confirm(`Remove this leave of ${x.name}?`)) drop.mutate() }}><Trash2 className="h-4 w-4" /> Remove</Button>}</div>
      </form>
    </Dialog>
  )
}
