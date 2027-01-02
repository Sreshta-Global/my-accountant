import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, Plus, Trash2 } from 'lucide-react'
import { type ReactNode, useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Call, CallIn, CallPart, Fate, Got, Went } from '@/lib/rocCall'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, EditLine, EditPassed, type Editing, Field, Lines, PersonForm, Remove, Tabs, gone, useEditing, useFresh, useSave, useSuper } from './shared'
import { Extract, Kept, MeetingBox, Paras, StepList } from './workParts'
import { Box, Checks, Docs } from './yearParts'

const TABS = [['steps', 'Steps'], ['details', 'Details'], ['call', 'Call'], ['money', 'Money'], ['notice', 'Notice'], ['forfeiture', 'Forfeiture'], ['reissue', 'Re-issue'], ['documents', 'Documents']] as const
type Tab = (typeof TABS)[number][0]
const LIST = '/roc/compliances?work=call', EDITS: Tab[] = ['details', 'call', 'money', 'notice', 'reissue']
const plain = (v: string | number | null | undefined) => (v === null || v === undefined ? null : String(v).replace(/[,\s₹%]/g, '') || null)
const rs = (v: string | number | null | undefined) => (v === null || v === undefined || v === '' ? '' : `₹${inr(v)}`)
const TR = 'border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium'
const TD = 'divide-y divide-border [&_td]:px-4 [&_td]:py-2'
const HOW = ['Speed post', 'Registered post', 'Courier', 'By hand', 'Email']
const Two = ({ children, side }: { children: ReactNode; side: ReactNode }) => <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">{children}</div><div className="space-y-4">{side}</div></div>
const Note = ({ children }: { children: ReactNode }) => <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">{children}</p>
const Wide = ({ children }: { children: ReactNode }) => <div className="relative overflow-x-auto"><table className="w-full text-sm">{children}</table></div>

