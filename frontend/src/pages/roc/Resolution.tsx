import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, Plus, Trash2, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Ask, Circ, Holder, How, Own, Pass, Res, Vote } from '@/lib/rocPass'
import type { Part } from '@/lib/rocSeat'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, EditLine, EditPassed, type Editing, Field, Remove, Tabs, gone, useEditing, useFresh, useSave, useSuper } from './shared'
import { FileIt, FormRows, Kept, MeetingBox, Paras, StepList } from './workParts'
import { Box, Checks, Docs } from './yearParts'

type Tab = 'details' | 'board' | 'members' | 'own' | 'documents' | 'after'
const LIST = '/roc/resolutions'

export function RocResolutionPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<Pass>({ queryKey: ['roc-resolution', id], queryFn: () => api(`/api/roc/resolutions/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the company, and choosing another one there leaves this page
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav(LIST)
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Resolution" /><Refused e={error as Error | null} /></div>
  return <Loaded key={d.id} d={d} />
}

function Loaded({ d }: { d: Pass }) {
  const nav = useNavigate()
  const get = useSave()
  const [q, setQ] = useSearchParams()
  const round = d.res.how === 'circulation'
  const tabs: [Tab, string][] = [['details', 'Resolution'], ...(d.main === 'own' ? [['own', round ? 'Circulation' : d.res.how === 'meeting' ? 'Their meeting' : 'Consents'] as [Tab, string]] : [['board', 'Board meeting'] as [Tab, string], ...(d.main === 'general' ? [['members', 'Members’ meeting'] as [Tab, string]] : [])]), ['documents', 'Documents'], ['after', 'Steps and after it']]
  const tab: Tab = tabs.find(([k]) => k === q.get('tab'))?.[0] ?? 'details'
  const [dirty, setDirty] = useState(false)
  const [leave, setLeave] = useState<Tab | null>(null)
  const edit = useEditing()
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/resolutions/${d.id}`, mark = d.marks[d.main]
  const by = `${d.asks === 'special' ? 'Special resolution of the members' : d.asks ? 'Ordinary resolution of the members' : d.res.who === 'board' ? 'Board resolution' : d.who}, ${d.name}`
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title={d.own_words && !d.res.title ? 'A resolution in your own words' : d.title} about={by}>
      <Button variant="outline" onClick={() => nav(LIST)}><ArrowLeft className="h-4 w-4" /> All resolutions</Button>
      <Badge tone={mark === 'passed' ? 'high' : mark ? 'low' : 'medium'}>{mark === 'passed' ? `Passed on ${dmy(d.begins!)}` : mark ? 'Not passed' : 'Not passed yet'}</Badge>
      {d.locked && !edit.why && <EditPassed go={(why) => { edit.start(why); go(tab === 'own' ? 'own' : 'details') }} />}
      <Remove of={d.delete} what="this resolution" url={url} info={gone(d.delete)} after={() => nav(LIST, { replace: true })} />
      <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `Resolution ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
    </Head>
    <Tabs label="Parts of the work" tabs={tabs} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
    <Refused e={get.error as Error | null} />
    <EditLine edit={edit} of={d.edited} stop={() => setDirty(false)} />
    {d.cancelled && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">It was recorded and then cancelled: {d.cancelled}</p>}
    {tab === 'details' && <Details key={`${d.locked} ${edit.round}`} edit={edit} d={d} url={url} setDirty={setDirty} go={go} next={tabs[1][0]} />}
    {tab === 'board' && <Meeting key="board" part="board" d={d} url={url} />}
    {tab === 'members' && <Meeting key="general" part="general" d={d} url={url} />}
    {tab === 'own' && (round ? <Round key={edit.round} edit={edit} d={d} url={url} setDirty={setDirty} /> : <Theirs key={edit.round} edit={edit} d={d} url={url} setDirty={setDirty} />)}
    {tab === 'documents' && <Documents d={d} url={url} />}
    {tab === 'after' && <After d={d} url={url} go={go} />}
    {leave && <Dialog title="Leave without saving?" close={() => setLeave(null)}><p className="text-sm">What you typed here is not saved yet.</p><div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setLeave(null)}>Stay here</Button><Button variant="danger" onClick={() => go(leave)}>Leave</Button></div></Dialog>}
  </div>
}

const WAY: Record<string, [string, string]> = {
  'board:meeting': ['At a Board meeting', ''], 'board:circulation': ['By circulation, without a meeting', 'Every Director gets the draft and replies within 7 days'], 'preference:meeting': ['At their own meeting, by special resolution', ''], 'preference:consent': ['In writing, holders of three fourths of these shares', ''],
  'creditors:meeting': ['At a meeting of the creditors', ''], 'creditors:consent': ['In writing, each creditor signs', ''], 'debenture:meeting': ['At a meeting of the holders', ''], 'debenture:consent': ['In writing, each holder signs', ''],
}

function Details({ d, edit, url, setDirty, go, next }: { d: Pass; edit: Editing; url: string; setDirty: (v: boolean) => void; go: (t: string) => void; next: Tab }) {
  const fresh = useFresh()
  const [f, setF] = useState<Res>(edit.why && d.drift ? { ...d.res, text: d.text, title: d.title } : d.res) // the minutes may have words of their own
  const [said, setSaid] = useState('')
  const [touched, setTouched] = useState(false)
  const [own, setOwn] = useState((d.mine || (!!edit.why && d.drift)) && !d.own_words)
  const [live, setLive] = useState<{ text: string; title: string; standard: string; left: string[] } | null>(null)
  const sent = d.res.how === 'circulation' && !!d.circ.sent_on, can = d.can.prepare && (d.locked ? !!edit.why : !sent)
  const set = (x: Partial<Res>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const val = (k: string, v: string | number[]) => set({ values: { ...f.values, [k]: v } })
  useEffect(() => { // the words follow what is typed
    if (!touched) return
    let on = true
    const t = setTimeout(() => api(`${url}/preview`, { body: f }).then((r) => on && setLive(r), () => undefined), 350)
    return () => { on = false; clearTimeout(t) }
  }, [f, touched, url])
  const save = useMutation({ mutationFn: () => api(url, { method: 'PUT', body: { ...f, edit_reason: edit.why } }), onSuccess: async () => { const r = await api<Pass>(url); await fresh(); setF(r.res); setLive(null); setTouched(false); setDirty(false); edit.end(); setSaid('Saved.') } })
  const text = live?.text ?? d.text, man = (i: number) => d.people.find((p) => p.id === i)?.name
  const ask = (a: Ask) => {
    const v = String(f.values[a.key] ?? '')
    if (a.kind === 'signers') {
      const ids = (f.values[a.key] as number[] | undefined) ?? [], other = String(f.values[`${a.key}_other`] ?? '')
      return <fieldset key={a.key} className="space-y-1.5 border-t border-border pt-3 text-sm sm:col-span-2"><legend className="sr-only">{a.label}</legend><p className="text-xs font-medium text-muted-foreground">{a.label}</p>{[...new Set([...d.directors, ...ids])].map((i) => <label key={i} className="flex items-center gap-2"><input type="checkbox" checked={ids.includes(i)} onChange={(e) => val(a.key, e.target.checked ? [...ids, i] : ids.filter((x) => x !== i))} /> {man(i)}</label>)}<Field label="Someone else, with the post"><Input maxLength={300} placeholder="Name, Accountant" value={other} onChange={(e) => val(`${a.key}_other`, e.target.value)} /></Field></fieldset>
    }
    const label = `${a.label}${a.need ? '' : ', if any'}`
    if (a.kind === 'long') return <Field key={a.key} wide label={label}><textarea rows={3} maxLength={4000} className={AREA} placeholder={a.hint} value={v || (f.values[a.key] === undefined ? a.default : '')} onChange={(e) => val(a.key, e.target.value)} /></Field>
    if (a.kind === 'pick') return <Field key={a.key} label={label}><Select value={v || a.default} onChange={(e) => val(a.key, e.target.value)}>{a.options.map((o) => <option key={o} value={o}>{o === 'severally' ? 'Each one alone' : o === 'jointly' ? 'All together' : o[0].toUpperCase() + o.slice(1)}</option>)}</Select></Field>
    if (a.kind === 'person' || a.kind === 'cls') return <Field key={a.key} label={label}><Select value={v} onChange={(e) => val(a.key, e.target.value)}><option value="">Choose</option>{a.kind === 'cls' ? d.classes.map((x) => <option key={x.cls} value={x.cls}>{x.cls}, now {inr(x.shares)}</option>) : d.directors.map((i) => <option key={i} value={i}>{man(i)}</option>)}</Select></Field>
    return <Field key={a.key} label={label}><Input type={a.kind === 'date' ? 'date' : 'text'} inputMode={['money', 'number', 'rate'].includes(a.kind) ? 'decimal' : undefined} maxLength={300} placeholder={a.hint} value={v || (f.values[a.key] === undefined && !a.hint ? a.default : '')} onChange={(e) => val(a.key, ['money', 'number', 'rate'].includes(a.kind) ? e.target.value.replace(/[,\s%₹]/g, '') : e.target.value)} /></Field>
  }
  const members = f.who === 'members'
  return <div className="space-y-4"><Said text={said} />
    {!can && (d.locked || sent) && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">{d.locked ? 'It is passed and recorded. Press Edit above to change it.' : 'It is sent to the Directors, so its words stay. Take away the day it was sent, under Circulation, to change it.'}</p>}
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[25rem_1fr]"><fieldset disabled={!can} className="min-w-0 space-y-4">
      <Box title="Fill in"><div className="grid gap-3 sm:grid-cols-2">
        {d.own_words && <><Field wide label="Title"><Input maxLength={300} value={f.title ?? ''} onChange={(e) => set({ title: e.target.value || null })} /></Field><Field wide label="The resolution"><textarea rows={8} maxLength={6000} className={AREA} placeholder="RESOLVED THAT " value={f.text ?? ''} onChange={(e) => set({ text: e.target.value })} /></Field></>}
        {d.own_words && members && <Field label="Kind"><Select value={f.kind} onChange={(e) => set({ kind: e.target.value as Res['kind'] })}><option value="ordinary">Ordinary resolution</option><option value="special">Special resolution</option></Select></Field>}
        {d.own_words && (members ? f.kind === 'special' : f.who === 'preference') && <Field label="Section, for Form MGT-14"><Input maxLength={200} placeholder="section and subject" value={f.section} onChange={(e) => set({ section: e.target.value })} /></Field>}
        {f.who === 'preference' && <Field label="Class of shares"><Select value={f.cls} onChange={(e) => set({ cls: e.target.value })}><option value="">Choose</option>{d.classes.map((x) => <option key={x.cls} value={x.cls}>{x.cls}, {inr(x.issued)} issued</option>)}</Select></Field>}
        {d.asked.map(ask)}
        <Field wide label={members || d.main === 'own' && d.res.who !== 'board' ? 'Why it is proposed, for the explanatory statement' : 'More for the Directors and the minutes, if any'}><textarea rows={3} maxLength={6000} className={AREA} value={f.why} onChange={(e) => set({ why: e.target.value })} /></Field>
        <Field wide label="Notice, extract and form signed by"><Select value={f.by ?? ''} onChange={(e) => set({ by: Number(e.target.value) || null })}><option value="">Choose</option>{[...new Set([...d.directors, ...(f.by ? [f.by] : [])])].map((i) => <option key={i} value={i}>{man(i)}</option>)}</Select></Field></div></Box>
      {d.ways.length > 1 && <Box title={f.who === 'board' ? 'How will the Board pass it?' : 'How do they agree?'}><div className="space-y-2 text-sm">{d.ways.map((w: How) => { const [l, t] = WAY[`${f.who}:${w}`] ?? [w, '']; return <label key={w} className="flex items-start gap-2"><input type="radio" name="how" className="mt-0.5" checked={f.how === w} onChange={() => set({ how: w })} /><span>{l}{t && <span className="block text-xs text-muted-foreground">{t}</span>}</span></label> })}</div></Box>}
      {(f.who === 'board' || members) && <Box title="Is a Director interested in it?"><div className="space-y-1.5 text-sm">{d.directors.map((i) => <label key={i} className="flex items-center gap-2"><input type="checkbox" checked={f.interested.includes(i)} onChange={(e) => set({ interested: e.target.checked ? [...f.interested, i] : f.interested.filter((x) => x !== i) })} /> {man(i)}</label>)}<p className="text-xs text-muted-foreground">{members ? 'It is told in the explanatory statement.' : 'An interested Director does not vote on it. The minutes say so.'}</p></div></Box>}
      </fieldset>
      <div className="min-w-0 space-y-4">
        <Box title="The resolution" side={can && !d.own_words && <button type="button" className="cursor-pointer text-xs text-primary hover:underline" onClick={() => { if (own) { setOwn(false); set({ text: null, title: null }) } else { setOwn(true); set({ text }) } }}>{own ? 'Back to the standard words' : 'Change any word'}</button>}>
          {own && !d.own_words ? <fieldset disabled={!can} className="space-y-3"><Field label="Title"><Input maxLength={300} value={f.title ?? live?.title ?? d.title} onChange={(e) => set({ title: e.target.value })} /></Field><Field label="Words"><textarea rows={12} maxLength={6000} className={AREA} value={f.text ?? ''} onChange={(e) => set({ text: e.target.value })} /></Field><p className="text-xs text-muted-foreground">These words stay as they are when something on the left is changed.</p></fieldset> : <Paras text={text} />}</Box>
        <Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box>
        <Box tight title="Papers"><Docs rows={d.papers} url={url} name={d.name} off={touched} /></Box>
      </div></div>
    <Refused e={save.error as Error | null} />
    {can && <div className="sticky bottom-0 z-10 flex items-center justify-end gap-3 border-t border-border bg-background py-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}{!touched && d.steps[0]?.done && !d.marks[d.main] && <Button type="button" variant="outline" onClick={() => go(next)}>Next: {d.main === 'own' ? 'send it' : 'the meeting'}</Button>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}
  </div>
}

function Decide({ d, url, part, who, wait }: { d: Pass; url: string; part: Part | 'own'; who: string; wait: string | null }) {
  const fresh = useFresh()
  const boss = useSuper()
  const mark = d.marks[part]
  const [passed, setPassed] = useState(d.tally ? d.tally.ok : true)
  const [sure, setSure] = useState(false)
  const [undo, setUndo] = useState(false)
  const go = useMutation({ mutationFn: () => api(`${url}/${part}/decide`, { body: { really: sure, passed } }), onSuccess: fresh })
  return <Box title={`Decision of the ${who}`}>{mark ? <div className="space-y-3 text-sm"><p>{mark === 'lost' ? 'It was not passed. Nothing is entered in the company record.' : `It was passed on ${dmy(d.begins!)}.`}</p>{boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => setUndo(true)}>It was recorded by mistake</button>}</div>
    : wait ? <p className="text-sm text-muted-foreground">{wait}</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>{([[true, 'Passed'], [false, 'Not passed']] as const).map(([v, l]) => <label key={l} className="flex items-center gap-2"><input type="radio" name="passed" checked={passed === v} onChange={() => setPassed(v)} /> {l}</label>)}<label className="flex items-start gap-2 border-t border-border pt-3"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>This was really decided{part !== 'own' ? ` at the meeting of ${dmy(d[part]!.on)}` : d.res.how === 'meeting' && d.own.on ? ` at the meeting of ${dmy(d.own.on)}` : ''}.</span></label><Button disabled={go.isPending}>{go.isPending ? 'Saving…' : 'Record the decision'}</Button>{part !== 'own' && !d[part]!.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}<Refused e={go.error as Error | null} /></form>}
    {undo && <Undo url={`${url}/undo`} entry={!!d.marks.entry || d.forms.length > 0} close={() => setUndo(false)} done={async () => { setUndo(false); setSure(false); await fresh() }} />}</Box>
}

function Undo({ url, entry, close, done }: { url: string; entry: boolean; close: () => void; done: () => void }) {
  const [reason, setReason] = useState('')
  const go = useMutation({ mutationFn: () => api(url, { body: { reason } }), onSuccess: done })
  return <Dialog title="Recorded by mistake" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p>The decision is taken back.{entry && ' Its entries in the company record are cancelled, and stay there with the reason.'} A meeting already held stays as held.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={go.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={go.isPending}>Undo</Button></div></form></Dialog>
}

function Meeting({ part, d, url }: { part: Part; d: Pass; url: string }) {
  const m = d[part], board = part === 'board', calls = board && d.main === 'general'
  const words = m?.told ?? d.words[part] ?? d.words.board
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {calls && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">The members decide this. The Board calls their meeting. Resolutions of the same members’ meeting are called together.</p>}
    <MeetingBox d={d} part={part} url={url} />
    <Box title={board ? 'Resolution of the Board' : `${d.asks === 'special' ? 'Special' : 'Ordinary'} resolution`}><Paras text={words.resolution} /></Box>
    {!board && <Box title="Explanatory statement"><Paras text={words.note} /></Box>}
    {board && <Box title="For the minutes"><Paras text={words.minutes} /></Box>}
  </div><div className="space-y-4">
    {!calls && <Decide d={d} url={url} part={part} who={board ? 'Board' : 'members'} wait={!m ? 'Put it on the agenda of a meeting first.' : m.on > today() ? 'The day of the meeting is still to come. Record it after that day.' : d.steps[0] && !d.steps[0].done ? 'Fill in the resolution first.' : null} />}
    {m && <Box tight title="Papers of the meeting"><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /></Box>}
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

/** A circulation: when it was sent, and what each Director replied. */
function Round({ d, edit, url, setDirty }: { d: Pass; edit: Editing; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const [f, setF] = useState<Circ>(d.circ)
  const [touched, setTouched] = useState(false)
  const done = !!d.marks.own, can = d.can.prepare && (!done || !!edit.why)
  const set = (x: Partial<Circ>) => { setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const save = useMutation({ mutationFn: () => api(`${url}/circulation`, { method: 'PUT', body: { ...f, edit_reason: edit.why } }), onSuccess: async () => { const r = await api<Pass>(url); await fresh(); setF(r.circ); setTouched(false); setDirty(false); edit.end() } })
  const reply = (who: number, x: { vote?: Vote | ''; on?: string }) => {
    const was = f.replies.find((r) => r.who === who), vote = x.vote ?? was?.vote ?? ''
    set({ replies: vote ? [...f.replies.filter((r) => r.who !== who), { who, vote, on: x.on ?? was?.on ?? today() }] : f.replies.filter((r) => r.who !== who) })
  }
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4"><fieldset disabled={!can} className="min-w-0 space-y-4">
    <Box title="Sent to the Directors"><div className="grid gap-3 sm:grid-cols-3"><Field label="Sent on"><Input type="date" max={today()} value={f.sent_on ?? ''} onChange={(e) => set({ sent_on: e.target.value || null, ...(!e.target.value && { replies: [], reply_by: null }) })} /></Field><Field label="Reply by, 7 days if left empty"><Input type="date" value={f.reply_by ?? ''} onChange={(e) => set({ reply_by: e.target.value || null })} /></Field><Field label="Number, given by the app"><Input maxLength={30} value={f.no} onChange={(e) => set({ no: e.target.value })} /></Field><div className="sm:col-span-3"><Field label="Why it can't wait for a meeting, if you want to say it"><Input maxLength={500} value={f.why} onChange={(e) => set({ why: e.target.value })} /></Field></div></div><p className="mt-3 text-xs text-muted-foreground">Download the paper under Documents and send it to every Director. The app does not send it.</p></Box>
    <Box tight title="Replies"><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th>Director</th><th>Reply</th><th>Came on</th></tr></thead><tbody className="divide-y divide-border [&_td]:px-4 [&_td]:py-2">{d.voters.map((v) => { const r = f.replies.find((x) => x.who === v.id); return <tr key={v.id}><td>{v.name}</td><td>{v.interested ? <span className="text-muted-foreground">Interested, does not vote</span> : <Select aria-label={`Reply of ${v.name}`} disabled={!f.sent_on} value={r?.vote ?? ''} onChange={(e) => reply(v.id, { vote: e.target.value as Vote | '' })}><option value="">No reply yet</option><option value="yes">For</option><option value="no">Against</option><option value="meeting">Wants a meeting</option></Select>}</td><td>{r && <Input aria-label={`Reply of ${v.name} came on`} type="date" min={f.sent_on ?? undefined} max={today()} value={r.on} onChange={(e) => e.target.value && reply(v.id, { on: e.target.value })} />}</td></tr> })}</tbody></table></div>{d.tally && d.circ.sent_on && !touched && <p className="border-t border-border px-4 py-2.5 text-sm">{d.tally.text}.</p>}</Box>
    <Refused e={save.error as Error | null} />
    {can && <div className="flex items-center justify-end gap-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}</fieldset>
    {done && <><p className="rounded-md border border-border bg-card px-4 py-3 text-sm">It is noted at the next Board meeting. Put it on that agenda here.</p><MeetingBox d={d} part="board" url={url} /></>}</div>
    <div className="space-y-4"><Decide key={String(d.tally?.ok)} d={d} url={url} part="own" who="Board" wait={touched ? 'Save first.' : !d.circ.sent_on ? 'Type the day it was sent, and the replies.' : null} /><Box title="Checks"><Checks rows={d.checks} /></Box></div></div>
}

/** The meeting of a class of shareholders, of creditors or debenture holders, or their consents. */
function Theirs({ d, edit, url, setDirty }: { d: Pass; edit: Editing; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const get = useSave()
  const ref = useRef<HTMLInputElement>(null)
  const [f, setF] = useState<Own>(d.own)
  const [touched, setTouched] = useState(false)
  const done = !!d.marks.own, can = d.can.prepare && (!done || !!edit.why), meet = d.res.how === 'meeting', shares = d.res.who === 'preference'
  const set = (x: Partial<Own>) => { setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const one = (i: number, x: Partial<Holder>) => set({ holders: f.holders.map((h, j) => (j === i ? { ...h, ...x } : h)) })
  const save = useMutation({ mutationFn: () => api(`${url}/own`, { method: 'PUT', body: { ...f, holders: f.holders.filter((h) => h.name.trim() || h.value), edit_reason: edit.why } }), onSuccess: async () => { const r = await api<Pass>(url); await fresh(); setF(r.own); setTouched(false); setDirty(false); edit.end() } })
  const read = useMutation({ mutationFn: (x: File) => { const form = new FormData(); form.append('file', x); return api<{ holders: Holder[] }>(`${url}/holders`, { form }) }, onSuccess: (r) => set({ holders: r.holders }) })
  const total = f.holders.reduce((a, h) => a + (Number(h.value) || 0), 0), part = (v: string) => (total ? `${(((Number(v) || 0) * 100) / total).toFixed(2)}%` : '')
  const word = d.unit[0].toUpperCase() + d.unit.slice(1)
  const text = (k: 'place' | 'chair' | 'first' | 'second', label: string, place = '') => <Field label={label}><Input maxLength={200} placeholder={place} value={f[k]} onChange={(e) => set({ [k]: e.target.value })} /></Field>
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><fieldset disabled={!can} className="min-w-0 space-y-4">
    {meet && <Box title="Their meeting"><div className="grid gap-3 sm:grid-cols-4"><Field label="Meeting on"><Input type="date" value={f.on ?? ''} onChange={(e) => set({ on: e.target.value || null })} /></Field><Field label="Starts at"><Input type="time" value={f.start ?? ''} onChange={(e) => set({ start: e.target.value || null })} /></Field><Field label="Ended at"><Input type="time" value={f.end ?? ''} onChange={(e) => set({ end: e.target.value || null })} /></Field><Field label="Notice sent on"><Input type="date" value={f.notice_on ?? ''} onChange={(e) => set({ notice_on: e.target.value || null })} /></Field>
      <div className="sm:col-span-2">{text('place', 'Place', 'Registered office')}</div><div className="sm:col-span-2">{text('chair', 'Who took the chair')}</div><div className="sm:col-span-2">{text('first', 'Proposed by')}</div><div className="sm:col-span-2">{text('second', 'Seconded by')}</div>
      <div className="sm:col-span-4"><Field label="What was told and discussed, for the minutes"><textarea rows={3} maxLength={6000} className={AREA} value={f.said} onChange={(e) => set({ said: e.target.value })} /></Field></div></div></Box>}
    <Box tight title={shares ? `Holders of the ${d.res.cls || ''} shares` : `List of ${d.unit}`} side={can && <div className="flex flex-wrap gap-1.5"><Button type="button" size="sm" variant="outline" onClick={() => set({ holders: [...f.holders, { name: '', folio: '', value: '', came: '', by: '', vote: '', on: null }] })}><Plus className="h-3.5 w-3.5" /> Add</Button>{!shares && <><Button type="button" size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/holders.xlsx`, name: 'List.xlsx' })}><Download className="h-3.5 w-3.5" /> Sheet</Button><input ref={ref} type="file" accept=".xlsx" className="hidden" aria-label="Excel sheet with the list" onChange={(e) => { const x = e.target.files?.[0]; e.target.value = ''; if (x) read.mutate(x) }} /><Button type="button" size="sm" variant="outline" disabled={read.isPending} onClick={() => ref.current?.click()}><Upload className="h-3.5 w-3.5" /> From Excel</Button></>}</div>}>
      {f.holders.length ? <div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-2 [&>th]:py-2 [&>th]:font-medium"><th>Name</th><th>{shares ? 'Shares' : 'Amount ₹'}</th><th>Part</th>{meet ? <><th>Came</th><th>Vote</th></> : <><th>Agrees</th><th>Consent came on</th></>}<th><span className="sr-only">Remove</span></th></tr></thead><tbody className="divide-y divide-border [&_td]:px-2 [&_td]:py-1.5">{f.holders.map((h, i) => <tr key={i}>
        <td className="min-w-40"><Input aria-label={`Name ${i + 1}`} maxLength={200} value={h.name} onChange={(e) => one(i, { name: e.target.value })} /></td><td className="w-32"><Input aria-label={`${shares ? 'Shares' : 'Amount'} of ${h.name || i + 1}`} inputMode="decimal" className="text-right" value={h.value} onChange={(e) => one(i, { value: e.target.value.replace(/[,\s₹]/g, '') })} /></td><td className="whitespace-nowrap tabular-nums text-muted-foreground">{part(h.value)}</td>
        {meet && <td className="min-w-32"><Select aria-label={`How ${h.name || i + 1} came`} value={h.came} onChange={(e) => one(i, { came: e.target.value as Holder['came'], ...(!e.target.value && { vote: '' as const, by: '' }) })}><option value="">Did not come</option><option value="person">In person</option><option value="proxy">{shares || d.res.who === 'debenture' ? 'By proxy' : 'Sent someone'}</option></Select>{h.came === 'proxy' && <Input aria-label={`Who came for ${h.name}`} className="mt-1" maxLength={200} placeholder="Name of who came" value={h.by} onChange={(e) => one(i, { by: e.target.value })} />}</td>}
        <td className="min-w-28"><Select aria-label={`${meet ? 'Vote' : 'Consent'} of ${h.name || i + 1}`} disabled={meet && !h.came} value={h.vote} onChange={(e) => one(i, { vote: e.target.value as Holder['vote'], ...(!meet && { on: e.target.value === 'yes' ? h.on ?? today() : null }) })}><option value="">{meet ? 'None' : 'Not yet'}</option><option value="yes">{meet ? 'For' : 'Yes'}</option><option value="no">{meet ? 'Against' : 'No'}</option></Select></td>
        {!meet && <td>{h.vote === 'yes' && <Input aria-label={`Consent of ${h.name || i + 1} came on`} type="date" max={today()} value={h.on ?? ''} onChange={(e) => one(i, { on: e.target.value || null })} />}</td>}
        <td><button type="button" aria-label={`Remove ${h.name || i + 1}`} className="cursor-pointer p-1 text-muted-foreground hover:text-danger" onClick={() => set({ holders: f.holders.filter((_, j) => j !== i) })}><Trash2 className="h-3.5 w-3.5" /></button></td></tr>)}</tbody></table></div> : <p className="p-4 text-sm text-muted-foreground">{shares ? 'Choose the class of shares first, under Resolution. Its holders then come from the register.' : `No ${d.unit} yet. Add them one by one, or bring an Excel sheet with the headings Name and Amount.`}</p>}
      <div className="space-y-1 border-t border-border px-4 py-2.5 text-sm"><p>{f.holders.length} {d.unit}, {shares ? '' : '₹'}{inr(total)} in all</p>{d.tally && !touched && f.holders.some((h) => h.vote) && <p className={cn(d.tally.ok ? 'text-success' : 'text-muted-foreground')}>{d.tally.text}</p>}{d.need && <p className="text-xs text-muted-foreground">{d.need}</p>}</div></Box>
    <Refused e={(save.error ?? read.error ?? get.error) as Error | null} />
    {can && <div className="sticky bottom-0 z-10 flex items-center justify-end gap-3 border-t border-border bg-background py-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}
  </fieldset><div className="space-y-4">
    <Decide key={String(d.tally?.ok)} d={d} url={url} part="own" who={word.toLowerCase()} wait={touched ? 'Save first.' : d.steps[0] && !d.steps[0].done ? 'Fill in the resolution first.' : meet ? (!d.own.on ? 'Type the day of the meeting first.' : d.own.on > today() ? 'The day of the meeting is still to come. Record it after that day.' : null) : !d.own.holders.length ? `Add the ${d.unit} first.` : null} />
    <Box title="Checks"><Checks rows={d.checks} /></Box><Box tight title="Papers"><Docs rows={d.papers} url={url} name={d.name} off={touched} /></Box></div></div>
}

