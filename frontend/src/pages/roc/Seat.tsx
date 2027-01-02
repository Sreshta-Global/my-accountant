import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, Plus, X } from 'lucide-react'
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
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, EditLine, EditPassed, type Editing, Field, PersonForm, Remove, Tabs, gone, useEditing, useFresh, useSave, useSuper } from './shared'
import { Extract, FileIt, FormRows, Kept, MeetingBox, Paras, StepList } from './workParts'
import { Box, Checks, Docs } from './yearParts'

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
  const edit = useEditing()
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/appointments/${d.id}`, over = d.marks[d.main]
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Appointment of a Director" about={`${d.seat.who ? d.who : 'Not chosen yet'}, ${d.how}, ${d.name}`}>
        <Button variant="outline" onClick={() => nav('/roc/compliances?work=appoint')}><ArrowLeft className="h-4 w-4" /> All appointments</Button>
        <Badge tone={over === 'passed' ? 'high' : over ? 'low' : 'medium'}>{over === 'passed' ? `Appointed from ${dmy(d.since!)}` : over ? 'Not appointed' : 'Open'}</Badge>
        {d.locked && !edit.why && <EditPassed go={(why) => { edit.start(why); go('details') }} />}
        <Remove of={d.delete} what="this appointment" url={url} info={gone(d.delete)} after={() => nav('/roc/compliances?work=appoint', { replace: true })} />
        <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `Appointment of a Director ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
      </Head>
      <Tabs label="Parts of the appointment" tabs={shown} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
      <Refused e={get.error as Error | null} />
      <EditLine edit={edit} of={d.edited} stop={() => setDirty(false)} />
      {d.cancelled && !over && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">The appointment was recorded and then cancelled: {d.cancelled}</p>}
      {tab === 'steps' && <Steps d={d} go={go} />}
      {tab === 'details' && <Details key={`${d.locked} ${edit.round}`} edit={edit} d={d} url={url} setDirty={setDirty} />}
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
    <StepList steps={d.steps} go={go} />
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Box tight title={d.marks[d.main] === 'passed' ? 'Directors now' : 'Directors after this'}><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th>Director</th><th>Post</th><th>Since</th></tr></thead><tbody className="divide-y divide-border [&_td]:px-4 [&_td]:py-2">{d.directors_after.map((r) => <tr key={r.who + r.post} className={r.new ? 'font-medium' : ''}><td>{r.who}</td><td>{r.post}</td><td className="whitespace-nowrap">{r.since ? dmy(r.since) : ''}</td></tr>)}</tbody></table></div></Box>
      <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

function Details({ d, edit, url, setDirty }: { d: Appointment; edit: Editing; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const [f, setF] = useState<Seat>(d.seat)
  const [said, setSaid] = useState('')
  const [touched, setTouched] = useState(false)
  const [who, setWho] = useState<null | { side?: 'who' | 'place_of'; id?: number }>(null)
  const can = d.can.prepare && (!d.locked || !!edit.why), md = f.how === 'md' || f.how === 'wtd'
  const set = (x: Partial<Seat>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const save = useMutation({
    mutationFn: () => api(url, { method: 'PUT', body: { ...f, years: f.years || null, pay: String(f.pay ?? '').replace(/[,\s₹]/g, '') || null, edit_reason: edit.why } }),
    onSuccess: async () => { const r = await api<Appointment>(url); await fresh(); setF(r.seat); setTouched(false); setDirty(false); edit.end(); setSaid('Saved.') },
  })
  const text = (k: keyof Seat, label: string, more: { num?: boolean; place?: string; wide?: boolean; max?: number } = {}) => <Field label={label} wide={more.wide}><Input inputMode={more.num ? 'decimal' : undefined} maxLength={more.max ?? 200} placeholder={more.place} value={(f[k] as string | number | null) ?? ''} onChange={(e) => set({ [k]: e.target.value } as Partial<Seat>)} /></Field>
  const day = (k: keyof Seat, label: string, ahead = false) => <Field label={label}><Input type="date" max={ahead ? undefined : today()} value={(f[k] as string | null) ?? ''} onChange={(e) => set({ [k]: e.target.value || null } as Partial<Seat>)} /></Field>
  const pick = (k: keyof Seat, label: string, opts: [string, string][]) => <Field label={label}><Select value={(f[k] as string | null) ?? ''} onChange={(e) => set({ [k]: e.target.value || null } as Partial<Seat>)}><option value="">Choose</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
  const person = (side: 'who' | 'place_of', label: string) => <div><Field label={label}><Select value={f[side] ?? ''} onChange={(e) => (e.target.value === 'new' ? setWho({ side }) : set({ [side]: Number(e.target.value) || null }))}><option value="">Choose</option>{d.people.filter((p) => p.kind !== 'body').map((p) => <option key={p.id} value={p.id}>{p.name}{p.din ? `, DIN ${p.din}` : ''}</option>)}<option value="new">Add someone new…</option></Select></Field>{side === 'who' && f.who && can && <button type="button" className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setWho({ id: f.who! })}>DIN, PAN, address and other details</button>}</div>
  const firm = (i: number, x: Partial<Firm>) => set({ firms: f.firms.map((y, j) => (j === i ? { ...y, ...x } : y)) })
  return <div className="space-y-4"><Said text={said} />
    {d.locked && !edit.why && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">It is passed and recorded. Press Edit above to change it. The details of the person can still be changed under <Link className="text-primary hover:underline" to="/roc/record">Company record</Link>.</p>}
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
      {can && <div className="sticky bottom-0 flex items-center justify-end gap-3 border-t border-border bg-background py-3"><div className="flex items-center gap-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div></div>}
    </fieldset><div className="space-y-4"><Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box><Kept d={d} url={url} only={['dir2', 'dir8', 'mbp1']} /></div></div>
    {who && <PersonForm cid={d.client} person={d.people.find((p) => p.id === who.id)} close={() => setWho(null)} saved={(id) => who.side && set({ [who.side]: id })} />}
  </div>
}

function Meeting({ part, d, url }: { part: Part; d: Appointment; url: string }) {
  const fresh = useFresh()
  const m = d[part], board = part === 'board', mark = d.marks[part]
  const calls = board && d.main === 'general'
  const [passed, setPassed] = useState(m?.result !== 'lost')
  const [sure, setSure] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const decide = useMutation({ mutationFn: () => api(`${url}/${part}/decide`, { body: { really: sure, passed } }), onSuccess: fresh })
  const undo = useMutation({ mutationFn: () => api(`${url}/${part}/undo`, { body: { reason } }), onSuccess: async () => { setReason(null); setSure(false); await fresh() } })
  const boss = useSuper()
  const words = m?.told ?? d.words[part]!
  const by = board ? 'Board' : 'members'
  const edit = m && !m.held && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>
  return <div className="grid items-start gap-4 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {calls && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">The members appoint this Director. The Board only calls their meeting, so this is not needed when the appointment is an item of the AGM.</p>}
    <MeetingBox d={d} part={part} url={url} />
    <Box title={board ? 'Resolution' : d.asks === 'special' ? 'Special resolution' : 'Ordinary resolution'} side={edit}><Paras text={words.resolution} /></Box>
    {!board && <Box title="Explanatory statement" side={edit}><Paras text={words.note} /></Box>}
    {board && <Box title="For the minutes"><Paras text={words.minutes} /></Box>}
  </div><div className="space-y-4">
    {!calls && <Box title={board ? 'Decision of the Board' : 'Decision of the members'}>{mark ? <div className="space-y-3 text-sm"><p>{mark === 'lost' ? 'Not passed. Nothing is entered in the register.' : board || d.main === 'general' || d.seat.how === 'additional' ? 'Passed, and entered in the register of Directors.' : 'Passed.'}</p>{boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => { undo.reset(); setReason('') }}>It was recorded by mistake</button>}</div>
      : !m ? <p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first.</p> : m.on > today() ? <p className="text-sm text-muted-foreground">The day of the meeting is still to come. Record the decision after it.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
      : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); decide.mutate() }}>{([[true, 'Appointed'], [false, 'Not appointed']] as const).map(([v, l]) => <label key={l} className="flex items-center gap-2"><input type="radio" name="passed" checked={passed === v} onChange={() => setPassed(v)} /> {l}</label>)}
        <label className="flex items-start gap-2 border-t border-border pt-3"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The {by} really decided this at the meeting of {dmy(m.on)}.</span></label><Button disabled={decide.isPending}>{decide.isPending ? 'Saving…' : !passed ? 'Record' : board || d.main === 'general' || d.seat.how === 'additional' ? 'Record, and enter in the register' : 'Record'}</Button>{!m.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}<Refused e={decide.error as Error | null} /></form>}</Box>}
    {m && <Box tight title="Papers of the meeting"><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extract name={d.name} by={d.directors.includes(d.seat.by ?? 0) ? d.seat.by : null} m={m} /></Box>}
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
    {reason !== null && <Dialog title="Recorded by mistake" close={() => setReason(null)}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); undo.mutate() }}><p>{mark === 'passed' ? 'The entry in the register is cancelled, and stays there with the reason.' : 'The decision is taken back.'} The meeting stays as held. To change the details, undo the meeting on its own page too.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={undo.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={undo.isPending}>Undo</Button></div></form></Dialog>}
  </div>
}

