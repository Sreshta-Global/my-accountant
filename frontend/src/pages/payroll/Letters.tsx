import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { PenLine, Plus, Receipt, TriangleAlert } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { PageTabs } from '@/components/PageTabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { LETTER, usePayroll, type LetterKind, type LetterList, type LetterRow } from '@/lib/payroll'
import { cn } from '@/lib/utils'
import { Dialog, Problem } from '../Registrations'
import { Empty, Head, PayrollOf, Refused, TH } from './shared'

export const PayLettersPage = () => <PayrollOf><Letters /></PayrollOf>
const TABS = [['all', 'All'], ['offer', 'Offer'], ['appointment', 'Appointment'], ['promotion', 'Promotion']] as const

export function State({ x }: { x: Pick<LetterRow, 'status' | 'signed' | 'employee_id' | 'kind'> & { missing?: number } }) {
  const [tone, say] = x.status === 'draft' ? ['medium', x.missing ? `Draft, ${x.missing} ${x.missing === 1 ? 'detail' : 'details'} missing` : 'Draft, ready'] as const
    : x.status === 'declined' ? ['neutral', 'Not accepted'] as const
      : x.kind === 'offer' && x.employee_id ? ['high', 'Now an employee'] as const
        : x.status === 'accepted' ? ['high', 'Accepted'] as const
          : x.signed ? ['high', 'Signed copy kept'] as const
            : x.status === 'paper' ? ['neutral', 'Given on paper'] as const
              : ['info', x.kind === 'offer' ? 'Given, answer awaited' : 'Given, signed copy awaited'] as const
  return <Badge tone={tone} className="whitespace-nowrap">{say}</Badge>
}

function Letters() {
  const { cid, client, prepare } = usePayroll()
  const [tab, setTab] = useState<(typeof TABS)[number][0]>('all')
  const [making, setMaking] = useState<LetterKind | null>(null)
  const [who, setWho] = useState(false)
  const { data, error } = useQuery<LetterList>({ queryKey: ['pay-letters', cid], queryFn: () => api(`/api/payroll/clients/${cid}/letters`) })
  const rows = data?.letters.filter((x) => tab === 'all' || x.kind === tab) ?? []
  const lack = data?.lacking ?? []
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <PageTabs />
      <Head title="Letters" about={`Offer, appointment and promotion letters of ${client?.name}.`}>
        <Link to="/payroll/letters/wording?tab=payslip"><Button variant="outline" tabIndex={-1}><Receipt className="h-4 w-4" /> Payslip format</Button></Link>
        <Link to="/payroll/letters/wording"><Button variant="outline" tabIndex={-1}><PenLine className="h-4 w-4" /> Wording of the letters</Button></Link>
        {prepare && <Button onClick={() => setMaking('offer')}><Plus className="h-4 w-4" /> New letter</Button>}
      </Head>
      <Refused e={error} />
      {lack.length > 0 && (
        <div className="flex flex-wrap items-start gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm">
          <TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          <div className="min-w-0 flex-1"><p className="font-medium">{lack.length === 1 ? '1 employee has' : `${lack.length} employees have`} no letter of appointment here</p>
            <p className="text-xs">{lack.slice(0, 5).map((x) => x.name).join(', ')}{lack.length > 5 && ` and ${lack.length - 5} more`}. The law asks for one for every employee.</p></div>
          {prepare && <Button size="sm" variant="outline" onClick={() => setWho(true)}>See them</Button>}
        </div>
      )}
      <nav aria-label="Kinds of letters" className="flex gap-1 overflow-x-auto">{TABS.map(([k, l]) => <button key={k} type="button" aria-current={tab === k ? 'page' : undefined} onClick={() => setTab(k)} className={cn('cursor-pointer whitespace-nowrap rounded-full px-3 py-1.5 text-sm font-medium', tab === k ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground')}>{l}</button>)}</nav>
      {data && !rows.length && <Empty title="No letter yet">Press New letter. The post, joining date and pay of an employee are filled in from Payroll.</Empty>}
      {rows.length > 0 && (
        <Card className="relative overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className={TH}><th>Number</th><th>Letter</th><th>Person</th><th>Date</th><th>Now</th><th><span className="sr-only">Open</span></th></tr></thead>
            <tbody className="divide-y divide-border">
              {rows.map((x) => (
                <tr key={x.id} className="hover:bg-muted/40 [&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
                  <td className="whitespace-nowrap">{x.ref}</td><td>{LETTER[x.kind]}</td>
                  <td><Link to={`/payroll/letters/${x.id}`} className="font-medium hover:underline">{x.name || 'Name not typed yet'}</Link>{x.post && <span className="block text-xs text-muted-foreground">{x.post}</span>}</td>
                  <td className="whitespace-nowrap">{x.date && dmy(x.date)}</td><td><State x={x} /></td>
                  <td className="text-right"><Link to={`/payroll/letters/${x.id}`}><Button size="sm" variant="outline" tabIndex={-1} className="whitespace-nowrap">{!prepare || x.signed || x.status === 'declined' || (x.kind === 'offer' && x.employee_id) ? 'Open' : x.status === 'draft' ? 'Finish' : x.status === 'accepted' ? 'Add as employee' : x.kind === 'offer' ? 'Add the answer' : 'Add signed copy'}</Button></Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      <p className="text-xs text-muted-foreground">A person with an offer letter is not in Payroll until you press Add as employee. Their name, post, joining date and pay then go across.</p>
      {making && data && <NewLetter start={making} people={data.people} close={() => setMaking(null)} />}
      {who && data && <Lacking people={lack} close={() => setWho(false)} />}
    </div>
  )
}

function useMake() {
  const { cid } = usePayroll()
  const nav = useNavigate()
  const qc = useQueryClient()
  return useMutation({ mutationFn: (b: { kind: LetterKind; employee_id?: number }) => api<{ id: number }>(`/api/payroll/clients/${cid}/letters`, { body: b }), onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['pay-letters'] }); nav(`/payroll/letters/${r.id}`) } })
}

function NewLetter({ start, people, close }: { start: LetterKind; people: LetterList['people']; close: () => void }) {
  const [kind, setKind] = useState(start)
  const [who, setWho] = useState('')
  const make = useMake()
  return (
    <Dialog title="New letter" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); make.mutate({ kind, ...(kind === 'offer' ? {} : { employee_id: Number(who) }) }) }}>
        <div><Label>Which letter</Label><Select aria-label="Which letter" value={kind} onChange={(e) => setKind(e.target.value as LetterKind)}><option value="offer">Offer letter, for a new person</option><option value="appointment">Letter of appointment</option><option value="promotion">Letter of promotion</option></Select></div>
        {kind !== 'offer' && <div><Label>Employee</Label><Select aria-label="Employee" value={who} onChange={(e) => setWho(e.target.value)}><option value="">Choose</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.code})</option>)}</Select></div>}
        {kind !== 'offer' && !people.length && <p className="text-sm text-muted-foreground">There is no employee yet. Add the person under Employees first.</p>}
        <Problem e={make.error} />
        <Button type="submit" disabled={make.isPending || (kind !== 'offer' && !who)}>Make the letter</Button>
      </form>
    </Dialog>
  )
}

