import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge, type Tone } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { usePayMonth, type Company } from '@/lib/payroll'
import { Empty, Head, MonthPick, Refused, TH } from './shared'

type Now = { group: 0 | 1 | 2 | 3; tone: Tone; now: string; left: string; to: string; go: string }
function stand(c: Company): Now {
  if (c.status === 'approved') return c.left.length ? { group: 2, tone: 'high', now: 'Approved', left: `Not done yet: ${c.left.join('; ')}`, to: '/payroll/files', go: 'Open files' } : { group: 3, tone: 'high', now: 'Finished', left: 'Everything is marked as done', to: '/payroll/files', go: 'Open' }
  if (c.stops) return { group: 1, tone: 'low', now: 'Must fix', left: `${c.stops} ${c.stops === 1 ? 'point' : 'points'} to put right`, to: '/payroll/month', go: 'See what' }
  if (c.status === 'open') return { group: 0, tone: 'neutral', now: 'Attendance awaited', left: 'Nothing entered for this month yet', to: '/payroll/attendance', go: 'Add attendance' }
  return { group: 1, tone: 'medium', now: 'To approve', left: c.checks ? `${c.checks} ${c.checks === 1 ? 'point' : 'points'} to check` : 'Ready', to: '/payroll/month', go: 'Check and approve' }
}

export function PayCompaniesPage() {
  const [month] = usePayMonth()
  const { setClientOrg } = useAuth()
  const nav = useNavigate()
  const [start, setStart] = useState(0)
  const { data, error } = useQuery<{ companies: Company[]; not_started: { id: number; name: string }[] }>({ queryKey: ['pay-companies', month], queryFn: () => api(`/api/payroll/companies?month=${month}`) })
  const open = (id: number, to: string) => { setClientOrg(id); nav(`${to}?month=${month}`) }
  const rows = data?.companies.map((c) => ({ c, s: stand(c) })) ?? []
  const count = (g: number) => rows.filter((r) => r.s.group === g).length
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="All companies" about="Where the salary of each client stands."><MonthPick /></Head>
      <Refused e={error} />
      {!!rows.length && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            {['Attendance awaited', 'To check and approve', 'Payments and uploads left', 'Finished'].map((l, g) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{count(g)}</p></CardContent></Card>)}
          </div>
          <Card className="relative overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className={TH}><th>Company</th><th className="text-right">Employees</th><th>States</th><th>Now</th><th>What is left</th><th><span className="sr-only">Open</span></th></tr></thead>
              <tbody className="divide-y divide-border">
                {rows.map(({ c, s }) => (
                  <tr key={c.id} className="hover:bg-muted/40 [&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
                    <td><button type="button" className="cursor-pointer text-left font-medium hover:underline" onClick={() => open(c.id, '/payroll/employees')}>{c.name}</button></td>
                    <td className="text-right tabular-nums">{c.employees}</td><td>{c.states.join(', ')}</td>
                    <td><Badge tone={s.tone} className="whitespace-nowrap">{s.now}</Badge></td><td>{s.left}</td>
                    <td className="text-right"><Button size="sm" variant="outline" className="whitespace-nowrap" onClick={() => open(c.id, s.to)}>{s.go}</Button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
        </>
      )}
      {data && !rows.length && <Empty title="No payroll yet">{data.not_started.length ? 'Choose a company below and add its employees.' : 'You have the Payroll permission of no company. A firm admin gives it under Admin.'}</Empty>}
      {!!data?.not_started.length && (
        <Card><CardContent className="flex flex-wrap items-center gap-2 p-4 text-sm">
          <span>Start payroll for another client:</span>
          <Select className="w-72" aria-label="Client to start payroll for" value={start} onChange={(e) => setStart(Number(e.target.value))}><option value={0}>Choose the client</option>{data.not_started.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
          <Button disabled={!start} onClick={() => open(start, '/payroll/employees')}>Add employees</Button>
        </CardContent></Card>
      )}
    </div>
  )
}
