import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Leave, Leaving } from '@/lib/rocLeave'
import type { Part, SeatMeeting } from '@/lib/rocSeat'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, EditLine, EditPassed, type Editing, Field, PersonForm, Remove, Tabs, gone, useEditing, useFresh, useSave, useSuper } from './shared'
import { Extract, FileIt, FormRows, Kept, MeetingBox, Paras, StepList } from './workParts'
import { Box, Checks, Docs } from './yearParts'

type Tab = 'steps' | 'details' | 'board' | 'members' | 'documents' | 'form'
const LIST = '/roc/compliances?work=leave'

export function RocLeavePage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<Leaving>({ queryKey: ['roc-leaving', id], queryFn: () => api(`/api/roc/leavings/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the company, and choosing another one there leaves this page
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav(LIST)
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="A Director leaves" /><Refused e={error as Error | null} /></div>
  return <Loaded key={d.id} d={d} />
}

function Loaded({ d }: { d: Leaving }) {
  const nav = useNavigate()
  const get = useSave()
  const [q, setQ] = useSearchParams()
  const tabs: [Tab, string][] = [['steps', 'Steps'], ['details', 'Details'], ['board', 'Board meeting'], ...(d.asks ? [['members', 'Members’ meeting'] as [Tab, string]] : []), ['documents', 'Documents'], ['form', d.forms.length > 1 ? 'Forms DIR-12 and DIR-11' : 'Form DIR-12']]
  const tab: Tab = tabs.find(([k]) => k === q.get('tab'))?.[0] ?? 'steps'
  const [dirty, setDirty] = useState(false)
  const [leave, setLeave] = useState<Tab | null>(null)
  const edit = useEditing()
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t === 'general' ? 'members' : t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/leavings/${d.id}`, lost = d.marks[d.main] === 'lost'
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title="A Director leaves" about={`${d.seat.who ? d.who : 'Not chosen yet'}, ${d.how}, ${d.name}`}>
      <Button variant="outline" onClick={() => nav(LIST)}><ArrowLeft className="h-4 w-4" /> All who leave</Button>
      <Badge tone={d.marks.entry ? 'high' : lost ? 'low' : 'medium'}>{d.marks.entry ? `${d.seat.how === 'post' ? 'Post ended on' : 'Left on'} ${dmy(d.last!)}` : lost ? 'Stays' : 'Open'}</Badge>
      {d.locked && !edit.why && <EditPassed go={(why) => { edit.start(why); go('details') }} />}
      <Remove of={d.delete} what="this" url={url} info={gone(d.delete)} after={() => nav(LIST, { replace: true })} />
      <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `A Director leaves ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
    </Head>
    <Tabs label="Parts of the work" tabs={tabs} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
    <Refused e={get.error as Error | null} />
    <EditLine edit={edit} of={d.edited} stop={() => setDirty(false)} />
    {d.cancelled && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">It was recorded and then cancelled: {d.cancelled}</p>}
    {d.few && !d.marks.entry && <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"><p>Fewer than 2 Directors would remain. A private company needs 2, so appoint another one before the last day.</p><Link to="/roc/compliances?work=appoint"><Button type="button" size="sm" variant="outline">Appointment of directors</Button></Link></div>}
    {tab === 'steps' && <Steps d={d} go={go} />}
    {tab === 'details' && <Details key={`${d.locked} ${edit.round}`} edit={edit} d={d} url={url} setDirty={setDirty} />}
    {tab === 'board' && <Meeting key="board" part="board" d={d} url={url} />}
    {tab === 'members' && <Meeting key="general" part="general" d={d} url={url} />}
    {tab === 'documents' && <Documents d={d} url={url} />}
    {tab === 'form' && <Forms d={d} url={url} />}
    {leave && <Dialog title="Leave without saving?" close={() => setLeave(null)}><p className="text-sm">What you typed here is not saved yet.</p><div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setLeave(null)}>Stay here</Button><Button variant="danger" onClick={() => go(leave)}>Leave</Button></div></Dialog>}
  </div>
}

function Steps({ d, go }: { d: Leaving; go: (t: string) => void }) {
  const last = d.last ? `Until ${dmy(d.last)}` : 'Leaves'
  return <div className="space-y-4">
    <StepList steps={d.steps} go={go} />
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2">
      <Box tight title="Directors before and after"><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th>Director</th><th>Post</th><th>Since</th><th>After</th></tr></thead><tbody className="divide-y divide-border [&_td]:px-4 [&_td]:py-2">{d.directors.map((r) => <tr key={r.who + r.post} className={r.leaves ? 'font-medium' : ''}><td>{r.who}</td><td>{r.post}</td><td className="whitespace-nowrap">{r.since ? dmy(r.since) : ''}</td><td><Badge tone={r.leaves ? 'medium' : 'high'} className="whitespace-nowrap">{!r.leaves ? 'Stays' : d.seat.how === 'post' ? 'Director' : last}</Badge></td></tr>)}</tbody></table></div></Box>
      <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

function Details({ d, edit, url, setDirty }: { d: Leaving; edit: Editing; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const [f, setF] = useState<Leave>(d.seat)
  const [said, setSaid] = useState('')
  const [touched, setTouched] = useState(false)
  const [who, setWho] = useState<number | null>(null)
  const can = d.can.prepare && (!d.locked || !!edit.why), how = f.how
  const set = (x: Partial<Leave>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const save = useMutation({ mutationFn: () => api(url, { method: 'PUT', body: { ...f, edit_reason: edit.why } }), onSuccess: async () => { const r = await api<Leaving>(url); await fresh(); setF(r.seat); setTouched(false); setDirty(false); edit.end(); setSaid('Saved.') } })
  const text = (k: 'article' | 'named_by' | 'guarantee' | 'loan', label: string, place: string, max = 300) => <Field label={label}><Input maxLength={max} placeholder={place} value={f[k]} onChange={(e) => set({ [k]: e.target.value })} /></Field>
  const day = (k: 'letter_on' | 'received_on' | 'ends' | 'copy_on' | 'since', label: string, ahead = false) => <Field label={label}><Input type="date" max={ahead ? undefined : today()} value={f[k] ?? ''} onChange={(e) => set({ [k]: e.target.value || null })} /></Field>
  const pick = (k: 'reply' | 'ground' | 'bank' | 'portals', label: string, opts: [string, string][]) => <Field label={label}><Select value={f[k] ?? ''} onChange={(e) => set({ [k]: e.target.value || null })}><option value="">Choose</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
  const person = (k: 'who' | 'by' | 'member', label: string, ids: number[]) => <Field label={label}><Select value={f[k] ?? ''} onChange={(e) => set({ [k]: Number(e.target.value) || null })}><option value="">Choose</option>{[...new Set([...ids, ...(f[k] ? [f[k]!] : [])])].map((i) => <option key={i} value={i}>{d.people.find((p) => p.id === i)?.name}</option>)}</Select></Field>
  const letter = ['resign', 'post', 'nominee', 'removal'].includes(how)
  const last = { resign: 'Last day in the letter', death: 'Date of death', additional: 'Date of the AGM', post: 'Last day in the post' }[how] ?? 'The office ended on'
  return <div className="space-y-4"><Said text={said} />
    {d.locked && !edit.why && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">It is passed and recorded. Press Edit above to change it. What is open with the Director can still be marked below.</p>}
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4"><fieldset disabled={!can} className="min-w-0 space-y-4">
      <Box title="Who leaves, and why"><div className="grid gap-3 sm:grid-cols-3">
        <div>{person('who', 'Director', d.sitting)}{f.who && can && <button type="button" className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setWho(f.who)}>DIN, address and other details</button>}</div>
        <div className="sm:col-span-2"><Field label="Why"><Select value={how} onChange={(e) => set({ how: e.target.value })}>{Object.entries(d.kinds).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field></div>
        {letter && <>{day('letter_on', how === 'removal' ? 'Special notice dated' : 'Letter dated')}{day('received_on', 'Received by the Company on')}</>}
        {how === 'removal' && <>{day('copy_on', 'Copy sent to the Director on')}{person('member', 'Notice given by', d.holders)}{pick('reply', 'Reply of the Director', [['no', 'Not received'], ['yes', 'Received']])}</>}
        {how === 'nominee' && text('named_by', 'Taken back by', 'Lender or investor', 200)}
        {how === 'absent' && day('since', 'Absent from')}
        {how === 'rotation' && text('article', 'Article on retirement by turn', 'article 20', 100)}
        {d.kinds[how] && !['removal', 'rotation'].includes(how) && day('ends', last, letter)}
        {how === 'disqualified' && <div className="sm:col-span-2">{pick('ground', 'Ground, section 167(1)', Object.entries(d.grounds).map(([k, l]) => [k, `(${k}) ${l}`]))}</div>}
        {person('by', 'Letters and form signed by', d.sitting.filter((i) => i !== f.who || how === 'post'))}
        {!['death', 'rotation', 'additional', 'absent'].includes(how) && <div className="sm:col-span-3"><Field label={how === 'disqualified' ? 'The facts' : how === 'removal' ? 'Reason in the notice' : 'Reason in the letter'}><textarea rows={2} maxLength={2000} className={AREA} value={f.reason} onChange={(e) => set({ reason: e.target.value })} /></Field></div>}</div></Box>
      {how !== 'post' && <Box title="To settle"><div className="grid gap-3 sm:grid-cols-2">{pick('bank', 'Signs at the bank?', [['yes', 'Yes'], ['no', 'No']])}{pick('portals', 'Signs on GST, income tax or other portals?', [['yes', 'Yes'], ['no', 'No']])}{text('guarantee', 'Personal guarantees for the Company', 'None, or the bank and amount')}{text('loan', 'Loans and money due, to or from', 'None, or the amount')}</div><p className="mt-3 text-xs text-muted-foreground">If the Director signs at the bank or on a portal, a resolution to end that goes on the agenda too.</p></Box>}
      <Refused e={save.error as Error | null} />
      {can && <div className="sticky bottom-0 z-10 flex items-center justify-end gap-3 border-t border-border bg-background py-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}
    </fieldset>{d.seat.how !== 'post' && <Settle d={d} url={url} />}</div>
    <div className="space-y-4"><Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box><Kept d={d} url={url} /></div></div>
    {who && <PersonForm cid={d.client} person={d.people.find((p) => p.id === who)} close={() => setWho(null)} />}
  </div>
}

function Settle({ d, url }: { d: Leaving; url: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const put = useMutation({ mutationFn: (done: string[]) => api(`${url}/settle`, { method: 'PUT', body: { done } }), onSuccess: fresh })
  const rows = d.settle.filter((x) => x.open || x.done)
  const done = d.settle.filter((x) => x.done).map((x) => x.key)
  return rows.length ? <Box title="Done with the Director">{<div className="space-y-2 text-sm">{rows.map((x) => <label key={x.key} className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" disabled={!d.can.prepare || put.isPending || (x.done && d.delete.done && !boss)} checked={x.done} onChange={(e) => put.mutate(e.target.checked ? [...done, x.key] : done.filter((y) => y !== x.key))} /><span>{x.name}</span></label>)}<p className="text-xs text-muted-foreground">Tick each one when it is changed, given back or paid.</p><Refused e={put.error as Error | null} /></div>}</Box> : null
}

function Meeting({ part, d, url }: { part: Part; d: Leaving; url: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const m = d[part], board = part === 'board', mark = d.marks[part], removal = d.seat.how === 'removal' && !board
  const calls = board && d.main === 'general', words = m?.told ?? d.words[part]!
  const [passed, setPassed] = useState(m?.result !== 'lost')
  const [sure, setSure] = useState(false)
  const [heard, setHeard] = useState(false)
  const [against, setAgainst] = useState<number[]>([])
  const [undo, setUndo] = useState<null | 'board' | 'general' | 'entry'>(null)
  const decide = useMutation({ mutationFn: () => api(`${url}/${part}/decide`, { body: { really: sure, passed, heard, against } }), onSuccess: fresh })
  const yes = d.voters.filter((v) => !against.includes(v.id)), no = d.voters.filter((v) => against.includes(v.id)), sum = (x: typeof yes) => x.reduce((a, v) => a + v.shares, 0)
  const edit = m && !m.held && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>
  const wrong = (p: 'board' | 'general' | 'entry') => boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => setUndo(p)}>It was recorded by mistake</button>
  const [a, b] = board ? [d.seat.how === 'post' ? 'The Board agreed' : 'The Board noted it', d.seat.how === 'post' ? 'The Board did not agree' : ''] : removal ? ['Removed', 'Not removed'] : ['Left, and the place is not filled', 'Stays as Director']
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {calls && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">{d.seat.how === 'removal' ? 'Only the members can remove a Director. The Board notes the special notice and calls their meeting.' : 'The Director retires at the AGM. The Board calls it. This is not needed here when the AGM is already called in the annual filing.'}</p>}
    {board && d.free && !d.marks.entry && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">The Board only notes it. The office ends on {d.last ? dmy(d.last) : 'the last day'}, even if the Board meets later. The app keeps both dates as they really are.</p>}
    <MeetingBox d={d} part={part} url={url} />
    <Box title={board ? 'Resolution' : 'Ordinary resolution'} side={edit}><Paras text={words.resolution} /></Box>
    {!board && <Box title="Explanatory statement" side={edit}><Paras text={words.note} /></Box>}
    {removal && m && !mark && d.voters.length > 0 && <Box tight title="Votes"><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th>Member present</th><th className="text-right">Shares</th><th>Vote</th></tr></thead><tbody className="divide-y divide-border [&_td]:px-4 [&_td]:py-2">{d.voters.map((v) => <tr key={v.id}><td>{v.name}</td><td className="text-right tabular-nums">{inr(v.shares)}</td><td><Select aria-label={`Vote of ${v.name}`} className="w-32" value={against.includes(v.id) ? 'no' : 'yes'} onChange={(e) => setAgainst(e.target.value === 'no' ? [...against, v.id] : against.filter((i) => i !== v.id))}><option value="yes">For</option><option value="no">Against</option></Select></td></tr>)}</tbody></table></div><p className="border-t border-border px-4 py-2.5 text-sm">For: {yes.length} members, {inr(sum(yes))} shares. Against: {no.length}, {inr(sum(no))} shares.</p></Box>}
    {board && <Box title="For the minutes"><Paras text={words.minutes} /></Box>}
  </div><div className="space-y-4">
    {!calls && <Box title={board ? (d.seat.how === 'post' ? 'Decision of the Board' : 'Was it noted?') : 'Decision of the members'}>{mark ? <div className="space-y-3 text-sm"><p>{mark === 'lost' ? `${b}. Nothing is entered in the register.` : `${a}.`}</p>{wrong(part)}</div>
      : !m ? <p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first.</p> : m.on > today() ? <p className="text-sm text-muted-foreground">The day of the meeting is still to come. Record it after that day.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
      : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); decide.mutate() }}>{b && ([[true, a], [false, b]] as const).map(([v, l]) => <label key={l} className="flex items-center gap-2"><input type="radio" name="passed" checked={passed === v} onChange={() => setPassed(v)} /> {l}</label>)}
        {removal && <label className="flex items-start gap-2"><input type="checkbox" required className="mt-0.5" checked={heard} onChange={(e) => setHeard(e.target.checked)} /><span>The Director was given the chance to be heard.</span></label>}
        <label className="flex items-start gap-2 border-t border-border pt-3"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The {board ? 'Board' : 'members'} really {board && d.seat.how !== 'post' ? 'noted' : 'decided'} this at the meeting of {dmy(m.on)}.</span></label><Button disabled={decide.isPending}>{decide.isPending ? 'Saving…' : passed && !d.marks.entry && (!d.free || (d.last && d.last <= today())) ? 'Record, and enter in the register' : 'Record'}</Button>{!m.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}<Refused e={decide.error as Error | null} /></form>}</Box>}
    {!calls && (d.free || d.marks.entry) && <Entry d={d} url={url} wrong={d.free ? wrong('entry') : null} />}
    {m && <Box tight title="Papers of the meeting"><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extracts d={d} m={m} /></Box>}
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
    {undo && <Undo url={`${url}/${undo}/undo`} entry={undo === 'entry' || !d.free} close={() => setUndo(null)} done={async () => { setUndo(null); setSure(false); await fresh() }} />}
  </div>
}

function Undo({ url, entry, close, done }: { url: string; entry: boolean; close: () => void; done: () => void }) {
  const [reason, setReason] = useState('')
  const go = useMutation({ mutationFn: () => api(url, { body: { reason } }), onSuccess: done })
  return <Dialog title="Recorded by mistake" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p>{entry ? 'The entry in the register is cancelled, and stays there with the reason. The Director is shown as a Director again.' : 'The decision is taken back. The entry in the register stays.'} A meeting already held stays as held.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={go.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={go.isPending}>Undo</Button></div></form></Dialog>
}

function Entry({ d, url, wrong }: { d: Leaving; url: string; wrong: React.ReactNode }) {
  const fresh = useFresh()
  const [sure, setSure] = useState(false)
  const go = useMutation({ mutationFn: () => api(`${url}/enter`, { body: { really: sure } }), onSuccess: async () => { setSure(false); await fresh() } })
  return <Box title="Register of Directors">{d.marks.entry ? <div className="space-y-3 text-sm"><p>{d.seat.how === 'post' ? 'The change of post is' : 'The last day is'} entered: {dmy(d.last!)}.</p>{wrong}</div>
    : d.lacks.length ? <p className="text-sm text-muted-foreground">Fill in the details first.</p> : d.last! > today() ? <p className="text-sm text-muted-foreground">The last day is {dmy(d.last!)}. Enter it on that day or later.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission enters it.</p>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p className="text-muted-foreground">You can enter the last day now, without waiting for the Board, so that Form DIR-12 is not late.</p><label className="flex items-start gap-2"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The office really ended on {dmy(d.last!)}.</span></label><Button variant="outline" disabled={go.isPending}>Enter in the register</Button><Refused e={go.error as Error | null} /></form>}</Box>
}

const Extracts = ({ d, m }: { d: Leaving; m: SeatMeeting }) => <Extract name={d.name} by={d.sitting.includes(d.seat.by ?? 0) ? d.seat.by : null} m={m} />

function Documents({ d, url }: { d: Leaving; url: string }) {
  const meet = (m: SeatMeeting | null) => m && <Box tight title={`${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}`}><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extracts d={d} m={m} /></Box>
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><div className="space-y-4">{[...new Set(d.papers.map((p) => p.group))].map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}</div>
    <div className="space-y-4">{meet(d.board)}{meet(d.general)}{!d.board && !d.general && <Box title="Meetings"><p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first. Then its notice, minutes and extract come here.</p></Box>}<Kept d={d} url={url} /></div></div>
}

function Forms({ d, url }: { d: Leaving; url: string }) {
  const get = useSave()
  return <div className="space-y-5"><div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">Copy these into the form on the MCA site. The app does not file, sign or pay.</p><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/dir12.xlsx`, name: `DIR-12 ${d.name}.xlsx` })}><Download className="h-3.5 w-3.5" /> Excel</Button></div><Refused e={get.error as Error | null} />
    {d.forms.map((f) => <div key={f.part} className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><FormRows title={f.title} rows={f.rows} /><div className="space-y-4">
      {f.part === 'entry' ? <FileIt d={d} f={f} wait={d.seat.how === 'resign' ? 'After the last day is entered in the register. The form is due within 30 days of the day the letter was received.' : 'After the last day is entered in the register. The form is due within 30 days.'} /> : <Box title="A choice of the Director"><div className="space-y-2 text-sm"><p>The Director who resigned may file it, with their own digital signature. The Company does not.</p>{f.by && <p>Last date <b>{dmy(f.by)}</b></p>}</div></Box>}
      <Box title="Keep ready as PDF"><ul className="list-disc space-y-1 pl-4 text-sm">{f.need.map((x) => <li key={x}>{x}</li>)}</ul></Box></div></div>)}
    <Box title="For the Board’s Report"><p className="text-justify text-sm">{d.report}</p><p className="mt-2 text-xs text-muted-foreground">The app adds the change of Directors to the report of the year by itself. Use this line if you want to give thanks too.</p></Box></div>
}
