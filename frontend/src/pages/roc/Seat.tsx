import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Check, Copy, Download, Plus, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { today } from '@/lib/roc'
import type { Appointment, Firm, Part, Seat, SeatMeeting } from '@/lib/rocSeat'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, AddPaper, Field, Papers, PersonForm, Tabs, useFresh, useSave } from './shared'
import { Box, Checks, Docs, Say } from './yearParts'

const TABS = [['steps', 'Steps'], ['details', 'Details'], ['board', 'Board meeting'], ['members', 'Members’ meeting'], ['documents', 'Documents'], ['form', 'Form DIR-12']] as const
type Tab = (typeof TABS)[number][0]
const NEW_FIRM: Firm = { name: '', director: true, nature: '', holding: '', since: null, until: null }

export function RocSeatPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<Appointment>({ queryKey: ['roc-appointment', id], queryFn: () => api(`/api/roc/appointments/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the appointment, and choosing another company there leaves it
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav('/roc/compliances?work=appoint')
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Appointment of a Director" /><Refused e={error as Error | null} /></div>
  return <Loaded key={d.id} d={d} />
}

function Loaded({ d }: { d: Appointment }) {
  const nav = useNavigate()
  const get = useSave()
  const [q, setQ] = useSearchParams()
  const shown = TABS.filter(([k]) => k !== 'members' || d.asks)
  const tab: Tab = shown.find(([k]) => k === q.get('tab'))?.[0] ?? 'steps'
  const [dirty, setDirty] = useState(false)
  const [leave, setLeave] = useState<Tab | null>(null)
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/appointments/${d.id}`, over = d.marks[d.main]
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Appointment of a Director" about={`${d.seat.who ? d.who : 'Not chosen yet'}, ${d.how}, ${d.name}`}>
        <Button variant="outline" onClick={() => nav('/roc/compliances?work=appoint')}><ArrowLeft className="h-4 w-4" /> All appointments</Button>
        <Badge tone={over === 'passed' ? 'high' : over ? 'low' : 'medium'}>{over === 'passed' ? `Appointed from ${dmy(d.since!)}` : over ? 'Not appointed' : 'Open'}</Badge>
        <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `Appointment of a Director ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
      </Head>
      <Tabs label="Parts of the appointment" tabs={shown} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
      <Refused e={get.error as Error | null} />
      {d.cancelled && !over && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">The appointment was recorded and then cancelled: {d.cancelled}</p>}
      {tab === 'steps' && <Steps d={d} go={go} />}
      {tab === 'details' && <Details key={String(d.locked)} d={d} url={url} setDirty={setDirty} />}
      {tab === 'board' && <Meeting key="board" part="board" d={d} url={url} />}
      {tab === 'members' && <Meeting key="general" part="general" d={d} url={url} />}
      {tab === 'documents' && <Documents d={d} url={url} />}
      {tab === 'form' && <Forms d={d} url={url} />}
      {leave && <Dialog title="Leave without saving?" close={() => setLeave(null)}><p className="text-sm">What you typed here is not saved yet.</p><div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setLeave(null)}>Stay here</Button><Button variant="danger" onClick={() => go(leave)}>Leave</Button></div></Dialog>}
    </div>
  )
}

function Steps({ d, go }: { d: Appointment; go: (t: string) => void }) {
  return <div className="space-y-4">
    <Box tight title="What to do"><ol className="divide-y divide-border">{d.steps.map((s, i) => <li key={s.text} className="flex items-start gap-3 px-4 py-3 text-sm"><span className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-semibold', s.done ? 'bg-success/15 text-success' : s.late ? 'bg-danger/15 text-danger' : 'bg-muted text-muted-foreground')}>{s.done ? <Check aria-label="Done" className="h-3.5 w-3.5" /> : i + 1}</span>
      <div className="min-w-0 flex-1"><p className="font-medium">{s.text}</p><p className="text-xs text-muted-foreground">{s.note}{s.by && !s.done && <span className={cn(s.late && 'text-danger')}>{s.note && '. '}Last date {dmy(s.by)}</span>}</p></div><Button size="sm" variant="outline" onClick={() => go(s.tab)}>Open</Button></li>)}</ol></Box>
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Box tight title={d.marks[d.main] === 'passed' ? 'Directors now' : 'Directors after this'}><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th>Director</th><th>Post</th><th>Since</th></tr></thead><tbody className="divide-y divide-border [&_td]:px-4 [&_td]:py-2">{d.directors_after.map((r) => <tr key={r.who + r.post} className={r.new ? 'font-medium' : ''}><td>{r.who}</td><td>{r.post}</td><td className="whitespace-nowrap">{r.since ? dmy(r.since) : ''}</td></tr>)}</tbody></table></div></Box>
      <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

function Details({ d, url, setDirty }: { d: Appointment; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const nav = useNavigate()
  const [f, setF] = useState<Seat>(d.seat)
  const [said, setSaid] = useState('')
  const [touched, setTouched] = useState(false)
  const [who, setWho] = useState<null | { side?: 'who' | 'place_of'; id?: number }>(null)
  const [drop, setDrop] = useState(false)
  const can = d.can.prepare && !d.locked, md = f.how === 'md' || f.how === 'wtd'
  const set = (x: Partial<Seat>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const save = useMutation({
    mutationFn: () => api(url, { method: 'PUT', body: { ...f, years: f.years || null, pay: String(f.pay ?? '').replace(/[,\s₹]/g, '') || null } }),
    onSuccess: async () => { const r = await api<Appointment>(url); await fresh(); setF(r.seat); setTouched(false); setDirty(false); setSaid('Saved.') },
  })
  const del = useMutation({ mutationFn: () => api(url, { method: 'DELETE' }), onSuccess: async () => { nav('/roc/compliances?work=appoint', { replace: true }); await fresh() } })
  const text = (k: keyof Seat, label: string, more: { num?: boolean; place?: string; wide?: boolean; max?: number } = {}) => <Field label={label} wide={more.wide}><Input inputMode={more.num ? 'decimal' : undefined} maxLength={more.max ?? 200} placeholder={more.place} value={(f[k] as string | number | null) ?? ''} onChange={(e) => set({ [k]: e.target.value } as Partial<Seat>)} /></Field>
  const day = (k: keyof Seat, label: string, ahead = false) => <Field label={label}><Input type="date" max={ahead ? undefined : today()} value={(f[k] as string | null) ?? ''} onChange={(e) => set({ [k]: e.target.value || null } as Partial<Seat>)} /></Field>
  const pick = (k: keyof Seat, label: string, opts: [string, string][]) => <Field label={label}><Select value={(f[k] as string | null) ?? ''} onChange={(e) => set({ [k]: e.target.value || null } as Partial<Seat>)}><option value="">Choose</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
  const person = (side: 'who' | 'place_of', label: string) => <div><Field label={label}><Select value={f[side] ?? ''} onChange={(e) => (e.target.value === 'new' ? setWho({ side }) : set({ [side]: Number(e.target.value) || null }))}><option value="">Choose</option>{d.people.filter((p) => p.kind !== 'body').map((p) => <option key={p.id} value={p.id}>{p.name}{p.din ? `, DIN ${p.din}` : ''}</option>)}<option value="new">Add someone new…</option></Select></Field>{side === 'who' && f.who && can && <button type="button" className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setWho({ id: f.who! })}>DIN, PAN, address and other details</button>}</div>
  const firm = (i: number, x: Partial<Firm>) => set({ firms: f.firms.map((y, j) => (j === i ? { ...y, ...x } : y)) })
  return <div className="space-y-4"><Said text={said} />
    {d.locked && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">The meeting is recorded with this, so it can't be changed. The details of the person can still be changed under <Link className="text-primary hover:underline" to="/roc/record">Company record</Link>.</p>}
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_21rem]"><fieldset disabled={!can} className="min-w-0 space-y-4">
      <Box title="The appointment"><div className="grid gap-3 sm:grid-cols-3">
        <Field label="Kind"><Select value={f.how} onChange={(e) => set({ how: e.target.value })}>{Object.entries(d.kinds).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>{person('who', 'Person')}{day('start', 'From. Left empty, the day of the meeting', true)}
        {['additional', 'nominee', 'alternate'].includes(f.how) && text('article', 'Article that allows it', { place: 'article 15', max: 100 })}
        {!md && <Field label="Full-time or not"><Select value={f.fulltime ? 'yes' : 'no'} onChange={(e) => set({ fulltime: e.target.value === 'yes' })}><option value="no">Not full-time</option><option value="yes">Full-time</option></Select></Field>}{pick('category', 'Category', [['Professional', 'Professional'], ['Promoter', 'Promoter'], ['Independent', 'Independent']])}
        {md && <>{text('years', 'For how many years, 5 at most', { num: true, max: 1 })}</>}{(md || f.fulltime) && text('pay', 'Pay a month ₹. Type 0 for none', { num: true, max: 20 })}
        {f.how === 'vacancy' && <>{person('place_of', 'Director who left')}{day('left_on', 'Left on')}{text('left_why', 'Why', { place: 'resignation', max: 100 })}{day('term', 'End of that Director’s term, if any', true)}</>}
        {f.how === 'nominee' && <>{text('named_by', 'Named by', { place: 'Lender or investor' })}{day('named_on', 'Date of its letter')}</>}
        {f.how === 'alternate' && <>{person('place_of', 'In the place of')}{day('left_on', 'Outside India from', true)}</>}
        <div className="sm:col-span-3"><Field label="Experience, for the minutes and the members"><textarea rows={2} maxLength={2000} className={AREA} value={f.why} onChange={(e) => set({ why: e.target.value })} /></Field></div>
        <div className="sm:col-span-2">{text('relative', 'Relation with the other Directors, if any', { place: 'is not a relative of any Director', max: 300 })}</div>
        <Field label="Letter and form signed by"><Select value={f.by ?? ''} onChange={(e) => set({ by: Number(e.target.value) || null })}><option value="">Choose</option>{[...new Set([...d.directors, ...(f.by ? [f.by] : [])])].map((i) => <option key={i} value={i}>{d.people.find((p) => p.id === i)?.name}</option>)}</Select></Field></div></Box>
      {!md && <><Box title="Forms of the new Director"><div className="grid gap-3 sm:grid-cols-3">{day('dir2_on', 'DIR-2 signed on')}{day('dir8_on', 'DIR-8 signed on')}{day('mbp_on', 'MBP-1 signed on')}{pick('clearance', 'Security clearance needed?', [['no', 'No'], ['yes', 'Yes']])}<div className="sm:col-span-2">{text('institute', 'Professional institute and numbers, if any', { place: 'None' })}</div></div></Box>
        <Box tight title="Other companies and firms" side={can && <Button type="button" size="sm" variant="outline" onClick={() => set({ firms: [...f.firms, NEW_FIRM] })}><Plus className="h-3.5 w-3.5" /> Add</Button>}>{f.firms.length ? <div className="divide-y divide-border">{f.firms.map((y, i) => <div key={i} className="grid items-end gap-3 p-4 sm:grid-cols-6"><div className="sm:col-span-3"><Field label="Name"><Input required maxLength={200} value={y.name} onChange={(e) => firm(i, { name: e.target.value })} /></Field></div><Field label="Other interest"><Input maxLength={100} placeholder="Member" value={y.nature} onChange={(e) => firm(i, { nature: e.target.value })} /></Field><Field label="Shares"><Input maxLength={60} placeholder="20%" value={y.holding} onChange={(e) => firm(i, { holding: e.target.value })} /></Field>
          <div className="flex justify-end"><Button type="button" size="sm" variant="outline" aria-label={`Take out ${y.name || 'this one'}`} onClick={() => set({ firms: f.firms.filter((_, j) => j !== i) })}><X className="h-3.5 w-3.5" /></Button></div>
          <label className="flex items-center gap-2 pb-2 text-sm sm:col-span-2"><input type="checkbox" checked={y.director} onChange={(e) => firm(i, { director: e.target.checked })} /> Is a Director there</label><div className="sm:col-span-2"><Field label="Since"><Input type="date" value={y.since ?? ''} onChange={(e) => firm(i, { since: e.target.value || null })} /></Field></div><div className="sm:col-span-2"><Field label="Left on, if over"><Input type="date" value={y.until ?? ''} onChange={(e) => firm(i, { until: e.target.value || null })} /></Field></div></div>)}</div> : <p className="p-4 text-sm text-muted-foreground">None. Add those of the last three years too. They go into DIR-2, DIR-8 and MBP-1.</p>}</Box></>}
      <Refused e={save.error as Error | null} />
      {can && <div className="sticky bottom-0 flex items-center justify-between gap-3 border-t border-border bg-background py-3"><Button type="button" variant="danger" onClick={() => { del.reset(); setDrop(true) }}>Delete</Button><div className="flex items-center gap-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div></div>}
    </fieldset><div className="space-y-4"><Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box><Kept d={d} url={url} only={['dir2', 'dir8', 'mbp1']} /></div></div>
    {who && <PersonForm cid={d.client} person={d.people.find((p) => p.id === who.id)} close={() => setWho(null)} saved={(id) => who.side && set({ [who.side]: id })} />}
    {drop && <Dialog title="Delete this appointment?" close={() => setDrop(false)}><p className="text-sm">What was typed is deleted for good, and it leaves the agenda of its meetings.</p><Refused e={del.error as Error | null} /><div className="mt-4 flex justify-end"><Button variant="danger" disabled={del.isPending} onClick={() => del.mutate()}>Delete</Button></div></Dialog>}
  </div>
}

function Kept({ d, url, only }: { d: Appointment; url: string; only?: string[] }) {
  const rows = d.kept.filter((k) => !only || only.includes(k.key))
  return rows.length ? <Box tight title="Signed papers"><ul className="divide-y divide-border text-sm">{rows.map((k) => <li key={k.key} className="px-4 py-2.5"><div className="flex items-center justify-between gap-3"><span className="font-medium">{k.name}</span>{d.can.prepare && <AddPaper url={`${url}/files/${k.key}`} label="Add" />}</div><Papers files={k.files} canDrop={d.can.approve} /></li>)}</ul></Box> : null
}

function Meeting({ part, d, url }: { part: Part; d: Appointment; url: string }) {
  const fresh = useFresh()
  const m = d[part], board = part === 'board', mark = d.marks[part]
  const calls = board && d.main === 'general'
  const [pick, setPick] = useState('')
  const [on, setOn] = useState('')
  const [passed, setPassed] = useState(m?.result !== 'lost')
  const [sure, setSure] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const put = useMutation({ mutationFn: () => api(`${url}/${part}/meeting`, { body: pick && pick !== 'new' ? { meeting: Number(pick) } : { on } }), onSuccess: fresh })
  const off = useMutation({ mutationFn: () => api(`${url}/${part}/meeting`, { method: 'DELETE' }), onSuccess: async () => { setPick(''); await fresh() } })
  const decide = useMutation({ mutationFn: () => api(`${url}/${part}/decide`, { body: { really: sure, passed } }), onSuccess: fresh })
  const undo = useMutation({ mutationFn: () => api(`${url}/${part}/undo`, { body: { reason } }), onSuccess: async () => { setReason(null); setSure(false); await fresh() } })
  const words = m?.told ?? d.words[part]!
  const by = board ? 'Board' : 'members'
  const text = (x: string) => <div className="space-y-2.5 text-justify text-sm leading-relaxed">{x.split('\n').map((y, i) => <p key={i}><Say text={y} /></p>)}</div>
  const edit = m && !m.held && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>
  return <div className="grid items-start gap-4 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {calls && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">The members appoint this Director. The Board only calls their meeting, so this is not needed when the appointment is an item of the AGM.</p>}
    <Box title={m ? `${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}${m.no ? `, No. ${m.no}` : ''}` : board ? 'Which Board meeting?' : 'Which meeting of the members?'} side={m?.held && <Badge tone="info">Held</Badge>}>{m ? <div className="space-y-3 text-sm">
      <p>{m.ready ? `Notice ${m.notice_on ? `sent on ${dmy(m.notice_on)}` : 'date not typed'}. ${m.came[0]} of ${m.came[1]} ${board ? 'Directors' : 'members'} marked as present.` : 'Open the meeting to type its time, the chair, the notice date and who was present.'}</p>{m.extra.length > 0 && <p className="text-muted-foreground">Also on the agenda: {m.extra.join(', ')}</p>}<div className="flex flex-wrap gap-2"><Link to={`/roc/compliances/meeting/${m.id}`}><Button type="button" size="sm" variant={m.ready ? 'outline' : 'default'}>Open the meeting</Button></Link>{d.can.prepare && !mark && !m.held && <Button size="sm" variant="outline" disabled={off.isPending} onClick={() => off.mutate()}>Take it off this agenda</Button>}</div><Refused e={off.error as Error | null} /></div>
      : d.can.prepare ? <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); put.mutate() }}><Field label="Meeting"><Select required className="w-72" value={pick} onChange={(e) => setPick(e.target.value)}><option value="">Choose</option><option value="new">{board ? 'A new Board meeting' : 'A separate meeting, EGM'}</option>{d.meetings[part].map((x) => <option key={x.id} value={x.id}>{dmy(x.on)}{x.no ? `, ${board ? 'No. ' : ''}${x.no}` : ''}{x.held ? ', held' : ''}</option>)}</Select></Field>{pick === 'new' && <Field label="Date of the meeting"><Input required type="date" value={on} onChange={(e) => setOn(e.target.value)} /></Field>}<Button disabled={put.isPending}>Put it on the agenda</Button><Refused e={put.error as Error | null} /></form> : <p className="text-sm text-muted-foreground">Not on the agenda of a meeting yet.</p>}</Box>
    <Box title={board ? 'Resolution' : d.asks === 'special' ? 'Special resolution' : 'Ordinary resolution'} side={edit}>{text(words.resolution)}</Box>
    {!board && <Box title="Explanatory statement" side={edit}>{text(words.note)}</Box>}
    {board && <Box title="For the minutes">{text(words.minutes)}</Box>}
  </div><div className="space-y-4">
    {!calls && <Box title={board ? 'Decision of the Board' : 'Decision of the members'}>{mark ? <div className="space-y-3 text-sm"><p>{mark === 'lost' ? 'Not passed. Nothing is entered in the register.' : board || d.main === 'general' || d.seat.how === 'additional' ? 'Passed, and entered in the register of Directors.' : 'Passed.'}</p>{d.can.approve && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => { undo.reset(); setReason('') }}>It was recorded by mistake</button>}</div>
      : !m ? <p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first.</p> : m.on > today() ? <p className="text-sm text-muted-foreground">The day of the meeting is still to come. Record the decision after it.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
      : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); decide.mutate() }}>{([[true, 'Appointed'], [false, 'Not appointed']] as const).map(([v, l]) => <label key={l} className="flex items-center gap-2"><input type="radio" name="passed" checked={passed === v} onChange={() => setPassed(v)} /> {l}</label>)}
        <label className="flex items-start gap-2 border-t border-border pt-3"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The {by} really decided this at the meeting of {dmy(m.on)}.</span></label><Button disabled={decide.isPending}>{decide.isPending ? 'Saving…' : !passed ? 'Record' : board || d.main === 'general' || d.seat.how === 'additional' ? 'Record, and enter in the register' : 'Record'}</Button>{!m.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}<Refused e={decide.error as Error | null} /></form>}</Box>}
    {m && <Box tight title="Papers of the meeting"><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extract d={d} m={m} /></Box>}
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
    {reason !== null && <Dialog title="Recorded by mistake" close={() => setReason(null)}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); undo.mutate() }}><p>{mark === 'passed' ? 'The entry in the register is cancelled, and stays there with the reason.' : 'The decision is taken back.'} The meeting stays as held. To change the details, undo the meeting on its own page too.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={undo.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={undo.isPending}>Undo</Button></div></form></Dialog>}
  </div>
}

function Extract({ d, m }: { d: Appointment; m: SeatMeeting }) {
  const get = useSave()
  if (!m.held || m.item === null || m.result === 'lost') return null
  return <><div className="flex items-start justify-between gap-3 border-t border-border px-4 py-2.5 text-sm"><div><p className="font-medium">Extract of the resolution</p><p className="text-xs text-muted-foreground">Certified true copy, dated today</p></div><div className="flex shrink-0 gap-1.5">{(['docx', 'pdf'] as const).map((k) => <Button key={k} size="sm" variant="outline" disabled={get.isPending} aria-label={`Extract, ${k === 'pdf' ? 'PDF' : 'Word'}`} onClick={() => get.mutate({ url: `/api/roc/meetings/${m.id}/extract.${k}?items=${m.item}&on=${today()}${d.seat.by && d.directors.includes(d.seat.by) ? `&by=${d.seat.by}` : ''}`, name: `Extract ${m.on} ${d.name}.${k}` })}><Download className="h-3.5 w-3.5" /> {k === 'pdf' ? 'PDF' : 'Word'}</Button>)}</div></div><Refused e={get.error as Error | null} /></>
}

function Documents({ d, url }: { d: Appointment; url: string }) {
  const meet = (m: SeatMeeting | null) => m && <Box tight title={`${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}`}><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extract d={d} m={m} /></Box>
  return <div className="grid items-start gap-4 lg:grid-cols-2"><div className="space-y-4">{[...new Set(d.papers.map((p) => p.group))].map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}<Kept d={d} url={url} /></div>
    <div className="space-y-4">{meet(d.board)}{meet(d.general)}{!d.board && !d.general && <Box title="Meetings"><p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first. Then its notice, minutes and extract come here.</p></Box>}</div></div>
}

function Forms({ d, url }: { d: Appointment; url: string }) {
  const get = useSave()
  const [copied, setCopied] = useState('')
  const copy = async (k: string, v: string) => { try { await navigator.clipboard.writeText(v); setCopied(k) } catch { setCopied('') } }
  return <div className="space-y-5"><div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">Copy these into the form on the MCA site. The app does not file, sign or pay.</p><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/dir12.xlsx`, name: `DIR-12 ${d.name}.xlsx` })}><Download className="h-3.5 w-3.5" /> Excel</Button></div><Refused e={get.error as Error | null} />
    {d.forms.map((f) => <div key={f.part} className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><Box tight title={f.title}><div className="overflow-x-auto"><table className="w-full text-sm"><tbody className="divide-y divide-border">{f.rows.map(([k, v]) => <tr key={k}><td className="px-4 py-2 text-muted-foreground">{k}</td><td className="py-2 font-medium"><Say text={v} /></td><td className="px-4 py-2 text-right"><Button size="sm" variant="outline" aria-label={`Copy ${k}`} onClick={() => copy(f.part + k, v)}>{copied === f.part + k ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}</Button></td></tr>)}</tbody></table></div></Box><FileIt d={d} f={f} /></div>)}
    <p className="text-xs text-muted-foreground">Keep ready as PDF: {d.new ? 'DIR-2 with proof of identity and address, DIR-8, MBP-1, ' : ''}the certified copy of the resolution, and the letter of appointment. The names in the MCA form may differ a little.</p></div>
}