function Documents({ d, url }: { d: Appointment; url: string }) {
  const meet = (m: SeatMeeting | null) => m && <Box tight title={`${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}`}><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extract name={d.name} by={d.directors.includes(d.seat.by ?? 0) ? d.seat.by : null} m={m} /></Box>
  return <div className="grid items-start gap-4 lg:grid-cols-2"><div className="space-y-4">{[...new Set(d.papers.map((p) => p.group))].map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}<Kept d={d} url={url} /></div>
    <div className="space-y-4">{meet(d.board)}{meet(d.general)}{!d.board && !d.general && <Box title="Meetings"><p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first. Then its notice, minutes and extract come here.</p></Box>}</div></div>
}

function Forms({ d, url }: { d: Appointment; url: string }) {
  const get = useSave()
  return <div className="space-y-5"><div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">Copy these into the form on the MCA site. The app does not file, sign or pay.</p><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/dir12.xlsx`, name: `DIR-12 ${d.name}.xlsx` })}><Download className="h-3.5 w-3.5" /> Excel</Button></div><Refused e={get.error as Error | null} />
    {d.forms.map((f) => <div key={f.part} className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><FormRows title={f.title} rows={f.rows} /><FileIt d={d} f={f} wait="After the decision is recorded. The form is due within 30 days of the appointment." /></div>)}
    <p className="text-xs text-muted-foreground">Keep ready as PDF: {d.new ? 'DIR-2 with proof of identity and address, DIR-8, MBP-1, ' : ''}the certified copy of the resolution, and the letter of appointment. The names in the MCA form may differ a little.</p></div>
}

