import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronRight, CircleX, Lock, TriangleAlert } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { api } from '@/lib/api'
import { monthName, usePayMonth, usePayroll, type PayMonth, type PayRow } from '@/lib/payroll'
import { fmtDateTime, money } from '@/lib/utils'
import { Dialog, Problem } from '../Registrations'
import { Empty, Head, MonthPick, PayrollOf, Refused, TH, n } from './shared'

export const PayMonthPage = () => <PayrollOf><Monthly /></PayrollOf>

function Monthly() {
  const { cid, client, approve, admin } = usePayroll()
  const [month] = usePayMonth()
  const [open, setOpen] = useState<number | null>(null)
  const [ask, setAsk] = useState<'approve' | 'reopen' | null>(null)
  const { data: m, error } = useQuery<PayMonth>({ queryKey: ['pay-month', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/months/${month}`) })
  const t = m?.totals
  const stops = m?.points.filter((p) => p.stop) ?? [], checks = m?.points.filter((p) => !p.stop) ?? []
  const done = m?.status === 'approved'
  return (
    <div className="mx-auto max-w-7xl space-y-5">
      <Head title={`Monthly pay, ${monthName(month)}`} about={done ? `${m.company}. Approved${m.approved_by ? ` by ${m.approved_by}` : ''}${m.approved_at ? ` on ${fmtDateTime(m.approved_at)}` : ''}.` : `${client?.name}. Check, then approve. After approval the month is locked.`}>
        <MonthPick />
        {done && <><Badge tone="high"><Lock className="mr-1 h-3 w-3" /> Approved and locked</Badge>{admin && !m.entry_posted && <Button variant="outline" onClick={() => setAsk('reopen')}>Open again</Button>}<Link to={`/payroll/files?month=${month}`}><Button tabIndex={-1}>Files and entries</Button></Link></>}
        {m && !done && approve && m.rows.length > 0 && <Button disabled={stops.length > 0} onClick={() => setAsk('approve')}><Lock className="h-4 w-4" /> Approve and lock</Button>}
      </Head>
      <Refused e={error} />
      {m && !m.rows.length && <Empty title={`No employee in ${monthName(month)}`}><Link to="/payroll/employees" className="text-primary hover:underline">Add employees</Link></Empty>}
      {m && t && m.rows.length > 0 && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {([['Total pay', t.gross, ''], ['Deductions', t.deductions, ''], ['To pay employees', t.net, ''], ['Company also pays', t.company, 'PF, ESI and welfare fund']] as const).map(([l, v, s]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold tabular-nums">{money(v)}</p>{s && <p className="text-xs text-muted-foreground">{s}</p>}</CardContent></Card>)}
          </div>
          {([[stops, 'Must fix before approving', 'border-danger/30 bg-danger/5', CircleX, 'text-danger'], [checks, `${checks.length} ${checks.length === 1 ? 'point' : 'points'} to check`, 'border-warning/40 bg-warning/10', TriangleAlert, 'text-warning']] as const).map(([list, title, box, Icon, tone]) => list.length > 0 && (
            <div key={title} className={`flex gap-3 rounded-lg border px-4 py-3 text-sm ${box}`}><Icon className={`mt-0.5 h-4 w-4 shrink-0 ${tone}`} /><div className="space-y-1"><p className="font-medium">{title}</p>
              {list.map((p) => <p key={p.text}><span className="font-medium">{p.who.slice(0, 5).join(', ')}{p.who.length > 5 ? ` and ${p.who.length - 5} more` : ''}:</span> {p.text}.</p>)}</div></div>
          ))}
          <Card className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className={TH}><th>Employee</th><th className="text-right">Days paid</th><th className="text-right">Total pay</th><th className="text-right">Wages by law</th><th className="text-right">PF</th><th className="text-right">ESI</th><th className="text-right">Professional tax</th><th className="text-right">Welfare fund</th><th className="text-right">TDS</th><th className="text-right">Loan</th><th className="text-right">Net pay</th></tr></thead>
              <tbody className="divide-y divide-border">
                {m.rows.map((r) => (
                  <Fragment key={r.employee_id}>
                    <tr className="hover:bg-muted/40 [&>td]:px-3 [&>td]:py-2 [&>td]:align-top">
                      <td><button type="button" aria-expanded={open === r.employee_id} className="flex cursor-pointer items-center gap-1 text-left font-medium" onClick={() => setOpen(open === r.employee_id ? null : r.employee_id)}>{open === r.employee_id ? <ChevronDown className="h-3.5 w-3.5" /> : <ChevronRight className="h-3.5 w-3.5" />}{r.person.name}</button></td>
                      {[r.paid_days, r.gross, r.wages, r.pf, r.esi, r.pt, r.lwf, r.tds, r.loan].map((v, i) => <td key={i} className={`text-right tabular-nums ${v ? '' : 'text-muted-foreground'}`}>{n(v)}</td>)}
                      <td className="text-right font-semibold tabular-nums">{n(r.net)}</td>
                    </tr>
                    {open === r.employee_id && <tr className="bg-muted/30"><td colSpan={11} className="px-8 py-3"><Working r={r} /></td></tr>}
                  </Fragment>
                ))}
              </tbody>
              <tfoot><tr className="border-t border-border bg-muted/50 font-semibold [&>td]:px-3 [&>td]:py-2.5"><td>Total</td><td />{[t.gross, t.wages, t.pf, t.esi, t.pt, t.lwf, t.tds, t.loan, t.net].map((v, i) => <td key={i} className="text-right tabular-nums">{n(v)}</td>)}</tr></tfoot>
            </table>
          </Card>
        </>
      )}
      {ask && m && <Ask kind={ask} m={m} cid={cid} close={() => setAsk(null)} />}
    </div>
  )
}

/** How one employee's figures came. */
function Working({ r }: { r: PayRow }) {
  const list = (title: string, rows: [string, number | string][]) => <div className="min-w-52 flex-1"><p className="mb-1 text-xs font-medium text-muted-foreground">{title}</p>{rows.map(([l, v]) => <div key={l} className="flex justify-between gap-4 py-0.5"><span>{l}</span><span className="tabular-nums">{typeof v === 'number' ? n(v) : v}</span></div>)}</div>
  return (
    <div className="flex flex-wrap gap-x-10 gap-y-4">
      {list('Pay', r.earnings.map((x) => [x.name, x.amount]))}
      {list('Wages by law', [['Total pay', r.gross], ['Allowances left out', -r.left_out], ['Added back, over half', r.added_back], ['Wages by law', r.wages], ['PF is worked out on', r.pf_wages]])}
      {list('Company pays', [['Pension', r.pension], ['PF', r.pf_co], ['ESI', r.esi_co], ['Welfare fund', r.lwf_co]])}
      {list('Days', [['On the rolls', String(r.on_rolls)], ['Unpaid', String(r.off)], ...(r.leave?.waived ? [['Loss of pay waived', String(r.leave.waived)] as [string, string]] : []), ['Works in', r.state]])}
    </div>
  )
}

function Ask({ kind, m, cid, close }: { kind: 'approve' | 'reopen'; m: PayMonth; cid: number; close: () => void }) {
  const nav = useNavigate()
  const qc = useQueryClient()
  const up = kind === 'approve'
  const go = useMutation({
    mutationFn: () => (up ? api(`/api/payroll/clients/${cid}/months/${m.month}/approve`, { body: { net: m.totals.net } }) : api(`/api/payroll/months/${m.id}/reopen`, { method: 'POST' })),
    onSuccess: async () => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); close(); if (up) nav(`/payroll/files?month=${m.month}`) },
    onError: () => { qc.invalidateQueries({ queryKey: ['pay-month', cid, m.month] }) },
  })
  return (
    <Dialog title={up ? `Approve ${monthName(m.month)}?` : `Open ${monthName(m.month)} again?`} close={close}>
      <div className="space-y-4 text-sm">
        {up ? <p>{m.totals.employees} employees, {money(m.totals.net)} to pay. The month is locked, and its payslips and files are made from these figures.</p> : <p>The payslips and files made so far should not be used any more. What was marked as done is cleared, and the month has to be approved again.</p>}
        <Problem e={go.error} />
        <div className="flex gap-2"><Button disabled={go.isPending || go.isError} onClick={() => go.mutate()}>{up ? 'Approve and lock' : 'Open again'}</Button><Button variant="ghost" onClick={close}>Cancel</Button></div>
      </div>
    </Dialog>
  )
}
