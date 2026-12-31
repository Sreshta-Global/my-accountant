import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, UserPlus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Field } from '@/components/proposals/bits'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { STATUS, type Row, type Status } from '@/lib/proposals'
import { cn, fmtDateTime } from '@/lib/utils'
import { useSetup } from '@/pages/ProposalSetup'
import { Dialog, Problem } from '@/pages/Registrations'

const needsClient = (r: Row) => r.status === 'accepted' && r.work > 0 && !r.made && !r.adding && (r.new || !!r.problem)

function about(r: Row): string {
  switch (r.status) {
    case 'draft': return ''
    case 'sent': return 'Not opened yet'
    case 'opened': return `Opened ${fmtDateTime(r.opened_at!)}`
    case 'expired': return 'Send again with a new date'
    case 'accepted': return r.made ? `${r.done} of ${r.work} ${r.work === 1 ? 'task' : 'tasks'} completed` : needsClient(r) || !r.work ? '' : 'Tasks are being made'
    case 'declined': return r.answer?.reason ? `“${r.answer.reason}”` : ''
    default: return ''
  }
}

export function ProposalsPage() {
  const { data, error } = useQuery<Row[]>({ queryKey: ['proposals'], queryFn: () => api('/api/proposals'), refetchInterval: 30_000 })
  const [find, setFind] = useState('')
  const [firm, setFirm] = useState('')
  const [status, setStatus] = useState('')
  const [making, setMaking] = useState(false)
  const [adding, setAdding] = useState<Row | null>(null)
  const firms = [...new Map(data?.map((r) => [r.entity_id, r.entity])).entries()]
  const rows = data?.filter((r) => (!find || `${r.client} ${r.number}`.toLowerCase().includes(find.trim().toLowerCase())) && (!firm || r.entity_id === Number(firm)) && (!status || r.status === status)) ?? []
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h1 className="text-xl font-semibold">Proposals</h1><p className="text-sm text-muted-foreground">Send a proposal. When the client accepts, the tasks are made in Work Tracker.</p></div>
        <Button onClick={() => setMaking(true)}><Plus className="h-4 w-4" /> New proposal</Button>
      </div>
      <Problem e={error} />
      {data?.filter(needsClient).map((r) => (
        <div key={r.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-warning/50 bg-warning/10 px-4 py-3 text-sm">
          <UserPlus className="h-4 w-4 shrink-0" />
          <p className="min-w-56 flex-1"><strong>{r.client} accepted.</strong> {r.problem ?? `It is not in Work Tracker yet. Add the client, and ${r.work === 1 ? 'its task is' : `its ${r.work} tasks are`} made.`}</p>
          <Button size="sm" onClick={() => setAdding(r)}>Add client and create tasks</Button>
        </div>
      ))}
      {data && !data.length && <Card><CardContent className="space-y-1 p-8 text-center"><p className="font-medium">No proposal yet</p><p className="text-sm text-muted-foreground">Before the first one, fill the bank account and UPI ID in <Link to="/proposals/firms" className="text-primary underline">Firm details</Link>. Then press New proposal.</p></CardContent></Card>}
      {!!data?.length && (
        <>
          <div className="flex flex-wrap gap-3">
            <Input aria-label="Search client or number" placeholder="Search client or number" className="w-64" value={find} onChange={(e) => setFind(e.target.value)} />
            {firms.length > 1 && <Select aria-label="Firm" className="w-52" value={firm} onChange={(e) => setFirm(e.target.value)}><option value="">Both firms</option>{firms.map(([id, name]) => <option key={id} value={id}>{name}</option>)}</Select>}
            <Select aria-label="Status" className="w-44" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">Every status</option>{(Object.keys(STATUS) as Status[]).map((s) => <option key={s} value={s}>{STATUS[s][0]}</option>)}</Select>
          </div>
          <Card className="overflow-x-auto">
            <table className="w-full min-w-[52rem] text-sm">
              <thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2.5 [&>th]:font-medium"><th>Client</th><th>Issued by</th><th>For</th><th>Sent</th><th>Valid until</th><th>Status</th></tr></thead>
              <tbody className="divide-y divide-border">
                {rows.map((r) => (
                  <tr key={r.id} className="hover:bg-muted/40 [&>td]:px-4 [&>td]:py-3 [&>td]:align-top">
                    <td><Link to={`/proposals/list/${r.id}`} className="font-medium hover:underline">{r.client || 'No client yet'}</Link><span className="mt-0.5 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">{r.number}{r.new && r.client && <Badge>New enquiry</Badge>}</span></td>
                    <td>{r.entity}</td>
                    <td className="max-w-56">{r.for.length > 2 ? `${r.for[0]} and ${r.for.length - 1} more` : r.for.join(', ') || <span className="text-muted-foreground">Nothing chosen</span>}</td>
                    <td className="whitespace-nowrap">{r.sent_at ? dmy(r.sent_at) : <span className="text-muted-foreground">Not sent</span>}</td>
                    <td className="whitespace-nowrap">{r.valid_until && dmy(r.valid_until)}</td>
                    <td><Badge tone={STATUS[r.status][1]}>{STATUS[r.status][0]}</Badge>{needsClient(r) ? <button type="button" onClick={() => setAdding(r)} className="mt-1 block cursor-pointer text-left text-xs font-medium text-primary hover:underline">Add client and create tasks</button> : <span className="mt-1 block max-w-52 text-xs text-muted-foreground">{about(r)}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            {!rows.length && <p className="p-6 text-center text-sm text-muted-foreground">Nothing matches.</p>}
          </Card>
        </>
      )}
      {making && <NewProposal close={() => setMaking(false)} />}
      {adding && <AddClient id={adding.id} name={adding.client} close={() => setAdding(null)} />}
    </div>
  )
}

/** Which firm it is from. Everything else is filled on its page. */
export function NewProposal({ close, copy }: { close: () => void; copy?: { id: number; entity: number } }) {
  const { data, error } = useSetup()
  const nav = useNavigate()
  const qc = useQueryClient()
  const go = useMutation({ mutationFn: (entity_id: number) => api<{ id: number }>(copy ? `/api/proposals/${copy.id}/copy` : '/api/proposals', { body: { entity_id } }), onSuccess: (r) => { void qc.invalidateQueries({ queryKey: ['proposals'] }); close(); nav(`/proposals/list/${r.id}`) } })
  return (
    <Dialog title={copy ? 'Copy to a new proposal' : 'New proposal'} close={close}>
      <p className="mb-3 text-sm">Which firm is it from?</p>
      <div className="grid gap-3">{data?.entities.map((e) => <button key={e.id} type="button" disabled={go.isPending} onClick={() => go.mutate(e.id)} className={cn('cursor-pointer rounded-lg border border-border px-4 py-3.5 text-left text-sm font-medium hover:border-primary hover:bg-primary/5 focus-visible:outline-2 focus-visible:outline-primary')}>{e.name}<span className="block text-xs font-normal text-muted-foreground">Numbers start with {e.prefix}</span></button>)}</div>
      <Problem e={error ?? go.error} />
    </Dialog>
  )
}

/** A new enquirer becomes a client of Work Tracker with this one press, never by itself. */
export function AddClient({ id, name, close }: { id: number; name: string; close: () => void }) {
  const { data } = useSetup()
  const qc = useQueryClient()
  const [old, setOld] = useState(false)
  const [v, setV] = useState({ name, entity_type: '', partner: '', employee: '', client: '' })
  const put = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  const chosen = data?.clients.find((c) => c.name === v.client)
  const go = useMutation({
    mutationFn: () => api(`/api/proposals/${id}/client`, { body: old ? { client: chosen!.id } : { name: v.name, entity_type: v.entity_type, partner: Number(v.partner), employee: Number(v.employee) || null } }),
    onSuccess: () => { void qc.invalidateQueries({ queryKey: ['proposals'] }); void qc.invalidateQueries({ queryKey: ['proposal', id] }); close() },
  })
  return (
    <Dialog title="Add client and create tasks" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <div className="flex flex-wrap gap-5 text-sm">{([[false, 'Add as a new client'], [true, 'Already in Work Tracker']] as const).map(([k, l]) => <label key={l} className="flex cursor-pointer items-center gap-2"><input type="radio" name="which" checked={old === k} onChange={() => setOld(k)} className="h-4 w-4 accent-[var(--color-primary)]" />{l}</label>)}</div>
        {old ? <Field label="Client"><Input list="tracker-clients" value={v.client} onChange={put('client')} placeholder="Type the name" /><datalist id="tracker-clients">{data?.clients.map((c) => <option key={c.id} value={c.name} />)}</datalist></Field> : (
          <>
            <Field label="Name" note="For a company that is still to be formed, this is the name for now. It is changed when the company is incorporated."><Input required minLength={2} maxLength={200} value={v.name} onChange={put('name')} /></Field>
            <Field label="Type"><Select required value={v.entity_type} onChange={put('entity_type')}><option value="">Choose</option>{data?.entity_types.map((x) => <option key={x}>{x}</option>)}</Select></Field>
            <div className="grid gap-4 sm:grid-cols-2"><Field label="Partner in charge"><Select required value={v.partner} onChange={put('partner')}><option value="">Choose</option>{data?.partners.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select></Field><Field label="Employee" hint="optional"><Select value={v.employee} onChange={put('employee')}><option value="">Not decided</option>{data?.staff.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select></Field></div>
          </>
        )}
        <Problem e={go.error} />
        <Button type="submit" disabled={go.isPending || (old && !chosen)}>{old ? 'Create the tasks' : 'Add client and create tasks'}</Button>
        <p className="text-xs text-muted-foreground">Work Tracker makes them within about a minute.</p>
      </form>
    </Dialog>
  )
}
