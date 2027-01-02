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
import type { LeaveList } from '@/lib/rocLeave'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Refused } from '../payroll/shared'
import { Field, Remove, Table, gone, useFresh } from './shared'

export function Leaves() {
  const { client } = useAuth()
  const nav = useNavigate()
  const fresh = useFresh()
  const { data: d, error } = useQuery<LeaveList>({ queryKey: ['roc-leavings'], queryFn: () => api('/api/roc/leavings') })
  const [ask, setAsk] = useState(false)
  const [cid, setCid] = useState('')
  const add = useMutation({ mutationFn: () => api<{ id: number }>(`/api/roc/clients/${cid}/leavings`, { method: 'POST' }), onSuccess: async (r) => { await fresh(); nav(`/roc/compliances/leaving/${r.id}?tab=details`) } })
  const able = d?.companies.filter((c) => c.can) ?? [], rows = d?.leavings ?? [], open = rows.filter((r) => r.open)
  const tiles: [string, number, string][] = [['Open', open.length, 'Not finished'], ['DIR-12 to file', rows.filter((r) => r.form).length, 'Within 30 days'], ['Not in the register yet', open.filter((r) => !r.entered).length, 'The last day is to be recorded'], ['Finished', rows.length - open.length, 'Nothing left to do']]
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">A resignation, a removal, a death and other cases, up to Form DIR-12 and the register.</p>{able.length > 0 && <Button onClick={() => { add.reset(); setCid(String(able.find((c) => c.id === client?.id)?.id ?? '')); setAsk(true) }}><Plus className="h-4 w-4" /> A Director leaves</Button>}</div>
    <Refused e={error as Error | null} />
    {d && rows.length > 0 && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>}
    {d && <Table heads={['Company', 'Person', 'Why', 'Last day', 'Next step', 'Last date', '']} empty="No Director who leaves yet." rows={rows.map((r) => [
      <><Link className="font-medium hover:underline" to={`/roc/compliances/leaving/${r.id}`}>{r.name}</Link><span className="block text-xs text-muted-foreground">{r.now} Directors now{r.entered || r.after === null ? '' : `, ${r.after} after`}</span></>,
      <>{r.who || 'Not chosen yet'}{r.who && <span className="block text-xs text-muted-foreground">{r.din ? `DIN ${r.din}` : 'No DIN yet'}</span>}</>, r.how, r.last ? <span className="whitespace-nowrap">{dmy(r.last)}</span> : '',
      <Badge tone={!r.open ? (r.text === 'Finished' ? 'high' : 'low') : r.late ? 'low' : 'medium'}>{r.text}</Badge>, r.by ? <span className={cn('whitespace-nowrap', r.late && 'text-danger')}>{dmy(r.by)}</span> : '', <div className="flex items-center justify-end gap-1"><Button size="sm" variant="outline" onClick={() => nav(`/roc/compliances/leaving/${r.id}`)}>Open</Button><Remove small of={r.delete} what={r.who ? `the leaving of ${r.who}` : 'this'} url={`/api/roc/leavings/${r.id}`} info={gone(r.delete)} /></div>,
    ])} />}
    {d && !d.companies.length && <p className="text-sm text-muted-foreground">Start the record of a private company first, under <Link className="text-primary hover:underline" to="/roc/companies">All companies</Link>.</p>}
    {ask && <Dialog title="A Director leaves" close={() => setAsk(false)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate() }}><Field label="Company"><Select required value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Choose</option>{able.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field><Refused e={add.error as Error | null} /><div className="flex justify-end"><Button disabled={add.isPending}>Start</Button></div></form></Dialog>}
  </>
}
