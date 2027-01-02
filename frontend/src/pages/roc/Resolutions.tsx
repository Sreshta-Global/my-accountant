import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, ArrowRight, Lock, PenLine, Plus } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { today } from '@/lib/roc'
import type { Book, PassList, Who } from '@/lib/rocPass'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused } from '../payroll/shared'
import { Field, Remove, Table, gone, useFresh } from './shared'
import { Box } from './yearParts'

const useList = () => useQuery<PassList>({ queryKey: ['roc-resolutions'], queryFn: () => api('/api/roc/resolutions') })

/** Who passes it. */
function Chips<T extends string>({ rows, at, go }: { rows: [T, string][]; at: T; go: (k: T) => void }) {
  return <div role="group" aria-label="Passed by" className="flex flex-wrap gap-2">{rows.map(([k, l]) => <button key={k} type="button" aria-pressed={at === k} onClick={() => go(k)} className={cn('cursor-pointer rounded-md border px-3 py-1.5 text-sm font-medium', at === k ? 'border-primary bg-primary text-primary-foreground' : 'border-border bg-card hover:bg-muted')}>{l}</button>)}</div>
}

export function RocResolutionsPage() {
  const { setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useList()
  const [q, setQ] = useSearchParams()
  const [all, setAll] = useState(false)
  const at = (q.get('who') ?? 'all') as Who | 'all'
  const rows = d?.resolutions.filter((r) => at === 'all' || r.who === at) ?? []
  const tiles: [string, number, string][] = d ? [['To pass', d.tiles.pass, 'Draft, or notice sent'], ['To file with the ROC', d.tiles.file, 'Within the last date'], ['Minutes to sign', d.tiles.sign, 'Within 30 days'], ['Passed this year', d.tiles.year, 'All companies']] : []
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title="Resolutions" about="Every resolution of every company, whoever passed it.">{d?.companies.some((x) => x.can) && <Button onClick={() => nav('/roc/resolutions/new')}><Plus className="h-4 w-4" /> New resolution</Button>}</Head>
    <Refused e={error as Error | null} />
    {d && <><Chips<Who | 'all'> rows={[['all', 'All'], ...(Object.entries(d.who) as [Who, string][])]} at={at} go={(k) => { setAll(false); setQ(k === 'all' ? {} : { who: k }, { replace: true }) }} />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>
      <Table heads={['Company', 'Resolution', 'Passed by', 'How', 'Date', 'Next step', '']} empty="No resolutions yet." rows={(all ? rows : rows.slice(0, 50)).map((r) => [
        r.name, <><Link className="font-medium hover:underline" to={r.to} onClick={() => setClientOrg(r.client)}>{r.title}</Link>{r.sub && <span className="block text-xs text-muted-foreground">{r.sub}</span>}</>, d.who[r.who], r.how, r.on ? <span className="whitespace-nowrap">{dmy(r.on)}</span> : '',
        <span className="inline-flex flex-wrap items-center gap-1.5"><Badge tone={r.late ? 'low' : r.open ? 'medium' : r.text.startsWith('Not ') ? 'low' : 'high'}>{r.text}</Badge>{r.locked && <Lock aria-label="Done and locked" className="h-3.5 w-3.5 text-muted-foreground" />}{r.by && r.open && <span className={cn('block w-full text-xs', r.late ? 'text-danger' : 'text-muted-foreground')}>Last date {dmy(r.by)}</span>}</span>,
        <div className="flex items-center justify-end gap-1"><Link to={r.to} onClick={() => setClientOrg(r.client)}><Button size="sm" variant="outline">Open</Button></Link>{r.id && r.delete && <Remove small of={r.delete} what="this resolution" url={`/api/roc/resolutions/${r.id}`} info={gone(r.delete)} />}</div>])} />
      {!all && rows.length > 50 && <Button variant="outline" onClick={() => setAll(true)}>Show all {rows.length}</Button>}
      <p className="text-xs text-muted-foreground">Resolutions passed on the page of an appointment, a share transfer or an AGM are shown here too. Nothing is typed twice.</p></>}
  </div>
}

const COLS: Record<string, number> = { start: 0, bank: 1, run: 1, register: 2 }

export function RocNewResolutionPage() {
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const fresh = useFresh()
  const { data: l, error } = useList()
  const { data: b, error: bad } = useQuery<Book>({ queryKey: ['roc-standard'], queryFn: () => api('/api/roc/standard') })
  const [q, setQ] = useSearchParams()
  const [first, setFirst] = useState(false)
  const at = (q.get('who') ?? 'board') as Who
  const co = l?.companies.find((c) => c.id === client?.id && c.can)
  const add = useMutation({ mutationFn: (key: string) => api<{ id: number }>(`/api/roc/clients/${co!.id}/resolutions`, { body: { who: at, key } }), onSuccess: async (r) => { await fresh(); nav(`/roc/resolutions/${r.id}`) } })
  const use = (key: string) => <Button size="sm" variant="outline" aria-label={`Use ${b!.rows.find((r) => r.key === key)?.title}`} disabled={!co || add.isPending} onClick={() => add.mutate(key)}>Use</Button>
  const line = (k: string, title: ReactNode, about: string, side: ReactNode) => <li key={k} className="flex items-center justify-between gap-3 px-4 py-2.5"><div className="min-w-0 text-sm"><p className="font-medium">{title}</p><p className="text-xs text-muted-foreground">{about}</p></div>{side}</li>
  const rows = b?.rows.filter((r) => r.who === at) ?? [], groups = [...new Set(rows.map((r) => r.group))]
  const box = (g: string) => <Box key={g} tight title={b!.groups[g]}><ul className="divide-y divide-border">{g === 'start' && line('first', <span className="text-primary">First Board meeting, all in one</span>, `${b!.first} resolutions, within 30 days`, <Button size="sm" disabled={!co} onClick={() => setFirst(true)}>Start</Button>)}{rows.filter((r) => r.group === g).map((r) => line(r.key, r.title, r.about, use(r.key)))}</ul></Box>
  const links = b?.links.filter((x) => x.who.includes(at)) ?? []
  const own = links.length > 0 && b && <Box tight title="Opens its own page"><ul className="divide-y divide-border">{links.map((x) => line(x.title, x.title, x.about, <Link to={x.to}><Button size="sm" variant="outline"><ArrowRight className="h-3.5 w-3.5" /> Go</Button></Link>))}</ul></Box>
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title="New resolution" about="Choose who passes it, then the standard resolution. Or write your own."><Button variant="outline" onClick={() => nav('/roc/resolutions')}><ArrowLeft className="h-4 w-4" /> All resolutions</Button><Button variant="outline" disabled={!co || add.isPending} onClick={() => add.mutate('own')}><PenLine className="h-4 w-4" /> Write my own</Button></Head>
    <Refused e={(error ?? bad ?? add.error) as Error | null} />
    {l && b && <>
      {!co && <Card className="border-warning/50 bg-warning/10"><CardContent className="flex flex-wrap items-end justify-between gap-3 p-4 text-sm"><p>{client ? `${client.name} has no company record as a private limited company here, or you can only view it.` : 'Choose the company first.'}</p><Field label="Company"><Select className="w-72" value="" onChange={(e) => setClientOrg(Number(e.target.value))}><option value="">Choose</option>{l.companies.filter((c) => c.can).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></Field></CardContent></Card>}
      <Chips<Who> rows={Object.entries(b.who) as [Who, string][]} at={at} go={(k) => { add.reset(); setQ(k === 'board' ? {} : { who: k }, { replace: true }) }} />
      <div className={cn('grid items-start gap-4', at === 'board' ? 'lg:grid-cols-3' : 'lg:grid-cols-2')}>{(at === 'board' ? [0, 1, 2] : [0, 1]).map((n) => <div key={n} className="min-w-0 space-y-4">{groups.filter((g) => (at === 'board' ? COLS[g] : 0) === n).map(box)}{n === (at === 'board' ? 2 : 1) && own}</div>)}</div>
      <p className="text-xs text-muted-foreground">{b.rows.length} standard resolutions in all. A Super Admin can change their words for the whole firm under <Link className="text-primary hover:underline" to="/roc/rules?tab=words">Forms and rules</Link>.</p></>}
    {first && co && <FirstMeeting co={co} n={b!.first} close={() => setFirst(false)} />}
  </div>
}

function FirstMeeting({ co, n, close }: { co: PassList['companies'][number]; n: number; close: () => void }) {
  const nav = useNavigate()
  const fresh = useFresh()
  const [on, setOn] = useState('')
  const last = co.incorporated ? new Date(new Date(co.incorporated).getTime() + 30 * 86_400_000).toISOString().slice(0, 10) : null
  const go = useMutation({ mutationFn: () => api<{ meeting: number }>(`/api/roc/clients/${co.id}/resolutions/first`, { body: { on } }), onSuccess: async (r) => { await fresh(); nav(`/roc/resolutions/meeting/${r.meeting}`) } })
  return <Dialog title="First Board meeting after incorporation" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
    <p>{co.name} was formed on {co.incorporated ? dmy(co.incorporated) : 'a date not typed yet'}.{last && <> The first Board meeting is held by <b>{dmy(last)}</b>{last < today() && ', which is over. If it was held, type the day it was really held'}.</>} {n} resolutions go on its agenda. Those not needed can be taken off.</p>
    <Field label="Date of the meeting"><Input required type="date" min={co.incorporated ?? undefined} value={on} onChange={(e) => setOn(e.target.value)} /></Field>
    <Refused e={go.error as Error | null} /><div className="flex justify-end"><Button disabled={go.isPending}>{go.isPending ? 'Preparing…' : 'Prepare it'}</Button></div></form></Dialog>
}
