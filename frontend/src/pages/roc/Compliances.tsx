import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { today } from '@/lib/roc'
import type { Compliances, YearRow } from '@/lib/rocYear'
import { Empty, Head, Refused } from '../payroll/shared'
import { Field, Remove, Table, Tabs, YEAR_GONE } from './shared'
import { Leaves } from './Leaves'
import { Calls } from './Calls'
import { Placements } from './Placements'
import { Seats } from './Seats'
import { Transfers, type Work } from './Transfers'

const PARTS = [['compliance', 'Compliance'], ['registrations', 'Registrations']] as const
const WORK: [Work, string][] = [['year', 'Annual filing'], ['transfer', 'Share transfer'], ['appoint', 'Appointment of directors'], ['leave', 'Retirement of directors'], ['place', 'Private placement'], ['call', 'Forfeiture of shares']]
const REGISTRATIONS = [['Company incorporation', 'A new private limited company, OPC or LLP, from the name to the certificate.'], ['Strike off', 'Closing a company and taking its name off the register.']]
const TYPES = [['private_company', 'Private limited'], ['llp', 'LLP'], ['opc', 'OPC']] as const

const Form = ({ f }: { f?: YearRow['forms'][number] }) => !f ? null : f.state === 'done' ? <><Badge tone="high">Filed</Badge>{f.srn && <span className="block text-xs text-muted-foreground">SRN {f.srn}</span>}</> : <span className="whitespace-nowrap">{dmy(f.by)}<span className="block text-xs">{f.state === 'overdue' ? <Badge tone="low">Overdue</Badge> : <span className="text-muted-foreground">To file</span>}</span></span>
const Met = ({ m, last }: { m?: YearRow['agm']; last?: string }) => m?.held ? <Badge tone="high" className="whitespace-nowrap">{dmy(m.on)}</Badge> : m ? <><Badge tone="medium" className="whitespace-nowrap">{m.on > today() ? `On ${dmy(m.on)}` : 'To record'}</Badge></> : last && last < today() ? <Badge tone="low" className="whitespace-nowrap">Late since {dmy(last)}</Badge> : <Badge>To hold</Badge>

