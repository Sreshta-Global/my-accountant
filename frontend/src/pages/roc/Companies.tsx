import { useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { idLabel, type RocCompanies } from '@/lib/roc'
import { Empty, Head, Refused } from '../payroll/shared'
import { Table, useSave } from './shared'

const SHORT = { private_company: 'Private', opc: 'OPC', llp: 'LLP' }

export function RocCompaniesPage() {
  const { setClientOrg } = useAuth()
  const nav = useNavigate()
  const get = useSave()
  const [start, setStart] = useState(0)
  const { data, error } = useQuery<RocCompanies>({ queryKey: ['roc-companies'], queryFn: () => api('/api/roc/companies') })
  const open = (id: number, tab = '') => { setClientOrg(id); nav(`/roc/record${tab}`) }
  const rows = data?.companies ?? []
  const many = (t: keyof typeof SHORT) => rows.filter((r) => r.type === t).length
  const tiles: [string, number, string][] = [
    ['Companies and LLPs', rows.length, `${many('private_company')} private, ${many('opc')} OPC, ${many('llp')} LLP`], ['Overdue', rows.reduce((a, r) => a + r.overdue, 0), 'The last date is over'],
    ['Due in 30 days', rows.reduce((a, r) => a + r.soon, 0), 'Forms, entries and certificates'], ['Record not complete', rows.filter((r) => r.missing).length, 'Something is missing for a register'],
  ]
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="All companies" about="Every company, OPC and LLP with its ROC work, and what is due next.">{!!rows.length && <Button variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: '/api/roc/companies.xlsx', name: 'ROC due dates.xlsx' })}><Download className="h-4 w-4" /> Excel</Button>}</Head>
      <Refused e={(error ?? get.error) as Error | null} />
      {!!rows.length && (
        <>
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>
          <Table heads={['Company', 'Type', 'Company record', 'Due next', 'By', '']} empty="" rows={rows.map((r) => [
            <><button type="button" className="cursor-pointer text-left font-medium hover:underline" onClick={() => open(r.id)}>{r.name}</button><span className="block text-xs text-muted-foreground">{r.id_no ? `${idLabel(r.type)} ${r.id_no}` : `${idLabel(r.type)} not typed`}</span></>,
            `${SHORT[r.type]}${r.type === 'private_company' && r.small ? ', small' : ''}`,
            <span className="flex flex-wrap gap-1"><Badge tone={r.missing ? 'medium' : 'high'} className="whitespace-nowrap">{r.missing ? `${r.missing} to complete` : 'Complete'}</Badge>{r.drafts > 0 && <Badge tone="info" className="whitespace-nowrap">{r.drafts} to confirm</Badge>}</span>,
            r.next ? <>{r.next.form}<span className="block text-xs text-muted-foreground">{r.next.what}</span></> : 'Nothing',
            r.next ? <span className="whitespace-nowrap">{dmy(r.next.by)}{r.next.state === 'overdue' ? <span className="block"><Badge tone="low">Overdue</Badge></span> : !r.next.usual && <span className="block text-xs text-muted-foreground">Later last date</span>}</span> : '',
            <div className="text-right"><Button size="sm" variant="outline" onClick={() => open(r.id, r.next ? '?tab=due' : '')}>Open</Button></div>,
          ])} />
          <p className="text-xs text-muted-foreground">Dates come from Forms and rules, where each has the rule or circular behind it.</p>
        </>
      )}
      {data && !rows.length && <Empty title="No company record yet">{data.not_started.length ? 'Choose a company below to start its record.' : 'Add the company as a client first, under Clients.'}</Empty>}
      {!!data?.not_started.length && (
        <Card><CardContent className="flex flex-wrap items-center gap-2 p-4 text-sm"><span>Start the record of:</span>
          <Select className="w-80" aria-label="Company to start" value={start} onChange={(e) => setStart(Number(e.target.value))}><option value={0}>Choose the company</option>{data.not_started.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
          <Button disabled={!start} onClick={() => open(start)}>Start</Button></CardContent></Card>
      )}
    </div>
  )
}