function Documents({ d, url }: { d: Pass; url: string }) {
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><div className="space-y-4">{[...new Set(d.papers.map((p) => p.group))].map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}</div>
    <div className="space-y-4">{[d.board, d.general].map((m) => m && <Box key={m.id} tight title={`${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}`}><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /></Box>)}{d.main !== 'own' && !d.board && !d.general && <Box title="Meetings"><p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first. Then its notice and minutes come here.</p></Box>}<Kept d={d} url={url} /></div></div>
}

const INTO: Record<string, string> = { capital: 'the authorised capital', office: 'the registered office', auditor: 'the Auditors' }

function After({ d, url, go }: { d: Pass; url: string; go: (t: string) => void }) {
  const fresh = useFresh()
  const get = useSave()
  const boss = useSuper()
  const passed = d.marks[d.main] === 'passed'
  const tick = useMutation({ mutationFn: ({ key, done }: { key: string; done: boolean }) => api(`${url}/ticks/${key}`, { method: 'PUT', body: { done } }), onSuccess: fresh })
  const enter = useMutation({ mutationFn: () => api(`${url}/enter`, { method: 'POST' }), onSuccess: fresh })
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="space-y-4">
    <StepList steps={d.steps} go={go} />
    {d.mgt14 && passed && d.forms.filter((f) => f.rows.length).map((f) => <div key={f.key} className="space-y-2"><div className="flex items-center justify-between gap-3"><p className="text-sm text-muted-foreground">Copy these into the form on the MCA site. The app does not file, sign or pay.</p><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/mgt14.xlsx`, name: `MGT-14 ${d.name}.xlsx` })}><Download className="h-3.5 w-3.5" /> Excel</Button></div><FormRows title="Details for Form MGT-14" rows={f.rows} /></div>)}<Refused e={get.error as Error | null} /></div>
    <div className="space-y-4">{!passed && <Box title="After it is passed"><p className="text-sm text-muted-foreground">{d.marks[d.main] ? 'It was not passed, so there is nothing to do.' : 'The forms to file, with their last dates, come here once the decision is recorded.'}</p></Box>}
      {d.forms.map((f) => <div key={f.key} className="space-y-1"><p className="text-sm font-medium">Form {f.title}{f.what && <span className="block text-xs font-normal text-muted-foreground">{f.what}</span>}</p><FileIt d={d} f={f} wait="" /></div>)}
      {passed && d.todo.length > 0 && <Box title="Also to do"><div className="space-y-2 text-sm">{d.todo.map((x) => <label key={x.key} className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" disabled={!d.can.prepare || tick.isPending || (x.done && d.delete.done && !boss)} checked={x.done} onChange={(e) => tick.mutate({ key: x.key, done: e.target.checked })} /><span>{x.text}{x.by && !x.done && <span className={cn('block text-xs', x.by < today() ? 'text-danger' : 'text-muted-foreground')}>Last date {dmy(x.by)}</span>}</span></label>)}<Refused e={tick.error as Error | null} /></div></Box>}
      {passed && d.effect && <Box title="Company record">{d.entered ? <p className="text-sm">{INTO[d.effect][0].toUpperCase() + INTO[d.effect].slice(1)} {d.effect === 'auditor' ? 'are' : 'is'} entered there by the app.</p> : d.effect_on && d.effect_on > today() ? <p className="text-sm text-muted-foreground">It counts from {dmy(d.effect_on)}. Enter it on that day or later.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission enters it.</p> : <div className="space-y-2 text-sm"><p>Enter {INTO[d.effect]} in the company record.</p><Button variant="outline" disabled={enter.isPending} onClick={() => enter.mutate()}>Enter it</Button><Refused e={enter.error as Error | null} /></div>}</Box>}
      <Kept d={d} url={url} only={['form']} /></div></div>
}