export function RocCompliancesPage() {
  const { setClientOrg } = useAuth()
  const nav = useNavigate()
  const [q, setQ] = useSearchParams()
  const [fy, setFy] = useState('')
  const part = q.get('tab') === 'registrations' ? 'registrations' : 'compliance'
  const tab = TYPES.find(([k]) => k === q.get('type'))?.[0] ?? 'private_company'
  const work: Work = tab !== 'private_company' ? 'year' : WORK.find(([k]) => k === q.get('work'))?.[0] ?? 'year'
  const { data: d, error } = useQuery<Compliances>({ queryKey: ['roc-compliances', fy], queryFn: () => api(`/api/roc/compliances${fy ? `?fy=${fy}` : ''}`), placeholderData: (x) => x })
  const rows = d?.companies.filter((r) => r.type === tab) ?? []
  const open = (id: number) => { setClientOrg(id); nav(`/roc/compliances/year?fy=${d!.fy}`) }
  const left = rows.filter((r) => r.forms.some((f) => f.state !== 'done'))
  const tiles: [string, number, string][] = [['Private companies', rows.length, `${rows.filter((r) => r.small).length} small`], ['AGM to hold or record', rows.filter((r) => !r.agm?.held).length, `For FY ${d?.fy ?? ''}`], ['To file', left.length, 'AOC-4, MGT-7 or 7A'], ['Filed', rows.length - left.length, 'Both forms']]
  const forms = rows[0]?.forms.map((f) => (f.form.startsWith('MGT') ? 'MGT-7 or 7A' : f.form)) ?? []
  const waiting = d?.not_started.filter((r) => r.type === tab).length ?? 0
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Compliances" about={part === 'compliance' ? 'Choose the kind of company, then the compliance.' : 'Starting a company, and closing one.'} />
      <Tabs label="Compliances" tabs={PARTS} at={part} go={(t) => setQ(t === 'compliance' ? {} : { tab: t }, { replace: true })} />
      {part === 'registrations' ? <div className="grid gap-3 sm:grid-cols-2">{REGISTRATIONS.map(([l, t]) => <Card key={l}><CardContent className="space-y-1.5 p-4"><div className="flex items-center justify-between gap-2"><h2 className="font-semibold">{l}</h2><Badge>Not built yet</Badge></div><p className="text-sm text-muted-foreground">{t}</p></CardContent></Card>)}</div> : <>
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Kind of company"><Select value={tab} onChange={(e) => setQ({ type: e.target.value }, { replace: true })}>{TYPES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Compliance"><Select value={work} onChange={(e) => setQ(e.target.value === 'year' ? { type: tab } : { type: tab, work: e.target.value }, { replace: true })}>{WORK.filter(([k]) => k === 'year' || tab === 'private_company').map(([k, l]) => <option key={k} value={k}>{l}</option>)}{tab === 'private_company' && <option disabled>Rights issue (not built yet)</option>}</Select></Field>
        {d && work === 'year' && <Field label="Financial year"><Select value={d.fy} onChange={(e) => setFy(e.target.value)}>{d.years.map((y) => <option key={y} value={y}>FY {y}</option>)}</Select></Field>}
      </div>
      {work === 'transfer' ? <Transfers /> : work === 'appoint' ? <Seats /> : work === 'leave' ? <Leaves /> : work === 'place' ? <Placements /> : work === 'call' ? <Calls /> : <>
      <Refused e={error as Error | null} />
      {d && !rows.length && <Empty title="Nothing here yet">{tab === 'private_company' ? <>Start the record of the company first, under <Link className="text-primary hover:underline" to="/roc/companies">All companies</Link>.</> : 'There is no company record of this type.'}</Empty>}
      {!!rows.length && tab === 'private_company' && <>
        <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>
        <Table heads={['Company', 'Accounts', 'Questions', 'Board meeting', 'AGM', ...forms, '']} empty="" rows={rows.map((r) => [
          <><button type="button" className="cursor-pointer text-left font-medium hover:underline" onClick={() => open(r.id)}>{r.name}</button><span className="block text-xs text-muted-foreground">{r.small ? 'Small company' : 'Not a small company'}</span></>,
          <Badge tone={r.accounts ? 'high' : 'neutral'} className="whitespace-nowrap">{r.accounts ? 'Brought in' : 'Not yet'}</Badge>, <Badge tone={!r.left ? 'high' : r.started ? 'medium' : 'neutral'} className="whitespace-nowrap">{r.left ? `${r.left} left` : 'Answered'}</Badge>,
          <Met m={r.board} />, <Met m={r.agm} last={r.agm_last} />, ...r.forms.map((f) => <Form f={f} />), <div className="flex items-center justify-end gap-1"><Button size="sm" variant="outline" onClick={() => open(r.id)}>Open</Button>{r.delete && (r.delete.any || r.delete.done) && <Remove small of={r.delete} what={`the annual filing of FY ${d!.fy}`} url={`/api/roc/clients/${r.id}/years/${d!.fy}`} info={YEAR_GONE} />}</div>,
        ])} />
      </>}
      {!!rows.length && tab !== 'private_company' && <><Table heads={[tab === 'llp' ? 'LLP' : 'Company', ...rows[0].forms.map((f) => f.form)]} empty="" rows={rows.map((r) => [<span className="font-medium">{r.name}</span>, ...r.forms.map((f) => <Form f={f} />)])} /><p className="text-xs text-muted-foreground">Only the last dates for now. The papers of {tab === 'llp' ? 'an LLP' : 'an OPC'} are not made here yet.</p></>}
      {waiting > 0 && <p className="text-xs text-muted-foreground">{waiting} more {waiting === 1 ? 'client has' : 'clients have'} no company record yet. <Link className="text-primary hover:underline" to="/roc/companies">Start it under All companies</Link>.</p>}
      </>}
      </>}
    </div>
  )
}