function FileIt({ d, f }: { d: Appointment; f: Appointment['forms'][number] }) {
  const fresh = useFresh()
  const [srn, setSrn] = useState('')
  const [on, setOn] = useState(today())
  const mark = useMutation({ mutationFn: (undo: boolean) => (undo ? api(`/api/roc/clients/${d.client}/done/${f.key}`, { method: 'DELETE' }) : api(`/api/roc/clients/${d.client}/done`, { method: 'PUT', body: { key: f.key, on, srn } })), onSuccess: fresh })
  return <Box title="Filing">{!f.ready || !f.key ? <p className="text-sm text-muted-foreground">After the decision is recorded. The form is due within 30 days of the appointment.</p> : f.done ? <div className="space-y-2 text-sm"><p>Filed on {dmy(f.done.on)}, SRN {f.done.srn}.</p>{d.can.prepare && <button type="button" className="cursor-pointer text-primary hover:underline" disabled={mark.isPending} onClick={() => mark.mutate(true)}>Take this mark away</button>}<Refused e={mark.error as Error | null} /></div>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); mark.mutate(false) }}><p>Last date <b className={cn(f.by! < today() && 'text-danger')}>{dmy(f.by!)}</b></p>{d.can.prepare && <><Field label="SRN"><Input required maxLength={30} value={srn} onChange={(e) => setSrn(e.target.value)} /></Field><Field label="Filed on"><Input required type="date" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field><Button disabled={mark.isPending}>Mark as filed</Button></>}<Refused e={mark.error as Error | null} /></form>}</Box>
}
