import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Copy, Download } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { FIRST, monthName, usePayMonth, usePayroll, type Given, type PayMonth } from '@/lib/payroll'
import { Empty, Head, MonthPick, PayrollOf, Refused, Said, TH, UploadButton } from './shared'

const COLS: [keyof Given, string][] = [['off', 'Unpaid days'], ['overtime', 'Overtime ₹'], ['bonus', 'Bonus or incentive ₹'], ['arrears', 'Arrears ₹'], ['loan', 'Loan recovery ₹'], ['tds', 'TDS ₹']]

export const PayAttendancePage = () => <PayrollOf><Loaded /></PayrollOf>

function Loaded() {
  const { cid } = usePayroll()
  const [month] = usePayMonth()
  const { data, error } = useQuery<PayMonth>({ queryKey: ['pay-month', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/months/${month}`) })
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {data ? <Sheet key={`${cid}-${month}`} m={data} /> : <><Head title="Attendance and other payments"><MonthPick /></Head><Refused e={error} /></>}
    </div>
  )
}

function Sheet({ m }: { m: PayMonth }) {
  const { cid, client, prepare } = usePayroll()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [typed, setTyped] = useState<Record<number, Given>>({})
  const [said, setSaid] = useState('')
  const base = `/api/payroll/clients/${cid}/months/${m.month}`
  const kept = m.rows.some((r) => r.leave)  // leave is kept here, so loss of pay comes from there
  const locked = m.status === 'approved' || !prepare
  const of = (id: number, given: Given, k: keyof Given) => typed[id]?.[k] ?? given[k] ?? 0
  const fresh = () => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') })
  const dirty = Object.keys(typed).length > 0
  const save = useMutation({
    mutationFn: (_go: boolean) => api(base, { method: 'PUT', body: { rows: m.rows.map((r) => ({ employee_id: r.employee_id, ...Object.fromEntries(COLS.map(([k]) => [k, of(r.employee_id, r.given, k)])) })) } }),
    onSuccess: async (_, go) => { await fresh(); setTyped({}); if (go) nav(`/payroll/month?month=${m.month}`); else setSaid('Saved.') },
  })
  const up = UploadButton({ url: `${base}/upload`, onDone: (r) => { setTyped({}); setSaid(`${r.employees} employees read from the sheet and saved.`); fresh() } })
  const [y, mm] = m.month.split('-').map(Number)
  const before = mm === 1 ? `${y - 1}-12` : `${y}-${String(mm - 1).padStart(2, '0')}`
  const copy = useMutation({
    mutationFn: () => api<PayMonth>(`/api/payroll/clients/${cid}/months/${before}`),
    onSuccess: (old) => {
      const was = Object.fromEntries(old.rows.map((r) => [r.employee_id, r.given]))
      const next = { ...typed }
      let count = 0
      for (const r of m.rows) { const g = was[r.employee_id]; if (g?.loan || g?.tds) { next[r.employee_id] = { ...next[r.employee_id], loan: g.loan ?? 0, tds: g.tds ?? 0 }; count++ } }
      setTyped(next); setSaid(count ? `Loan recovery and TDS of ${monthName(before)} copied for ${count} ${count === 1 ? 'employee' : 'employees'}. Check them, then save.` : `${monthName(before)} has no loan recovery or TDS.`)
    },
  })
  return (
    <>
      <Head title="Attendance and other payments" about={`${client?.name}. Fill only what is different this month. Everyone else gets full pay.`}>
        <MonthPick />
        {!locked && m.rows.length > 0 && <><Button variant="outline" onClick={() => download(`${base}/template.xlsx`, `Attendance ${m.month}.xlsx`)}><Download className="h-4 w-4" /> Excel sheet</Button>{up.button}</>}
      </Head>
      {m.status === 'approved' && <p className="rounded-md border border-border bg-muted/50 px-3 py-2 text-sm">{monthName(m.month)} is approved and locked. <Link to="/payroll/files" className="text-primary hover:underline">Open its files and entries</Link></p>}
      <Said text={said} /><Refused e={up.error ?? save.error ?? copy.error} />
      {!m.rows.length ? <Empty title={`No employee in ${monthName(m.month)}`}><Link to="/payroll/employees" className="text-primary hover:underline">Add employees</Link></Empty> : (
        <>
          <Card className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className={TH}><th>Employee</th><th>Works in</th><th className="text-right">Days in this month</th>{kept && <th className="text-right">Loss of pay, from Leave</th>}{COLS.map(([k, l]) => <th key={k} className="w-28 text-right">{kept && k === 'off' ? 'Other unpaid days' : l}</th>)}</tr></thead>
              <tbody className="divide-y divide-border">
                {m.rows.map((r) => (
                  <tr key={r.employee_id} className="[&>td]:px-3 [&>td]:py-1.5">
                    <td><span className="font-medium">{r.person.name}</span><span className="ml-2 text-xs text-muted-foreground">{r.person.code}</span></td><td>{r.state}</td><td className="text-right tabular-nums">{r.on_rolls}</td>
                    {kept && <td className="whitespace-nowrap text-right tabular-nums">{r.leave?.lop ?? 0}{!!r.leave?.waived && <span className="ml-1.5 text-xs text-muted-foreground">{r.leave.waived} waived</span>}</td>}
                    {COLS.map(([k, l]) => (
                      <td key={k}><Input type="number" min={0} step={k === 'off' ? 0.5 : 'any'} max={k === 'off' ? r.on_rolls : undefined} aria-label={`${l} of ${r.person.name}`} disabled={locked} className="h-8 text-right tabular-nums" placeholder="0" value={of(r.employee_id, r.given, k) || ''}
                        onChange={(e) => { setSaid(''); setTyped({ ...typed, [r.employee_id]: { ...typed[r.employee_id], [k]: Number(e.target.value) } }) }} /></td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          {!locked && (
            <div className="flex flex-wrap items-center gap-2">
              {m.month > FIRST && <Button variant="ghost" disabled={copy.isPending} onClick={() => copy.mutate()}><Copy className="h-4 w-4" /> Copy loan and TDS from {monthName(before)}</Button>}
              <span className="ml-auto text-sm text-muted-foreground">{m.rows.length} employees. {dirty ? 'Not saved yet.' : m.status === 'open' ? 'Nothing entered yet.' : 'Saved.'}</span>
              <Button variant="outline" disabled={!dirty || save.isPending} onClick={() => save.mutate(false)}>Save</Button>
              <Button disabled={save.isPending} onClick={() => save.mutate(true)}>Calculate salary</Button>
            </div>
          )}
          <p className="text-xs text-muted-foreground">{kept && <>Loss of pay comes from <Link to="/payroll/leave" className="text-primary hover:underline">Leave</Link>. Other unpaid days are for absence without any leave entry. </>}TDS on salary is typed here for now. The app does not work it out yet.</p>
        </>
      )}
    </>
  )
}
