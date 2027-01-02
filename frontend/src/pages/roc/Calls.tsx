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
import { inr } from '@/lib/roc'
import type { CallList } from '@/lib/rocCall'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Refused } from '../payroll/shared'
import { Field, Remove, Table, gone, useFresh } from './shared'

const ENDED = ['All paid', 'Finished', 'Kept by the company']

export function Calls() {
  const { client } = useAuth()
  const nav = useNavigate()
  const fresh = useFresh()
  const { data: d, error } = useQuery<CallList>({ queryKey: ['roc-calls'], queryFn: () => api('/api/roc/calls') })
  const [ask, setAsk] = useState(false)
  const [cid, setCid] = useState('')
  const add = useMutation({ mutationFn: () => api<{ id: number }>(`/api/roc/clients/${cid}/calls`, { method: 'POST' }), onSuccess: async (r) => { await fresh(); nav(`/roc/compliances/forfeiture/${r.id}?tab=details`) } })
  const able = d?.companies.filter((c) => c.can) ?? [], rows = d?.calls ?? []
  const tiles: [string, number, string][] = [['Open', rows.filter((r) => r.open).length, 'Not finished'], ['Money not paid', rows.filter((r) => r.late).length, 'The last day is over'], ['Board to decide', rows.filter((r) => r.decide).length, 'The notice is over'], ['Forfeited, not re-issued', rows.filter((r) => r.free).length, 'Kept by the company']]
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">A call on shares that are not fully paid, and the forfeiture of the shares if the money does not come.</p>{able.length > 0 && <Button onClick={() => { add.reset(); setCid(String(able.find((c) => c.id === client?.id)?.id ?? '')); setAsk(true) }}><Plus className="h-4 w-4" /> New call or forfeiture</Button>}</div>
    <Refused e={error as Error | null} />
    {d && rows.length > 0 && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>}
    {d && <Table heads={['Company', 'Shares', 'Not paid', 'Next step', 'Last date', '']} empty="No call and no forfeiture yet." right={[2]} rows={rows.map((r) => [
      <><Link className="font-medium hover:underline" to={`/roc/compliances/forfeiture/${r.id}`}>{r.name}</Link>{Number(r.left) > 0 && r.owing.length > 0 && <span className="block text-xs text-muted-foreground">{r.owing.join(', ')}{r.more > 0 && ` and ${r.more} more`}</span>}</>,
      <>{r.what || 'Not typed yet'}{r.each && <span className="block text-xs text-muted-foreground">{r.how.charAt(0).toUpperCase() + r.how.slice(1)}, ₹{inr(r.each)} each</span>}</>, Number(r.left) > 0 ? `₹${inr(r.left)}` : '',
      <Badge tone={!r.open ? (ENDED.includes(r.text) ? 'high' : 'low') : r.overdue ? 'low' : 'medium'}>{r.text}</Badge>, r.by ? <span className={cn('whitespace-nowrap', r.overdue && 'text-danger')}>{dmy(r.by)}</span> : '', <div className="flex items-center justify-end gap-1"><Button size="sm" variant="outline" onClick={() => nav(`/roc/compliances/forfeiture/${r.id}`)}>Open</Button><Remove small of={r.delete} what="the call or forfeiture" url={`/api/roc/calls/${r.id}`} info={gone(r.delete)} /></div>,
    ])} />}
    {d && !d.companies.length && <p className="text-sm text-muted-foreground">Start the record of a private company first, under <Link className="text-primary hover:underline" to="/roc/companies">All companies</Link>.</p>}
    {ask && <Dialog title="New call or forfeiture" close={() => setAsk(false)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate() }}><Field label="Company"><Select required value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Choose</option>{able.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field><Refused e={add.error as Error | null} /><div className="flex justify-end"><Button disabled={add.isPending}>Start</Button></div></form></Dialog>}
  </>
}
