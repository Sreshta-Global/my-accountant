import { useMutation, useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { monthName, usePayroll } from '@/lib/payroll'
import { HAND, unpaid, worked, type DayRow, type Days } from '@/lib/registers'
import { cn } from '@/lib/utils'
import { Empty, Refused, UploadButton } from './shared'

const tone = (c: string) => (c === 'P' ? 'text-muted-foreground' : c === '-' ? 'text-muted-foreground/50' : c === 'WO' ? 'bg-muted text-muted-foreground' : c === 'H' ? 'bg-primary/10 text-primary' : unpaid(c) ? 'bg-warning/20 text-warning' : 'bg-success/15 text-success')

export function DaysTab({ month, done }: { month: string; done: (t: string) => Promise<void> }) {
  const { cid } = usePayroll()
  const { data, error } = useQuery<Days>({ queryKey: ['pay-days', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/registers/days?month=${month}`) })
  if (!data) return <Refused e={error} />
  if (!data.rows.length) return <Empty title={`No employee in Karnataka in ${monthName(month)}`} />
  return <Grid data={data} month={month} done={done} />
}

function Grid({ data, month, done }: { data: Days; month: string; done: (t: string) => Promise<void> }) {
  const { cid, client, prepare } = usePayroll()
  const [marks, setMarks] = useState<Record<number, Record<number, string>>>({})
  const [over, setOver] = useState<Record<number, string>>({})
  const url = `/api/payroll/clients/${cid}/registers`
  const touched = [...new Set([...Object.keys(marks), ...Object.keys(over)].map(Number))]
  const up = UploadButton({ url: `${url}/days-upload?month=${month}`, onDone: (r) => { setMarks({}); setOver({}); void done(`Attendance of ${r.employees} ${r.employees === 1 ? 'employee' : 'employees'} saved. Check it, then confirm.`) } })
  const save = useMutation({
    mutationFn: (confirm: boolean) => api(`${url}/days?month=${month}`, { method: 'PUT', body: { confirm, rows: touched.map((id) => ({ id, marks: marks[id] ?? {}, overtime: Number(over[id] ?? data.rows.find((r) => r.id === id)?.overtime) || 0 })) } }),
    onSuccess: async (_, confirm) => { await done(confirm ? `The attendance of ${monthName(month)} is confirmed.` : 'Saved. Confirm it when the month is complete.'); setMarks({}); setOver({}) },
  })
  const at = (r: DayRow, i: number) => marks[r.id]?.[i + 1] ?? r.days[i]
  const next = (r: DayRow, i: number) => setMarks({ ...marks, [r.id]: { ...marks[r.id], [i + 1]: HAND[(HAND.indexOf(at(r, i)) + 1) % HAND.length] } })
  const cells = (r: DayRow) => r.days.map((_, i) => at(r, i))
  const odd = data.rows.map((r) => [r.name, cells(r).reduce((a, c) => a + unpaid(c), 0), r.unpaid] as const).filter(([, a, b]) => b !== null && a !== b)
  const names = Object.fromEntries([['P', 'Present'], ['A', 'Absent'], ['½A', 'Half day absent'], ['WO', 'Weekly off'], ['H', 'Holiday'], ...data.legend])
  const say = data.state === 'confirmed' && !touched.length ? `Confirmed by ${data.confirmed_by} on ${dmy(new Date(data.confirmed_at!).toLocaleDateString('en-CA'))}. A change has to be confirmed again.` : data.state === 'changed' ? 'Leave or employees have changed since this month was confirmed. Check it, and confirm again.' : 'Each day starts as present. Press the days that are different, then confirm the month. Form T is printed only after that.'
  return (
    <>
      <div className="flex flex-wrap items-center gap-3"><p className={cn('min-w-0 flex-1 basis-72 text-sm', data.state === 'changed' && 'text-warning')}>{say}</p>
        {prepare && <div className="flex flex-wrap gap-2"><Button variant="outline" onClick={() => download(`${url}/days.xlsx?month=${month}`, `Daily attendance ${month} ${client?.name}.xlsx`)}><Download className="h-4 w-4" /> Excel sheet</Button>{up.button}
          <Button variant="outline" disabled={!touched.length || save.isPending} onClick={() => save.mutate(false)}>Save</Button>
          <Button disabled={save.isPending || !data.ended || (data.state === 'confirmed' && !touched.length)} title={data.ended ? undefined : 'After the last day of the month'} onClick={() => save.mutate(true)}>Confirm attendance</Button></div>}</div>
      <Refused e={up.error ?? (save.error as Error | null)} />
      <Card className="relative overflow-x-auto"><table className="w-full text-xs">
        <thead><tr className="border-b border-border text-muted-foreground [&>th]:py-2 [&>th]:font-medium"><th className="sticky left-0 z-10 bg-card px-3 text-left">Employee</th>{data.weekdays.map((d, i) => <th key={i} className={cn('px-0 text-center', d === 6 && 'text-danger')}>{i + 1}</th>)}<th className="px-2 text-right">Worked</th><th className="px-3 text-right">Overtime hours</th></tr></thead>
        <tbody className="divide-y divide-border">{data.rows.map((r) => <tr key={r.id}><td className="sticky left-0 z-10 whitespace-nowrap bg-card px-3 py-1.5 font-medium">{r.name}</td>
          {cells(r).map((c, i) => <td key={i} className="p-px"><button type="button" disabled={!prepare || r.fixed[i]} onClick={() => next(r, i)} aria-label={`${r.name}, day ${i + 1}: ${names[c] ?? c}`} title={r.fixed[i] && c !== '-' ? 'From Leave. Change it there.' : names[c]}
            className={cn('block h-7 w-full min-w-7 rounded text-center text-[10px] font-medium', c.length > 3 && 'text-[8px]', tone(c), !r.fixed[i] && prepare && 'cursor-pointer hover:ring-1 hover:ring-primary', marks[r.id]?.[i + 1] && 'ring-1 ring-primary')}>{c}</button></td>)}
          <td className="px-2 text-right font-medium tabular-nums">{cells(r).reduce((a, c) => a + worked(c), 0)}</td>
          <td className="px-3 py-1"><Input type="number" min={0} max={400} step="any" disabled={!prepare} aria-label={`Overtime hours of ${r.name}`} className="ml-auto block h-7 w-16 px-2 text-right text-xs" value={over[r.id] ?? (r.overtime || '')} placeholder="0" onChange={(e) => setOver({ ...over, [r.id]: e.target.value })} /></td></tr>)}</tbody>
      </table></Card>
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">{Object.entries(names).map(([c, l]) => <span key={c}><b className={cn('rounded px-1.5 py-0.5 font-medium', tone(c))}>{c}</b> {l}</span>)}</p>
      {odd.length > 0 && <div className="rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"><p className="font-medium">Different from the salary</p>{odd.slice(0, 8).map(([name, a, b]) => <p key={name}>{name}: {a} without pay here, {b} in the salary.</p>)}{odd.length > 8 && <p>And {odd.length - 8} more.</p>}<p className="mt-1 text-xs text-muted-foreground">This page does not change any salary. For an absence, type the unpaid days under Attendance, or add the leave under Leave.</p></div>}
      {!data.leave && <p className="text-xs text-muted-foreground">Leave is not started for this company, so only Sundays are marked as the weekly off, and no holidays. Start it under Leave to bring in holidays and leave.</p>}
    </>
  )
}
