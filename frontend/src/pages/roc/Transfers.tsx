import { useMutation, useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import type { TransferList } from '@/lib/rocWork'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Refused } from '../payroll/shared'
import { Field, Remove, Table, gone, useFresh } from './shared'

const WORK = ['Annual filing', 'Share transfer', 'Appointment of directors', 'Retirement of directors', 'Private placement', 'Forfeiture of shares', 'Rights issue', 'Strike off']

export type Work = 'year' | 'transfer' | 'appoint' | 'leave' | 'place' | 'call'
const READY: Work[] = ['year', 'transfer', 'appoint', 'leave', 'place', 'call']

/** The work a private company has under Compliances. Those not built yet are shown, and can't be opened. */
export const Works = ({ at, go }: { at: Work; go: (w: Work) => void }) => <nav aria-label="Work" className="flex flex-wrap gap-2">{WORK.map((w, i) => { const on = READY[i] === at, later = i >= READY.length; return <button key={w} type="button" disabled={later} aria-current={on ? 'page' : undefined} onClick={() => go(READY[i])} className={cn('rounded-full px-3 py-1.5 text-sm font-medium', on ? 'bg-primary/10 text-primary' : 'bg-muted text-muted-foreground', later ? 'opacity-60' : 'cursor-pointer hover:text-foreground')}>{w}{later && <span className="ml-1.5 text-xs font-normal">later</span>}</button> })}</nav>

export function Transfers() {
  const { client } = useAuth()
  const nav = useNavigate()
  const fresh = useFresh()
  const { data: d, error } = useQuery<TransferList>({ queryKey: ['roc-transfers'], queryFn: () => api('/api/roc/transfers') })
  const [ask, setAsk] = useState(false)
  const [cid, setCid] = useState('')
  const add = useMutation({ mutationFn: () => api<{ id: number }>(`/api/roc/clients/${cid}/transfers`, { method: 'POST' }), onSuccess: async (r) => { await fresh(); nav(`/roc/compliances/transfer/${r.id}?tab=details`) } })
  const able = d?.companies.filter((c) => c.can) ?? []
  const rows = d?.transfers ?? [], open = rows.filter((r) => r.open)
  const tiles: [string, number, string][] = [['Open', open.length, 'Not finished'], ['Late', rows.filter((r) => r.late).length, 'The last date is over'], ['Certificates to give', open.filter((r) => r.decided === 'approved').length, 'Within one month'], ['Finished', rows.length - open.length, 'Approved or refused']]
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">A sale, a gift, or after the death of a shareholder. For shares held on paper.</p>{able.length > 0 && <Button onClick={() => { add.reset(); setCid(String(able.find((c) => c.id === client?.id)?.id ?? '')); setAsk(true) }}><Plus className="h-4 w-4" /> New share transfer</Button>}</div>
    <Refused e={error as Error | null} />
    {d && rows.length > 0 && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>}
    {d && <Table heads={['Company', 'Transfer', 'Type', 'Papers received', 'Next step', 'Last date', '']} empty="No share transfer yet." rows={rows.map((r) => [
      <><Link className="font-medium hover:underline" to={`/roc/compliances/transfer/${r.id}`}>{r.name}</Link><span className="block text-xs text-muted-foreground">{r.small ? 'Small company' : 'Not a small company'}</span></>,
      <>{r.shares || 'Not typed yet'}{(r.giver || r.to) && <span className="block text-xs text-muted-foreground">{r.giver || '?'} to {r.to || '?'}</span>}</>, r.how, r.came ? dmy(r.came) : 'Not yet',
      <Badge tone={!r.open ? 'high' : r.late ? 'low' : 'medium'}>{r.text}</Badge>, r.by ? <span className={cn('whitespace-nowrap', r.late && 'text-danger')}>{dmy(r.by)}</span> : '', <div className="flex items-center justify-end gap-1"><Button size="sm" variant="outline" onClick={() => nav(`/roc/compliances/transfer/${r.id}`)}>Open</Button><Remove small of={r.delete} what="the share transfer" url={`/api/roc/transfers/${r.id}`} info={gone(r.delete)} /></div>,
    ])} />}
    {d && !d.companies.length && <p className="text-sm text-muted-foreground">Start the record of a private company first, under <Link className="text-primary hover:underline" to="/roc/companies">All companies</Link>.</p>}
    {ask && <Dialog title="New share transfer" close={() => setAsk(false)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate() }}><Field label="Company"><Select required value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Choose</option>{able.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field><Refused e={add.error as Error | null} /><div className="flex justify-end"><Button disabled={add.isPending}>Start</Button></div></form></Dialog>}
  </>
}