export function RocCallPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<Call>({ queryKey: ['roc-call', id], queryFn: () => api(`/api/roc/calls/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the company, and choosing another one there leaves this page
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav(LIST)
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Call and forfeiture" /><Refused e={error as Error | null} /></div>
  return <Loaded key={d.id} d={d} />
}

type Part = { d: Call; url: string; edit: Editing; setDirty: (v: boolean) => void }

function Loaded({ d }: { d: Call }) {
  const nav = useNavigate()
  const get = useSave()
  const [q, setQ] = useSearchParams()
  const tab: Tab = TABS.find(([k]) => k === q.get('tab'))?.[0] ?? 'steps'
  const [dirty, setDirty] = useState(false)
  const [leave, setLeave] = useState<Tab | null>(null)
  const edit = useEditing()
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/calls/${d.id}`, key = `${tab} ${edit.round}`, part = { d, url, edit, setDirty }
  const free = d.marks.take === 'passed' && d.marks.after !== 'passed'
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title={d.title} about={`${d.what ? `${d.call.each ? `${rs(d.call.each)} on each of ` : ''}${d.what}` : 'Not typed yet'}, ${d.name}`}>
      <Button variant="outline" onClick={() => nav(LIST)}><ArrowLeft className="h-4 w-4" /> All calls and forfeitures</Button>
      <Badge tone={d.state.open ? 'medium' : ['All paid', 'Finished', 'Kept by the company'].includes(d.state.text) ? 'high' : 'low'}>{free ? 'Forfeited, with the company' : d.state.open ? 'Open' : d.state.text}</Badge>
      {d.locked && !edit.why && <EditPassed go={(why) => { edit.start(why); if (!EDITS.includes(tab)) go('details') }} />}
      <Remove of={d.delete} what="the call or forfeiture" url={url} info={gone(d.delete)} after={() => nav(LIST, { replace: true })} />
      <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `Forfeiture of shares ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
    </Head>
    <Tabs label="Parts of the work" tabs={TABS} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
    <Refused e={get.error as Error | null} />
    <EditLine edit={edit} of={d.edited} stop={() => setDirty(false)} />
    {d.cancelled && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">It was recorded and then cancelled: {d.cancelled}</p>}
    {tab === 'steps' && <Steps d={d} go={go} />}
    {tab === 'details' && <Details key={key} {...part} />}
    {tab === 'call' && <TheCall key={key} {...part} />}
    {tab === 'money' && <Money key={key} {...part} />}
    {tab === 'notice' && <Notice key={key} {...part} />}
    {tab === 'forfeiture' && <Forfeiture d={d} url={url} />}
    {tab === 'reissue' && <Reissue key={key} {...part} />}
    {tab === 'documents' && <Documents d={d} url={url} />}
    {leave && <Dialog title="Leave without saving?" close={() => setLeave(null)}><p className="text-sm">What you typed here is not saved yet.</p><div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setLeave(null)}>Stay here</Button><Button variant="danger" onClick={() => go(leave)}>Leave</Button></div></Dialog>}
  </div>
}

function Steps({ d, go }: { d: Call; go: (t: string) => void }) {
  return <div className="space-y-4"><StepList steps={d.steps} go={go} />
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><Box title="Checks"><Checks rows={d.checks} /></Box>
      <Box title="Not needed here"><Lines rows={[['ROC form for the forfeiture', 'None'], ['Form MGT-14 for the call', 'Only public companies'], ['Form PAS-3 for the re-issue', 'Not a new allotment'], ['Where the ROC sees it', 'Annual return and balance sheet']]} /></Box></div></div>
}

// ---- details --------------------------------------------------------------------------------------------------------------------------------
const WHY: [CallIn['why'], string][] = [['call', 'The Board will make a call now'], ['made', 'The Board made the call before'], ['fixed', 'The money was due on a fixed day, like subscription or allotment money']]

function Details({ d, edit, url, setDirty }: Part) {
  const fresh = useFresh()
  const [f, setF] = useState<CallIn>(d.call)
  const [said, setSaid] = useState('')
  const [touched, setTouched] = useState(false)
  const can = d.can.prepare && (!d.fixed || !!edit.why)
  const set = (x: Partial<CallIn>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const save = useMutation({
    mutationFn: () => api(url, { method: 'PUT', body: { ...f, now: plain(f.now), each: plain(f.each), rate: plain(f.rate) ?? 0, only: f.why === 'call' ? [] : f.only, edit_reason: edit.why } }),
    onSuccess: async () => { const r = await api<Call>(url); await fresh(); setF(r.call); setTouched(false); setDirty(false); edit.end(); setSaid('Saved.') },
  })
  const day = (k: 'pay_by' | 'made_on', label: string, past = false) => <Field label={label}><Input type="date" max={past ? today() : undefined} value={f[k] ?? ''} onChange={(e) => set({ [k]: e.target.value || null })} /></Field>
  const groups = d.part_paid.some((g) => g.cls === f.cls && Number(g.paid) === Number(f.now)) || !f.cls || f.now === null ? d.part_paid : [...d.part_paid, { cls: f.cls, face: d.face ?? 0, paid: f.now, shares: 0, who: [] }]
  const at = f.cls && f.now !== null ? `${f.cls}|${Number(f.now)}` : '', group = groups.find((g) => `${g.cls}|${Number(g.paid)}` === at)
  const sum = (k: 'shares' | 'before' | 'due') => d.lines.reduce((a, r) => a + Number(r[k]), 0)
  const owes = [...new Set([...(group?.who ?? []), ...f.only])]
  return <div className="space-y-4"><Said text={said} />
    {d.fixed && !edit.why && <Note>It is passed and recorded. Press Edit above to change it.</Note>}
    {!d.part_paid.length && !d.number && <Note>All shares in the company record are fully paid, so there is nothing to call or to forfeit. If money is still due on some shares, correct their allotment in the <Link className="text-primary hover:underline" to="/roc/record?tab=shareholders">company record</Link> first, with the amount paid on each share.</Note>}
    <Two side={<>
      <Box title="Articles of the company"><fieldset disabled={!can} className="min-w-0 space-y-3">
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5" checked={f.table_f} onChange={(e) => set({ table_f: e.target.checked })} /><span>The company uses the usual articles, Table F</span></label>
        {!f.table_f && d.articles.filter((a) => a.key !== 'fixed' || f.why === 'fixed').map((a) => <Field key={a.key} label={a.what}><Input maxLength={60} placeholder={`Article number. In Table F: ${a.usual}`} value={f.articles[a.key] ?? ''} onChange={(e) => set({ articles: { ...f.articles, [a.key]: e.target.value } })} /></Field>)}
        <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5" checked={f.read} onChange={(e) => set({ read: e.target.checked })} /><span>I have read the articles, and they allow this</span></label></fieldset></Box>
      <Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box>
      <Kept d={d} url={url} only={['call', 'other']} /></>}>
      <fieldset disabled={!can} className="min-w-0 space-y-4">
        <Box title="Why is money due?"><div className="space-y-2 text-sm">{WHY.map(([k, l]) => <label key={k} className="flex items-center gap-2"><input type="radio" name="why" checked={f.why === k} onChange={() => set({ why: k })} /> {l}</label>)}{f.why !== 'call' && <p className="text-xs text-muted-foreground">Type the dates below and add the paper on the right. The work then starts from the notice.</p>}</div></Box>
        <Box title={f.why === 'fixed' ? 'The money' : 'The call'}><div className="grid gap-3 sm:grid-cols-3">
          <div className="sm:col-span-2"><Field label="Shares that are not fully paid"><Select value={at} onChange={(e) => { const g = groups.find((y) => `${y.cls}|${Number(y.paid)}` === e.target.value); set({ cls: g?.cls ?? '', now: g?.paid ?? null, only: [] }) }}><option value="">Choose</option>{groups.map((g) => <option key={`${g.cls}|${Number(g.paid)}`} value={`${g.cls}|${Number(g.paid)}`}>{g.shares ? `${inr(g.shares)} ` : ''}{g.cls} shares of ₹{inr(g.face)}, ₹{inr(g.paid)} paid on each</option>)}</Select></Field></div>
          <Field label="Asked on each share ₹"><Input inputMode="decimal" value={f.each ?? ''} onChange={(e) => set({ each: e.target.value || null })} /></Field>
          {f.why !== 'fixed' && <Field label="Name of the call"><Select value={f.name} onChange={(e) => set({ name: e.target.value })}>{[...new Set(['first call', 'second call', 'third call', 'final call', 'first and final call', f.name])].map((n) => <option key={n} value={n}>{n.charAt(0).toUpperCase() + n.slice(1)}</option>)}</Select></Field>}
          {f.why === 'made' && day('made_on', 'The Board made it on', true)}{day('pay_by', f.why === 'fixed' ? 'Due on' : 'Pay on or before', f.why === 'fixed')}
          <Field label="Interest if late, % a year"><Input inputMode="decimal" value={f.rate} onChange={(e) => set({ rate: e.target.value })} /></Field>
          <Field label="Letters signed by"><Select value={f.by ?? ''} onChange={(e) => set({ by: Number(e.target.value) || null })}><option value="">Choose</option>{[...new Set([...d.directors, ...(f.by ? [f.by] : [])])].map((i) => <option key={i} value={i}>{d.people.find((p) => p.id === i)?.name}</option>)}</Select></Field>
          <div className={f.why === 'call' ? 'sm:col-span-2' : 'sm:col-span-3'}><Field label="Bank account to pay into"><Input maxLength={300} placeholder="Name, number and IFSC" value={f.bank} onChange={(e) => set({ bank: e.target.value })} /></Field></div>
          {f.why === 'call' && <div className="sm:col-span-3"><Field label="What the money is needed for"><textarea rows={2} maxLength={5000} className={AREA} value={f.purpose} onChange={(e) => set({ purpose: e.target.value })} /></Field></div>}</div></Box>
        {f.why !== 'call' && group && <Box title="Who has not paid?"><div className="grid gap-2 text-sm sm:grid-cols-3">{owes.map((i) => <label key={i} className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={f.only.includes(i)} onChange={(e) => set({ only: e.target.checked ? [...f.only, i] : f.only.filter((y) => y !== i) })} /><span>{d.people.find((p) => p.id === i)?.name}</span></label>)}</div></Box>}
        {d.lines.length > 0 && <Box tight title="Members who have to pay" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Wide><thead><tr className={TR}><th>Member</th><th>Folio</th><th>Share numbers</th><th className="text-right">Shares</th><th className="text-right">Paid</th><th className="text-right">To pay</th></tr></thead><tbody className={TD}>{d.lines.map((r) => <tr key={r.who}><td>{r.name}</td><td>{r.folio}</td><td>{r.nos}</td><td className="text-right tabular-nums">{inr(r.shares)}</td><td className="text-right tabular-nums">{rs(r.before)}</td><td className="text-right tabular-nums">{rs(r.due)}</td></tr>)}<tr className="font-semibold"><td>Total</td><td /><td /><td className="text-right tabular-nums">{inr(sum('shares'))}</td><td className="text-right tabular-nums">{rs(sum('before'))}</td><td className="text-right tabular-nums">{rs(sum('due'))}</td></tr></tbody></Wide></Box>}
        <Refused e={save.error as Error | null} />
        {can && <div className="sticky bottom-0 z-10 flex items-center justify-end gap-3 border-t border-border bg-background py-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}
      </fieldset></Two>
  </div>
}

// ---- its meetings ------------------------------------------------------------------------------------------------------------------------------
const TOLD: Record<CallPart, { yes: string; no: string; next: string; stop: string; record: string }> = {
  board: { yes: 'Call made', no: 'Not decided', next: 'Next, send the call letters.', stop: 'No money is asked for, and the work ends here.', record: 'Record the decision' },
  warn: { yes: 'Notice approved', no: 'No notice', next: 'Next, send the notice with proof of delivery.', stop: 'The shares stay with the member, and the work ends here.', record: 'Record the decision' },
  take: { yes: 'Forfeited', no: 'Not forfeited', next: 'It is entered in the register of members.', stop: 'The shares stay with the member, and the work ends here.', record: 'Record, and enter in the register' },
  after: { yes: 'Approved', no: 'Not approved', next: 'It is entered in the register of members.', stop: 'The company keeps the shares.', record: 'Record, and enter in the register' },
}

function Decision({ part, d, url }: { part: CallPart; d: Call; url: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const m = d[part], mark = d.marks[part], told = TOLD[part]
  const [say, setSay] = useState<'yes' | 'no' | 'time'>('yes')
  const [until, setUntil] = useState('')
  const [sure, setSure] = useState(false)
  const [undo, setUndo] = useState(false)
  const go = useMutation({ mutationFn: () => (say === 'time' ? api(`${url}/time`, { body: { really: sure, until } }) : api(`${url}/${part}/decide`, { body: { really: sure, passed: say === 'yes' } })), onSuccess: async () => { setSure(false); await fresh() } })
  const picks: ['yes' | 'no' | 'time', string][] = [['yes', told.yes], ...(part === 'take' ? [['time', 'Not forfeited, more time is given'] as ['time', string]] : []), ['no', told.no]]
  return <><Box title="What did the Board decide?">{mark ? <div className="space-y-3 text-sm"><p>{mark === 'lost' ? `${told.no}. ${told.stop}` : `${told.yes}. ${told.next}`}</p>{boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => setUndo(true)}>It was recorded by mistake</button>}</div>
    : !m ? <p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first.</p> : m.on > today() ? <p className="text-sm text-muted-foreground">The day of the meeting is still to come. Record it after that day.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>{picks.map(([v, l]) => <label key={v} className="flex items-center gap-2"><input type="radio" name={`said-${part}`} checked={say === v} onChange={() => setSay(v)} /> {l}</label>)}
      {say === 'no' && <p className="text-muted-foreground">{told.stop}</p>}{say === 'time' && <Field label="The member can pay until"><Input required type="date" min={m.on} value={until} onChange={(e) => setUntil(e.target.value)} /></Field>}
      {part === 'take' && say === 'yes' && <p className="text-muted-foreground">Look at the bank account once more. Money that came before the meeting has to be typed under Money first.</p>}
      <label className="flex items-start gap-2 border-t border-border pt-3"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The Board really decided this at the meeting of {dmy(m.on)}.</span></label><Button disabled={go.isPending}>{go.isPending ? 'Saving…' : say === 'yes' ? told.record : 'Record the decision'}</Button>{!m.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}<Refused e={go.error as Error | null} /></form>}</Box>
    {undo && <Undo url={`${url}/${part}/undo`} what={part === 'take' || part === 'after' ? 'The entries in the register are cancelled, and stay there with the reason. A meeting already held stays as held.' : 'The decision is taken back. A meeting already held stays as held.'} close={() => setUndo(false)} done={async () => { setUndo(false); await fresh() }} />}</>
}

function Undo({ url, what, close, done }: { url: string; what: string; close: () => void; done: () => void }) {
  const [reason, setReason] = useState('')
  const go = useMutation({ mutationFn: () => api(url, { body: { reason } }), onSuccess: done })
  return <Dialog title="Recorded by mistake" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p>{what}</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={go.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={go.isPending}>Undo</Button></div></form></Dialog>
}

const MeetPapers = ({ d, part }: { d: Call; part: CallPart }) => { const m = d[part]; return m && <Box tight title="Papers of the meeting"><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extract name={d.name} by={d.directors.includes(d.call.by ?? 0) ? d.call.by : null} m={m} /></Box> }

/** The Board meeting of a part, with the words for it. */
function Board({ d, part, url }: { d: Call; part: CallPart; url: string }) {
  const m = d[part], words = m?.told ?? d.words[part]
  return <><MeetingBox d={d} part={part} url={url} />
    <Box title="Resolution" side={m && !m.held && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>}><Paras text={words.resolution} /></Box>
    <Box title="For the minutes"><Paras text={words.minutes} /></Box></>
}

/** When each letter or notice went, and when it got there. */
function Posts({ d, url, edit, setDirty, title, rows: saved, who, fixed, ready, got, kind }: Part & { title: string; rows: Went[]; who: number[]; fixed: boolean; ready: boolean; got: boolean; kind: 'letter' | 'notice' }) {
  const fresh = useFresh()
  const get = useSave()
  const [rows, setRows] = useState<Record<number, Went>>(() => Object.fromEntries(saved.map((y) => [y.who, y])))
  const [touched, setTouched] = useState(false)
  const can = d.can.prepare && ready && (!fixed || !!edit.why)
  const put = (i: number, x: Partial<Went> | null) => { setTouched(true); setDirty(true); setRows((v) => { const n = { ...v }; if (x === null) delete n[i]; else n[i] = { ...(n[i] ?? { who: i, on: '', how: 'Speed post', ref: '', got: null }), ...x }; return n }) }
  const save = useMutation({ mutationFn: () => api(`${url}/${kind}s`, { method: 'PUT', body: { rows: who.filter((i) => rows[i]?.on).map((i) => ({ ...rows[i], got: rows[i].got || null })), edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); await fresh() } })
  const name = (i: number) => d.lines.find((r) => r.who === i)?.name
  return <Box tight title={title}>{who.length ? <><Wide><thead><tr className={TR}><th>Member</th><th>Sent on</th><th>How</th>{got && <th>Delivered on</th>}</tr></thead><tbody className={cn(TD, '[&_td]:!px-2 [&_td:first-child]:!pl-4')}>{who.map((i) => { const r = rows[i]; return <tr key={i} className="align-top"><td>{name(i)}<div className="mt-1.5 flex gap-1.5">{d.papers.some((p) => p.key === `${kind}-${i}`) && (['docx', 'pdf'] as const).map((k) => <Button key={k} size="sm" variant="outline" disabled={get.isPending || touched} title={touched ? 'Save first' : undefined} aria-label={`${kind === 'letter' ? 'Call letter' : 'Notice'} to ${name(i)}, ${k === 'pdf' ? 'PDF' : 'Word'}`} onClick={() => get.mutate({ url: `${url}/papers/${kind}-${i}.${k}`, name: `${kind === 'letter' ? 'Call letter' : 'Notice'} ${name(i)}.${k}` })}>{k === 'pdf' ? 'PDF' : 'Word'}</Button>)}</div></td>
      <td>{can ? <Input type="date" aria-label={`Sent to ${name(i)} on`} className="w-36" max={today()} value={r?.on ?? ''} onChange={(e) => put(i, e.target.value ? { on: e.target.value } : null)} /> : r ? dmy(r.on) : 'Not yet'}</td><td>{can ? <Select aria-label={`How it went to ${name(i)}`} className={got ? 'w-44' : 'w-32'} disabled={!r} value={r?.how ?? 'Speed post'} onChange={(e) => put(i, { how: e.target.value })}>{HOW.map((h) => <option key={h}>{h}</option>)}</Select> : r?.how}{got && (can ? <Input aria-label={`Post number, ${name(i)}`} placeholder="Post number" className="mt-1.5 w-44" maxLength={60} disabled={!r} value={r?.ref ?? ''} onChange={(e) => put(i, { ref: e.target.value })} /> : r?.ref && <span className="block text-xs text-muted-foreground">{r.ref}</span>)}</td>
      {got && <td>{can ? <Input type="date" aria-label={`Delivered to ${name(i)} on`} className="w-36" disabled={!r} max={today()} value={r?.got ?? ''} onChange={(e) => put(i, { got: e.target.value || null })} /> : r?.got ? dmy(r.got) : ''}</td>}</tr> })}</tbody></Wide>
      <Refused e={get.error as Error | null} />{can && <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border p-4"><Refused e={save.error as Error | null} />{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save what was sent'}</Button></div>}</> : <p className="p-4 text-sm text-muted-foreground">Nobody yet.</p>}</Box>
}

function TheCall(x: Part) {
  const { d, url } = x
  if (d.call.why !== 'call') return <Two side={<><Box title="Checks"><Checks rows={d.checks} /></Box><Kept d={d} url={url} only={['call']} /></>}><Note>{d.call.why === 'made' ? `The Board made this call before${d.call.made_on ? `, on ${dmy(d.call.made_on)}` : ''}. Add that resolution on the right.` : 'The money became due on the day that the terms of issue fixed, so the Board makes no call. Add those terms on the right.'} The work goes on under Money and Notice.</Note></Two>
  return <Two side={<><Decision part="board" d={d} url={url} /><MeetPapers d={d} part="board" /><Box title="Checks"><Checks rows={d.checks} /></Box></>}>
    <Board d={d} part="board" url={url} />
    {d.marks.board !== 'lost' && <Posts {...x} kind="letter" title="Call letters" rows={d.letters} who={d.lines.map((r) => r.who)} fixed={d.past.warn} ready={d.marks.board === 'passed'} got={false} />}</Two>
}

// ---- money -------------------------------------------------------------------------------------------------------------------------------------
function Money({ d, url, edit, setDirty }: Part) {
  const fresh = useFresh()
  const boss = useSuper()
  const [rows, setRows] = useState<Got[]>(d.money)
  const [touched, setTouched] = useState(false)
  const [sure, setSure] = useState(false)
  const [undo, setUndo] = useState(false)
  const ready = d.call.why !== 'call' || d.marks.board === 'passed', can = d.can.prepare && ready && d.lines.length > 0
  const change = (x: Got[]) => { setTouched(true); setDirty(true); setRows(x) }
  const line = (i: number, x: Partial<Got>) => change(rows.map((y, j) => (j === i ? { ...y, ...x } : y)))
  const save = useMutation({ mutationFn: () => api(`${url}/money`, { method: 'PUT', body: { rows: rows.map((y) => ({ ...y, amount: plain(y.amount), interest: plain(y.interest) ?? 0 })), edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); await fresh() } })
  const enter = useMutation({ mutationFn: () => api(`${url}/paid`, { body: { really: sure } }), onSuccess: async () => { setSure(false); await fresh() } })
  const came = d.lines.reduce((a, r) => a + Number(r.came), 0), left = Number(d.total) - came, late = !!d.call.pay_by && d.call.pay_by < today()
  const due = d.owing.reduce((a, i) => a + Number(d.lines.find((r) => r.who === i)?.interest ?? 0), 0), names = (x: number[]) => x.map((i) => d.lines.find((r) => r.who === i)?.name).join(', ')
  const tiles: [string, string, string][] = [[d.call.why === 'fixed' ? 'Due' : 'Called', rs(d.total), d.call.pay_by ? `Last day ${dmy(d.call.pay_by)}` : ''], ['Received', rs(came) || '₹0', `${d.lines.filter((r) => r.full).length} of ${d.lines.length} ${d.lines.length === 1 ? 'member' : 'members'} paid in full`], ['Not paid', rs(left), names(d.owing) || 'Nobody owes'], ['Interest till today', rs(due), `${inr(d.call.rate)}% a year, from the last day`]]
  const old = (i: number) => d.money.some((y) => y === rows[i]) && d.lines.find((r) => r.who === rows[i].who)?.entered && !edit.why
  return <div className="space-y-4">
    {!ready && <Note>Money can be recorded after the Board has made the call.</Note>}
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">{tiles.map(([l, n, t]) => <Card key={l}><CardContent className="p-4"><p className="text-xs text-muted-foreground">{l}</p><p className="text-xl font-semibold">{n}</p><p className="text-xs text-muted-foreground">{t}</p></CardContent></Card>)}</div>
    <Box tight title="Members"><Wide><thead><tr className={TR}><th>Member</th><th className="text-right">To pay</th><th className="text-right">Received</th><th className="text-right">Interest</th><th className="text-right">Paid on each share now</th><th>State</th></tr></thead><tbody className={TD}>{d.lines.map((r) => <tr key={r.who}><td>{r.name}</td><td className="text-right tabular-nums">{rs(r.due)}</td><td className="text-right tabular-nums">{Number(r.came) ? rs(r.came) : ''}</td><td className="text-right tabular-nums">{Number(r.interest) ? rs(r.interest) : ''}</td><td className="text-right tabular-nums">{rs(Number(d.call.now) + (r.entered ? Number(d.call.each) : 0))}</td><td><Badge tone={r.taken ? 'low' : r.full ? 'high' : late ? 'low' : 'medium'}>{r.taken ? 'Forfeited' : r.entered ? 'Paid, in the register' : r.full ? 'Paid' : Number(r.came) ? 'Paid in part' : late ? 'Not paid' : 'Waiting'}</Badge></td></tr>)}</tbody></Wide></Box>
    <Box tight title="Money received" side={can && <Button size="sm" variant="outline" onClick={() => { const r = d.lines.find((y) => !y.full && !rows.some((z) => z.who === y.who)) ?? d.lines.find((y) => !y.full) ?? d.lines[0]; change([...rows, { who: r.who, on: today(), amount: Number(r.due) - Number(r.came) || '', interest: '', ref: '' }]) }}><Plus className="h-3.5 w-3.5" /> Add money</Button>}>
      {rows.length ? <Wide><thead><tr className={TR}><th>From</th><th>Received on</th><th>For the shares ₹</th><th>Interest ₹</th><th>Bank reference</th>{can && <th><span className="sr-only">Actions</span></th>}</tr></thead><tbody className={TD}>{rows.map((y, i) => <tr key={i}>{can && !old(i) ? <>
        <td><Select aria-label={`Payment ${i + 1}, from`} className="min-w-36" value={y.who} onChange={(e) => line(i, { who: Number(e.target.value) })}>{d.lines.map((s) => <option key={s.who} value={s.who}>{s.name}</option>)}</Select></td><td><Input type="date" aria-label={`Payment ${i + 1}, received on`} className="w-36" max={today()} value={y.on} onChange={(e) => line(i, { on: e.target.value })} /></td><td><Input aria-label={`Payment ${i + 1}, amount`} inputMode="decimal" className="w-28 text-right" value={y.amount} onChange={(e) => line(i, { amount: e.target.value })} /></td><td><Input aria-label={`Payment ${i + 1}, interest`} inputMode="decimal" className="w-24 text-right" value={y.interest} onChange={(e) => line(i, { interest: e.target.value })} /></td><td><Input aria-label={`Payment ${i + 1}, reference`} maxLength={60} className="w-32" value={y.ref} onChange={(e) => line(i, { ref: e.target.value })} /></td><td className="text-right"><Button size="icon" variant="ghost" aria-label={`Take out payment ${i + 1}`} onClick={() => change(rows.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></Button></td></>
        : <><td>{d.lines.find((s) => s.who === y.who)?.name}</td><td className="whitespace-nowrap">{dmy(y.on)}</td><td className="tabular-nums">{inr(y.amount)}</td><td className="tabular-nums">{Number(y.interest) ? inr(y.interest) : ''}</td><td>{y.ref}</td>{can && <td />}</>}</tr>)}</tbody></Wide> : <p className="p-4 text-sm text-muted-foreground">No money recorded yet.</p>}
      {can && <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border p-4"><Refused e={save.error as Error | null} />{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save the money'}</Button></div>}</Box>
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2">
      <Box title="Register of members"><div className="space-y-3 text-sm">{d.enter.length ? <><p>{names(d.enter)} paid in full. The register then shows {rs(Number(d.call.now) + Number(d.call.each))} paid on each share.</p>{d.can.approve ? <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); enter.mutate() }}><label className="flex items-start gap-2"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The money is in the bank account of the company.</span></label><Button disabled={enter.isPending || touched}>Enter in the register</Button><Refused e={enter.error as Error | null} /></form> : <p className="text-muted-foreground">Someone with the approve permission enters it.</p>}</> : <p className="text-muted-foreground">{d.marks.paid ? 'All full payments are in the register.' : 'After a member has paid the whole amount, it is entered here.'}</p>}
        {d.marks.paid && boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => setUndo(true)}>It was entered by mistake</button>}</div></Box>
      <div className="space-y-4"><Box title="Until it is paid"><ul className="list-disc space-y-1 pl-4 text-sm"><li>The member cannot vote on these shares at a general meeting, if the articles are as in Table F.</li><li>The Board can refuse to register a transfer of these shares.</li><li>The Board may give up the interest. Its resolution is under <Link className="text-primary hover:underline" to="/roc/resolutions">Resolutions</Link>, “Interest on a late call given up”.</li></ul></Box><Kept d={d} url={url} only={['bank']} /></div></div>
    {undo && <Undo url={`${url}/paid/undo`} what="The payments are taken out of the register of members. The cancelled entries stay there with the reason. What is typed in the table above stays." close={() => setUndo(false)} done={async () => { setUndo(false); await fresh() }} />}
  </div>
}

// ---- the notice --------------------------------------------------------------------------------------------------------------------------------
function Notice(x: Part) {
  const { d, url, edit, setDirty } = x
  const fresh = useFresh()
  const [last, setLast] = useState(d.last ?? '')
  const [touched, setTouched] = useState(false)
  const can = d.can.prepare && (!d.past.warn || !!edit.why), who = d.lost.length && d.marks.take === 'passed' ? d.lost.map((y) => y.who) : d.owing
  const save = useMutation({ mutationFn: () => api(`${url}/last`, { method: 'PUT', body: { last: last || null, edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); await fresh() } })
  if (!who.length && d.lines.length > 0) return <Note>Everyone has paid, so no notice is needed.</Note>
  return <Two side={<><Decision part="warn" d={d} url={url} /><MeetPapers d={d} part="warn" /><Kept d={d} url={url} only={['proof']} /><Box title="Checks"><Checks rows={d.checks} /></Box></>}>
    {d.call.pay_by && d.call.pay_by >= today() && <Note>The money can still be paid until {dmy(d.call.pay_by)}. The notice comes after that day.</Note>}
    <Box title="The last day in the notice"><div className="flex flex-wrap items-end gap-3"><Field label="Pay on or before"><Input type="date" disabled={!can} className="w-44" value={last} onChange={(e) => { setLast(e.target.value); setTouched(true); setDirty(true) }} /></Field>{can && <Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>Save</Button>}<Refused e={save.error as Error | null} /></div><p className="mt-2 text-xs text-muted-foreground">At least 14 days after the notice reaches the member. Leave some days for the post.</p>
      {d.more.length > 0 && <p className="mt-2 text-sm">{d.more.map((y) => `On ${dmy(y.on)} the Board gave more time until ${dmy(y.until)}.`).join(' ')}</p>}</Box>
    <Box tight title="What the notice asks for"><Wide><thead><tr className={TR}><th>Member</th><th>Share numbers</th><th className="text-right">Not paid</th><th className="text-right">Interest</th><th className="text-right">Total</th></tr></thead><tbody className={TD}>{who.map((i) => { const r = d.lines.find((y) => y.who === i), due = Number(r?.due) - Number(r?.came), more = Number(d.interest[i] ?? r?.interest ?? 0); return r && <tr key={i}><td>{r.name}</td><td>{r.nos}</td><td className="text-right tabular-nums">{rs(due)}</td><td className="text-right tabular-nums">{rs(more)}</td><td className="text-right font-medium tabular-nums">{rs(due + more)}</td></tr> })}</tbody></Wide><p className="border-t border-border px-4 py-2 text-xs text-muted-foreground">Interest {d.until ? `up to ${dmy(d.until)}` : 'up to today'}. The notice also says that the shares will be liable to be forfeited if this is not paid.</p></Box>
    <Board d={d} part="warn" url={url} />
    {d.marks.warn !== 'lost' && <Posts {...x} kind="notice" title="The notice, and its delivery" rows={d.notices} who={who} fixed={d.past.take} ready={d.marks.warn === 'passed'} got />}</Two>
}

// ---- the forfeiture ----------------------------------------------------------------------------------------------------------------------------
function Forfeiture({ d, url }: { d: Call; url: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const back = useMutation({ mutationFn: () => api(`${url}/time`, { method: 'DELETE' }), onSuccess: fresh })
  const sum = (k: 'before' | 'after') => inr(d.holders.reduce((a, r) => a + r[k], 0))
  const mine = d.papers.filter((p) => p.group === 'After the forfeiture')
  if (!d.owing.length && !d.marks.take && d.lines.length > 0) return <Note>Everyone has paid, so nothing can be forfeited.</Note>
  return <Two side={<><Decision part="take" d={d} url={url} /><MeetPapers d={d} part="take" />{mine.length > 0 && <Box tight title="Papers"><Docs rows={mine} url={url} name={d.name} /></Box>}<Kept d={d} url={url} only={['declaration', 'certificate']} /><Box title="Checks"><Checks rows={d.checks} /></Box></>}>
    {d.marks.warn !== 'passed' && <Note>First the Board approves the notice, the notice is delivered, and its last day is over.</Note>}
    {d.more.length > 0 && <div className="rounded-md border border-border bg-card px-4 py-3 text-sm"><p>{d.more.map((y) => `On ${dmy(y.on)} the Board gave more time until ${dmy(y.until)}.`).join(' ')}</p>{boss && !d.marks.take && <button type="button" className="mt-1 cursor-pointer text-xs text-danger hover:underline" onClick={() => back.mutate()}>The last one was recorded by mistake</button>}<Refused e={back.error as Error | null} /></div>}
    <Board d={d} part="take" url={url} />
    {d.holders.length > 0 && <Box tight title={`${d.call.cls} shares, before and after`}><Wide><thead><tr className={TR}><th>Shareholder</th><th className="text-right">Before</th><th className="text-right">After</th><th className="text-right">Part</th></tr></thead><tbody className={TD}>{d.holders.map((r) => <tr key={r.who} className={r.gone ? 'font-medium' : ''}><td>{r.who}{r.gone && !r.after ? ', leaves' : ''}</td><td className="text-right tabular-nums">{inr(r.before)}</td><td className="text-right tabular-nums">{inr(r.after)}</td><td className="text-right tabular-nums">{r.part}</td></tr>)}<tr className="font-semibold"><td>Total</td><td className="text-right tabular-nums">{sum('before')}</td><td className="text-right tabular-nums">{sum('after')}</td><td className="text-right">100%</td></tr></tbody></Wide></Box>}</Two>
}

// ---- what becomes of the shares -----------------------------------------------------------------------------------------------------------------
const FATE: [Fate['what'], string][] = [['reissue', 'Give them to another person'], ['keep', 'Keep them for now. They show as forfeited shares in the balance sheet'], ['cancel', 'Cancel the forfeiture, because the holder has paid']]

function Reissue({ d, url, edit, setDirty }: Part) {
  const fresh = useFresh()
  const [rows, setRows] = useState<Record<number, Fate>>(() => Object.fromEntries(d.fates.map((y) => [y.who, y])))
  const [touched, setTouched] = useState(false)
  const [add, setAdd] = useState<number | null>(null)
  const can = d.can.prepare && (!d.past.after || !!edit.why), name = (i: number | null) => d.people.find((p) => p.id === i)?.name
  const put = (i: number, x: Partial<Fate>) => { setTouched(true); setDirty(true); setRows((v) => ({ ...v, [i]: { ...(v[i] ?? { who: i, what: 'reissue', to: null, price: null, paid: d.face, on: null }), ...x } })) }
  const save = useMutation({ mutationFn: () => api(`${url}/fates`, { method: 'PUT', body: { rows: d.lost.filter((y) => rows[y.who]).map((y) => ({ ...rows[y.who], price: plain(rows[y.who].price), paid: plain(rows[y.who].paid) })), edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); await fresh() } })
  if (d.marks.take !== 'passed') return <Note>After the forfeiture is recorded, you choose here what is done with the shares: give them to another person, keep them, or cancel the forfeiture.</Note>
  const moving = d.fates.some((y) => y.what !== 'keep'), papers = d.papers.filter((p) => p.group === 'Forfeited shares'), now = Number(d.call.now)
  return <Two side={<>{moving && <><Decision part="after" d={d} url={url} /><MeetPapers d={d} part="after" /></>}
      {d.went.length > 0 && <Box title={d.marks.after === 'passed' ? 'In the register' : 'When you record it'}><div className="space-y-3">{d.went.map((y) => <Lines key={y.who} rows={[['Register of members', `${y.name}, ${inr(y.shares)} shares`], ['New certificate', y.cert ? `No. ${y.cert}, ${y.nos}` : 'None, in demat'], ['Old certificate', d.lost.find((z) => z.who === y.who)?.certs.map((n) => `No. ${n}, cancelled`).join(', ') || 'None']]} />)}</div></Box>}
      {d.certs.length > 0 && <Certificates d={d} />}{papers.length > 0 && <Box tight title="Papers"><Docs rows={papers} url={url} name={d.name} off={touched} /></Box>}<Kept d={d} url={url} only={['transfer']} /><Box title="Checks"><Checks rows={d.checks} /></Box></>}>
    {d.lost.map((l) => { const y = rows[l.who], price = Number(plain(y?.price)) || 0, paid = Number(plain(y?.paid)) || 0, low = Math.max(0, paid - now); return <Box key={l.who} title={`${inr(l.shares)} shares of ${name(l.who)}, ${l.nos}`}><fieldset disabled={!can} className="min-w-0 space-y-4">
      <div className="space-y-2 text-sm">{FATE.map(([k, t]) => <label key={k} className="flex items-center gap-2"><input type="radio" name={`fate-${l.who}`} checked={y?.what === k} onChange={() => put(l.who, { what: k })} /> {t}</label>)}</div>
      {y?.what === 'cancel' && <p className="text-sm text-muted-foreground">Type what {name(l.who)} paid under Money first, with the interest.</p>}
      {y?.what === 'reissue' && <><div className="grid gap-3 sm:grid-cols-2"><div><Field label="New holder"><Select value={y.to ?? ''} onChange={(e) => put(l.who, { to: Number(e.target.value) || null })}><option value="">Choose</option>{d.people.filter((p) => p.id !== l.who).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>{can && <button type="button" className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setAdd(l.who)}>New person</button>}</div><Field label="Money received on"><Input type="date" max={today()} value={y.on ?? ''} onChange={(e) => put(l.who, { on: e.target.value || null })} /></Field><Field label="Price of each share ₹"><Input inputMode="decimal" value={y.price ?? ''} onChange={(e) => put(l.who, { price: e.target.value || null })} /></Field><Field label="Counted as paid up on each ₹"><Input inputMode="decimal" value={y.paid ?? ''} onChange={(e) => put(l.who, { paid: e.target.value || null })} /></Field></div>
        {!!price && <div><p className="mb-1 text-sm font-medium">Is the price enough? <Badge tone={price >= low ? 'high' : 'low'}>{price >= low ? 'Yes' : `No, at least ${rs(low)}`}</Badge></p><Lines rows={[[`Received before from ${name(l.who)}, each`, rs(now)], ['Price now, each', rs(price)], ['Together', rs(now + price)], ['Counted as paid up', rs(paid)], ...(price >= low && price <= paid ? [[`Left for capital reserve, ${inr(l.shares)} shares`, rs((now + price - paid) * l.shares)] as [string, string]] : [])]} /></div>}</>}</fieldset></Box> })}
    <Refused e={save.error as Error | null} />{can && <div className="flex items-center justify-end gap-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}
    {moving && <Board d={d} part="after" url={url} />}
    {add !== null && <PersonForm cid={d.client} close={() => setAdd(null)} saved={(id) => put(add, { to: id })} />}</Two>
}

function Certificates({ d }: { d: Call }) {
  const get = useSave()
  return <Box tight title="Share certificates, Form SH-1"><ul className="divide-y divide-border text-sm">{d.certificates.map((x) => <li key={x.no} className="px-4 py-2.5"><div className="flex items-start justify-between gap-3"><div><p className="font-medium">No. {x.no}, {x.who}</p><p className="text-xs text-muted-foreground">{inr(x.shares)} shares, {x.nos}</p></div><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `/api/roc/clients/${d.client}/certificate.pdf?cls=${encodeURIComponent(x.cls)}&no=${encodeURIComponent(x.no)}`, name: `Share certificate ${x.no} ${d.name}.pdf` })}><Download className="h-3.5 w-3.5" /> PDF</Button></div>{d.certs.filter((c) => c.no === x.no).map((c) => <Given key={c.key} d={d} c={c} />)}</li>)}</ul><Refused e={get.error as Error | null} /></Box>
}

function Given({ d, c }: { d: Call; c: Call['certs'][number] }) {
  const fresh = useFresh()
  const boss = useSuper()
  const [on, setOn] = useState(today())
  const give = useMutation({ mutationFn: (undo: boolean) => (undo ? api(`/api/roc/clients/${d.client}/done/${c.key}`, { method: 'DELETE' }) : api(`/api/roc/clients/${d.client}/done`, { method: 'PUT', body: { key: c.key, on } })), onSuccess: fresh })
  return <div className="mt-2 space-y-2">{c.done ? <p>Given on {dmy(c.done.on)}. {boss && <button type="button" className="cursor-pointer text-primary hover:underline" disabled={give.isPending} onClick={() => give.mutate(true)}>Take this mark away</button>}</p> : <><p className="text-muted-foreground">To be given by {dmy(c.by)}, signed by two Directors.</p>{d.can.prepare && <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); give.mutate(false) }}><Field label="Given on"><Input required type="date" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field><Button disabled={give.isPending}>Mark as given</Button></form>}</>}<Refused e={give.error as Error | null} /></div>
}

const PARTS: [CallPart, string][] = [['board', 'the call'], ['warn', 'the notice'], ['take', 'the forfeiture'], ['after', 'the forfeited shares']]

function Documents({ d, url }: { d: Call; url: string }) {
  const has = PARTS.filter(([p]) => d[p])
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><div className="space-y-4">{has.map(([p, n]) => { const m = d[p]!; return <Box key={p} tight title={`Board meeting of ${dmy(m.on)}, ${n}`}><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extract name={d.name} by={d.directors.includes(d.call.by ?? 0) ? d.call.by : null} m={m} /></Box> })}{!has.length && <Box title="Meetings"><p className="text-sm text-muted-foreground">Put it on the agenda of a Board meeting first. Then its notice, minutes and extract come here.</p></Box>}<Kept d={d} url={url} /></div>
    <div className="space-y-4">{[...new Set(d.papers.map((p) => p.group))].map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}{d.certificates.length > 0 && <Certificates d={d} />}</div></div>
}
