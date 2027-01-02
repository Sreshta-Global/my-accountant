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
import type { SeatList } from '@/lib/rocSeat'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Refused } from '../payroll/shared'
import { Field, Remove, Table, gone, useFresh } from './shared'

export function Seats() {
  const { client } = useAuth()
  const nav = useNavigate()
  const fresh = useFresh()
  const { data: d, error } = useQuery<SeatList>({ queryKey: ['roc-appointments'], queryFn: () => api('/api/roc/appointments') })
  const [ask, setAsk] = useState(false)
  const [cid, setCid] = useState('')
  const add = useMutation({ mutationFn: () => api<{ id: number }>(`/api/roc/clients/${cid}/appointments`, { method: 'POST' }), onSuccess: async (r) => { await fresh(); nav(`/roc/compliances/appointment/${r.id}?tab=details`) } })
  const able = d?.companies.filter((c) => c.can) ?? [], rows = d?.appointments ?? [], open = rows.filter((r) => r.open)
  const tiles: [string, number, string][] = [['Open', open.length, 'Not finished'], ['DIR-12 to file', rows.filter((r) => r.form).length, 'Within 30 days'], ['Members to approve', rows.filter((r) => r.members).length, 'At the next general meeting'], ['Finished', rows.length - open.length, 'Nothing left to do']]
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">From the consent of the new Director to Form DIR-12 and the register.</p>{able.length > 0 && <Button onClick={() => { add.reset(); setCid(String(able.find((c) => c.id === client?.id)?.id ?? '')); setAsk(true) }}><Plus className="h-4 w-4" /> New appointment</Button>}</div>
    <Refused e={error as Error | null} />
    {d && rows.length > 0 && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>}
    {d && <Table heads={['Company', 'Person', 'Kind', 'From', 'Next step', 'Last date', '']} empty="No appointment yet." rows={rows.map((r) => [
      <><Link className="font-medium hover:underline" to={`/roc/compliances/appointment/${r.id}`}>{r.name}</Link><span className="block text-xs text-muted-foreground">{r.now} Directors now</span></>,
      <>{r.who || 'Not chosen yet'}{r.who && <span className="block text-xs text-muted-foreground">{r.din ? `DIN ${r.din}` : 'No DIN yet'}</span>}</>, r.how, r.start ? <span className="whitespace-nowrap">{dmy(r.start)}</span> : '',
      <Badge tone={!r.open ? (r.text === 'Finished' ? 'high' : 'low') : r.late ? 'low' : 'medium'}>{r.text}</Badge>, r.by ? <span className={cn('whitespace-nowrap', r.late && 'text-danger')}>{dmy(r.by)}</span> : '', <div className="flex items-center justify-end gap-1"><Button size="sm" variant="outline" onClick={() => nav(`/roc/compliances/appointment/${r.id}`)}>Open</Button><Remove small of={r.delete} what={`the appointment${r.who ? ` of ${r.who}` : ''}`} url={`/api/roc/appointments/${r.id}`} info={gone(r.delete)} /></div>,
    ])} />}
    {d && !d.companies.length && <p className="text-sm text-muted-foreground">Start the record of a private company first, under <Link className="text-primary hover:underline" to="/roc/companies">All companies</Link>.</p>}
    {ask && <Dialog title="New appointment" close={() => setAsk(false)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate() }}><Field label="Company"><Select required value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Choose</option>{able.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field><Refused e={add.error as Error | null} /><div className="flex justify-end"><Button disabled={add.isPending}>Start</Button></div></form></Dialog>}
  </>
}