function Lacking({ people, close }: { people: LetterList['people']; close: () => void }) {
  const { cid } = usePayroll()
  const qc = useQueryClient()
  const [on, setOn] = useState<number[]>([])
  const make = useMake()
  const paper = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/letters/on-paper`, { body: { employee_ids: on } }), onSuccess: async () => { await qc.invalidateQueries({ queryKey: ['pay-letters'] }); close() } })
  return (
    <Dialog title="No letter of appointment here" close={close}>
      <div className="space-y-4 text-sm">
        <p>Make the letter, or tick those who already have one on paper. Their signed copy can be added later.</p>
        <label className="flex cursor-pointer items-center gap-2.5 text-xs text-muted-foreground"><input type="checkbox" className="h-4 w-4" checked={on.length === people.length && on.length > 0} onChange={(e) => setOn(e.target.checked ? people.map((p) => p.id) : [])} />Tick all</label>
        <ul className="max-h-80 divide-y divide-border overflow-y-auto rounded-md border border-border">
          {people.map((p) => <li key={p.id} className="flex items-center gap-3 px-3 py-2">
            <label className="flex min-w-0 flex-1 cursor-pointer items-center gap-2.5"><input type="checkbox" className="h-4 w-4" checked={on.includes(p.id)} onChange={(e) => setOn(e.target.checked ? [...on, p.id] : on.filter((x) => x !== p.id))} /><span className="truncate">{p.name} <span className="text-muted-foreground">({p.code})</span></span></label>
            <Button size="sm" variant="outline" disabled={make.isPending} aria-label={`Make the letter of ${p.name}`} onClick={() => make.mutate({ kind: 'appointment', employee_id: p.id })}>Make the letter</Button></li>)}
        </ul>
        <Problem e={paper.error ?? make.error} />
        <Button disabled={!on.length || paper.isPending} onClick={() => paper.mutate()}>{on.length ? `${on.length} already ${on.length === 1 ? 'has' : 'have'} it on paper` : 'Already have it on paper'}</Button>
      </div>
    </Dialog>
  )
}
