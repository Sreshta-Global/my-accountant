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
import { inr, today } from '@/lib/roc'
import type { PlaceList } from '@/lib/rocPlace'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Refused } from '../payroll/shared'
import { Field, Remove, Table, gone, useFresh } from './shared'

/** 1 April of the financial year of today. */
const begun = () => { const t = today(), y = Number(t.slice(0, 4)); return `${t.slice(5) < '04-01' ? y - 1 : y}-04-01` }

export function Placements() {
  const { client } = useAuth()
  const nav = useNavigate()
  const fresh = useFresh()
  const { data: d, error } = useQuery<PlaceList>({ queryKey: ['roc-placements'], queryFn: () => api('/api/roc/placements') })
  const [ask, setAsk] = useState(false)
  const [cid, setCid] = useState('')
  const add = useMutation({ mutationFn: () => api<{ id: number }>(`/api/roc/clients/${cid}/placements`, { method: 'POST' }), onSuccess: async (r) => { await fresh(); nav(`/roc/compliances/placement/${r.id}?tab=details`) } })
  const able = d?.companies.filter((c) => c.can) ?? [], rows = d?.placements ?? []
  const tiles: [string, number, string][] = [['Open', rows.filter((r) => r.open).length, 'Not finished'], ['Shares to allot', rows.filter((r) => r.allot).length, 'Within 60 days of the money'], ['PAS-3 to file', rows.filter((r) => r.form).length, 'Within 15 days'], ['Finished this year', rows.filter((r) => !r.open && r.allotted && r.allotted >= begun()).length, 'In the register']]
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">New equity or preference shares for chosen persons, from the offer to Form PAS-3 and the share certificates.</p>{able.length > 0 && <Button onClick={() => { add.reset(); setCid(String(able.find((c) => c.id === client?.id)?.id ?? '')); setAsk(true) }}><Plus className="h-4 w-4" /> New private placement</Button>}</div>
    <Refused e={error as Error | null} />
    {d && rows.length > 0 && <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>}
    {d && <Table heads={['Company', 'Offer', 'Amount', 'Next step', 'Last date', '']} empty="No private placement yet." right={[2]} rows={rows.map((r) => [
      <><Link className="font-medium hover:underline" to={`/roc/compliances/placement/${r.id}`}>{r.name}</Link><span className="block text-xs text-muted-foreground">{r.small ? 'Small company' : 'Not a small company'}</span></>,
      <>{r.what || 'Not typed yet'}{r.persons > 0 && <span className="block text-xs text-muted-foreground">{r.persons} {r.persons === 1 ? 'person' : 'persons'}</span>}</>, r.amount ? `₹${inr(r.amount)}` : '',
      <Badge tone={!r.open ? (r.text === 'Finished' ? 'high' : 'low') : r.late ? 'low' : 'medium'}>{r.text}</Badge>, r.by ? <span className={cn('whitespace-nowrap', r.late && 'text-danger')}>{dmy(r.by)}</span> : '', <div className="flex items-center justify-end gap-1"><Button size="sm" variant="outline" onClick={() => nav(`/roc/compliances/placement/${r.id}`)}>Open</Button><Remove small of={r.delete} what="the private placement" url={`/api/roc/placements/${r.id}`} info={gone(r.delete)} /></div>,
    ])} />}
    {d && !d.companies.length && <p className="text-sm text-muted-foreground">Start the record of a private company first, under <Link className="text-primary hover:underline" to="/roc/companies">All companies</Link>.</p>}
    {ask && <Dialog title="New private placement" close={() => setAsk(false)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate() }}><Field label="Company"><Select required value={cid} onChange={(e) => setCid(e.target.value)}><option value="">Choose</option>{able.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field><Refused e={add.error as Error | null} /><div className="flex justify-end"><Button disabled={add.isPending}>Start</Button></div></form></Dialog>}
  </>
}
