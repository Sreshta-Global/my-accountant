import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Check, Plus } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { today } from '@/lib/roc'
import type { Book, PassSet, SetRow } from '@/lib/rocPass'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused } from '../payroll/shared'
import { EditLine, EditPassed, Field, Remove, Tabs, gone, useFresh, useSuper } from './shared'
import { Paras } from './workParts'
import { Box, Checks, Docs } from './yearParts'

const TABS = [['agenda', 'Resolutions'], ['meeting', 'Meeting'], ['documents', 'Documents'], ['after', 'After the meeting']] as const
type Tab = (typeof TABS)[number][0]

export function RocResolutionSetPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const [q, setQ] = useSearchParams()
  const { data: d, error } = useQuery<PassSet>({ queryKey: ['roc-resolution-set', id], queryFn: () => api(`/api/roc/resolution-meetings/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the company, and choosing another one there leaves this page
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav('/roc/resolutions')
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Resolutions of a meeting" /><Refused e={error as Error | null} /></div>
  const tab: Tab = TABS.find(([k]) => k === q.get('tab'))?.[0] ?? 'agenda', board = d.type === 'Board', m = d.meeting
  const open = d.rows.filter((r) => r.id && !r.mark), last = d.dates[0]
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title={d.first ? 'First Board meeting after incorporation' : `Resolutions of the ${board ? 'Board meeting' : 'members’ meeting'} of ${dmy(m.on)}`} about={`${d.name}${d.first ? `, formed on ${dmy(d.incorporated)}` : ''}`}>
      <Button variant="outline" onClick={() => nav('/roc/resolutions')}><ArrowLeft className="h-4 w-4" /> All resolutions</Button>
      <Badge tone={m.held ? 'high' : last && last.by < today() ? 'low' : 'medium'}>{m.held ? `Held on ${dmy(m.on)}` : last ? `Hold it by ${dmy(last.by)}` : `On ${dmy(m.on)}`}</Badge>
      {m.held && <EditPassed go={(why) => nav(`/roc/compliances/meeting/${d.id}`, { state: { why } })} />}</Head>
    {m.held && <EditLine of={m.edited} />}
    <Tabs label="Parts of the work" tabs={TABS} at={tab} go={(t) => setQ({ tab: t }, { replace: true })} />
    {tab === 'agenda' && <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><Agenda d={d} /><div className="space-y-4">{d.dates.length > 0 && <Box title="Last dates"><ul className="space-y-2 text-sm">{d.dates.map((x) => <li key={x.text} className="flex justify-between gap-3"><span className="text-muted-foreground">{x.text}</span><b className={cn('whitespace-nowrap', x.by < today() && 'text-muted-foreground')}>{dmy(x.by)}</b></li>)}</ul></Box>}<Decide d={d} left={open} />{board && d.can.prepare && <Members d={d} />}<Box title="Checks"><Checks rows={d.checks} /></Box></div></div>}
    {tab === 'meeting' && <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><Box title={`${m.title} of ${dmy(m.on)}`} side={m.held && <Badge tone="info">Held</Badge>}><div className="space-y-3 text-sm"><p>{m.ready ? `Notice ${m.notice_on ? `sent on ${dmy(m.notice_on)}` : 'date not typed'}. ${m.came[0]} of ${m.came[1]} ${board ? 'Directors' : 'members'} marked as present.` : 'Open the meeting to type its time, the chair, the notice date and who was present.'}</p><Link to={`/roc/compliances/meeting/${d.id}`}><Button type="button" size="sm">Open the meeting</Button></Link></div></Box><Box title="Checks"><Checks rows={d.checks} /></Box></div>}
    {tab === 'documents' && <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><Box tight title="Papers of the meeting"><Docs rows={m.papers} url={`/api/roc/meetings/${d.id}`} name={`${d.name} ${m.on}`} /></Box><Box tight title="Extracts, certified true copies"><ul className="divide-y divide-border text-sm">{d.rows.filter((r) => r.id).map((r) => r.mark === 'passed' ? <Docs key={r.id} rows={[{ key: 'copy', name: r.title, left: [], later: '' }]} url={`/api/roc/resolutions/${r.id}`} name={d.name} /> : <li key={r.id} className="px-4 py-2.5"><p className="font-medium">{r.title}</p><p className="text-xs text-muted-foreground">{r.mark === 'lost' ? 'Not passed' : 'After it is passed'}</p></li>)}</ul></Box></div>}
    {tab === 'after' && <After d={d} />}
  </div>
}

function Agenda({ d }: { d: PassSet }) {
  const fresh = useFresh()
  const [see, setSee] = useState<SetRow | null>(null)
  const [more, setMore] = useState(false)
  const [key, setKey] = useState('')
  const board = d.type === 'Board'
  const { data: b } = useQuery<Book>({ queryKey: ['roc-standard'], queryFn: () => api('/api/roc/standard'), enabled: more })
  const add = useMutation({ mutationFn: () => api(`/api/roc/resolution-meetings/${d.id}/add`, { body: { who: board ? 'board' : 'members', key } }), onSuccess: async () => { setMore(false); setKey(''); await fresh() } })
  const here = new Set(d.more.map((x) => x.key))
  return <><Box tight title="Agenda" side={d.can.prepare && !d.meeting.held && <Button size="sm" variant="outline" onClick={() => { add.reset(); setMore(true) }}><Plus className="h-3.5 w-3.5" /> Add one more</Button>}><ol className="divide-y divide-border">{d.rows.map((r, i) => <li key={`${r.id}-${i}`} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2 px-4 py-2.5 text-sm"><div className="min-w-48 flex-1"><p className="font-medium">{i + 1}. {r.title}</p><p className="text-xs text-muted-foreground">{r.left.length ? `To fill in: ${r.left.join(', ')}` : r.about}</p></div>
      <div className="flex items-center gap-1.5">{r.mark && <Badge tone={r.mark === 'passed' ? 'high' : 'low'}>{r.mark === 'passed' ? 'Passed' : 'Not passed'}</Badge>}<Button size="sm" variant="ghost" aria-label={`Words of ${r.title}`} onClick={() => setSee(r)}>Words</Button>{r.id && <Link to={`/roc/resolutions/${r.id}`}><Button size="sm" variant={r.left.length ? 'default' : 'outline'} aria-label={`${r.left.length ? 'Fill in' : 'Open'} ${r.title}`}>{r.left.length ? 'Fill in' : 'Open'}</Button></Link>}{r.id && r.delete && <Remove small of={r.delete} what={r.title} url={`/api/roc/resolutions/${r.id}`} info={gone(r.delete)} />}</div></li>)}</ol></Box>
    {see && <Dialog wide title={see.title} close={() => setSee(null)}><Paras text={see.text || 'No resolution for this item.'} /></Dialog>}
    {more && <Dialog title="Add one more" close={() => setMore(false)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); add.mutate() }}><Field label="Resolution"><Select required value={key} onChange={(e) => setKey(e.target.value)}><option value="">Choose</option>{d.more.map((x) => <option key={x.key} value={x.key}>{x.title}</option>)}{b?.rows.filter((r) => r.who === (board ? 'board' : 'members') && !here.has(r.key)).map((r) => <option key={r.key} value={r.key}>{r.title}</option>)}<option value="own">Something else, in my own words</option></Select></Field><Refused e={add.error as Error | null} /><div className="flex justify-end"><Button disabled={add.isPending}>Add</Button></div></form></Dialog>}</>
}

function Decide({ d, left }: { d: PassSet; left: SetRow[] }) {
  const fresh = useFresh()
  const [sure, setSure] = useState(false)
  const go = useMutation({ mutationFn: () => api<{ done: number }>(`/api/roc/resolution-meetings/${d.id}/decide`, { body: { really: sure } }), onSuccess: fresh })
  const m = d.meeting, who = d.type === 'Board' ? 'Board' : 'members'
  return <Box title={`Decision of the ${who}`}>{!left.length ? <p className="text-sm">Every decision is recorded.</p> : m.on > today() ? <p className="text-sm text-muted-foreground">The day of the meeting is still to come. Record it after that day.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>{left.some((r) => r.left.length) && <p className="text-muted-foreground">{left.filter((r) => r.left.length).length} still to fill in, or to take off the agenda.</p>}<label className="flex items-start gap-2"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The {who} really passed {left.length === 1 ? 'this' : `all ${left.length}`} at the meeting of {dmy(m.on)}.</span></label><Button disabled={go.isPending || left.some((r) => r.left.length)}>{go.isPending ? 'Saving…' : left.length === 1 ? 'Record' : 'Record all'}</Button><p className="text-xs text-muted-foreground">If one was not passed, open it and record that first.{!m.held && ' The meeting is recorded as held too.'}</p><Refused e={go.error as Error | null} /></form>}</Box>
}

const NEED: [string, string][] = [['auditors_members', 'First Auditors, if the Board did not appoint them'], ['capital', 'Increase the authorised capital'], ['articles', 'New articles of association'], ['name', 'Change the name'], ['objects', 'Change the objects']]

function Members({ d }: { d: PassSet }) {
  const nav = useNavigate()
  const fresh = useFresh()
  const [keys, setKeys] = useState<string[]>([])
  const [on, setOn] = useState('')
  const go = useMutation({ mutationFn: () => api<{ meeting: number }>(`/api/roc/clients/${d.client}/resolutions/together`, { body: { on, keys, board: d.meeting.held ? null : d.id } }), onSuccess: async (r) => { await fresh(); nav(`/roc/resolutions/meeting/${r.meeting}`) } })
  return <Box title={d.first ? 'Meeting of the members after incorporation' : 'Something for the members too?'}><form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p>{d.first ? 'Most of the first work is for the Board. The members are needed only for some of it:' : 'These need a meeting of the members:'}</p>{NEED.map(([k, l]) => <label key={k} className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={keys.includes(k)} onChange={(e) => setKeys(e.target.checked ? [...keys, k] : keys.filter((x) => x !== k))} /><span>{l}</span></label>)}
    {keys.length > 0 && <Field label="Date of their meeting"><Input required type="date" min={d.meeting.on} value={on} onChange={(e) => setOn(e.target.value)} /></Field>}<Button variant="outline" disabled={!keys.length || go.isPending}>Prepare their meeting</Button>{!d.meeting.held && keys.length > 0 && <p className="text-xs text-muted-foreground">This Board meeting calls it. That goes on the agenda here.</p>}<Refused e={go.error as Error | null} /></form></Box>
}

function After({ d }: { d: PassSet }) {
  const fresh = useFresh()
  const boss = useSuper()
  const tick = useMutation({ mutationFn: ({ id, key, done }: { id: number; key: string; done: boolean }) => api(`/api/roc/resolutions/${id}/ticks/${key}`, { method: 'PUT', body: { done } }), onSuccess: fresh })
  const rows = d.rows.flatMap((r) => r.after.map((a) => ({ ...a, r }))).sort((a, b) => (a.by ?? '9').localeCompare(b.by ?? '9'))
  return <><Box tight title="What to do now"><ul className="divide-y divide-border text-sm">{[...rows, { key: 'sign', text: 'Enter and sign the minutes', by: null, done: d.signed, form: null, r: null }].map((a, i) => <li key={i} className="flex flex-wrap items-center justify-between gap-3 px-4 py-2.5"><div><p className="font-medium">{a.text}</p><p className="text-xs text-muted-foreground">{a.r ? a.r.title : 'Keep the signed copy on the page of the meeting'}{a.by && !a.done && <span className={cn(a.by < today() && 'text-danger')}>. Last date {dmy(a.by)}</span>}</p></div>
    {a.done && (a.form || !a.r || !boss) ? <Badge tone="high"><Check className="mr-1 inline h-3 w-3" />Done</Badge> : a.form || !a.r ? <Link to={a.r ? `/roc/resolutions/${a.r.id}?tab=after` : `/roc/compliances/meeting/${d.id}`}><Button size="sm" variant="outline">{a.r ? 'File' : 'Open'}</Button></Link> : a.r.mark === 'passed' ? <label className="flex items-center gap-2"><input type="checkbox" disabled={!d.can.prepare || tick.isPending} checked={a.done} onChange={(e) => tick.mutate({ id: a.r!.id!, key: a.key, done: e.target.checked })} /> Done</label> : <span className="text-xs text-muted-foreground">After it is passed</span>}</li>)}</ul></Box><Refused e={tick.error as Error | null} /></>
}
