import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Download, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Back, Offer, OfferLine, PlaceLetter, PlacePart, Placement, Receipt, Sent, YearNums } from '@/lib/rocPlace'
import type { SeatMeeting } from '@/lib/rocSeat'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, EditLine, EditPassed, type Editing, Field, Lines, PersonForm, Remove, Tabs, gone, useEditing, useFresh, useSave, useSuper } from './shared'
import { Extract, FileIt, FormRows, Kept, MeetingBox, Paras, StepList } from './workParts'
import { Box, Checks, Docs, Grid } from './yearParts'

const TABS = [['steps', 'Steps'], ['details', 'Details'], ['board', 'Board meeting'], ['members', 'Members’ meeting'], ['offer', 'Offer letters'], ['money', 'Money and allotment'], ['documents', 'Documents'], ['forms', 'Forms']] as const
type Tab = (typeof TABS)[number][0]
const LIST = '/roc/compliances?work=place', EDITS: Tab[] = ['details', 'offer', 'money']
const plain = (v: string | number | null | undefined) => (v === null || v === undefined ? null : String(v).replace(/[,\s₹]/g, '') || null)
const rs = (v: string | number | null | undefined) => (v === null || v === undefined || v === '' ? '' : `₹${inr(v)}`)
const TR = 'border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium'
const TD = 'divide-y divide-border [&_td]:px-4 [&_td]:py-2'

export function RocPlacementPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<Placement>({ queryKey: ['roc-placement', id], queryFn: () => api(`/api/roc/placements/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the company, and choosing another one there leaves this page
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav(LIST)
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Private placement" /><Refused e={error as Error | null} /></div>
  return <Loaded key={d.id} d={d} />
}

function Loaded({ d }: { d: Placement }) {
  const nav = useNavigate()
  const get = useSave()
  const [q, setQ] = useSearchParams()
  const tab: Tab = TABS.find(([k]) => k === q.get('tab'))?.[0] ?? 'steps'
  const [dirty, setDirty] = useState(false)
  const [leave, setLeave] = useState<Tab | null>(null)
  const edit = useEditing()
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t === 'general' ? 'members' : t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/placements/${d.id}`, n = d.offer.lines.length
  const key = `${tab} ${edit.round}`
  return <div className="mx-auto max-w-6xl space-y-5">
    <Head title="Private placement" about={`${d.what ? `${d.what}${d.offer.price ? ` at ${rs(d.offer.price)}` : ''}, to ${n} ${n === 1 ? 'person' : 'persons'}` : 'Not typed yet'}, ${d.name}`}>
      <Button variant="outline" onClick={() => nav(LIST)}><ArrowLeft className="h-4 w-4" /> All private placements</Button>
      <Badge tone={d.marks.allot === 'passed' ? 'high' : d.state.open ? 'medium' : 'low'}>{d.marks.allot === 'passed' ? `Allotted on ${dmy(d.allot!.on)}` : d.gone ? 'Withdrawn' : d.state.open ? 'Open' : d.state.text}</Badge>
      {d.locked && !edit.why && <EditPassed go={(why) => { edit.start(why); if (!EDITS.includes(tab)) go('details') }} />}
      <Remove of={d.delete} what="the private placement" url={url} info={gone(d.delete)} after={() => nav(LIST, { replace: true })} />
      <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `Private placement ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
    </Head>
    <Tabs label="Parts of the work" tabs={TABS} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
    <Refused e={get.error as Error | null} />
    <EditLine edit={edit} of={d.edited} stop={() => setDirty(false)} />
    {d.cancelled && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">It was recorded and then cancelled: {d.cancelled}</p>}
    {d.gone && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">The offer was withdrawn on {dmy(d.gone.on)}: {d.gone.why}</p>}
    {tab === 'steps' && <Steps d={d} go={go} />}
    {tab === 'details' && <Details key={key} d={d} url={url} edit={edit} setDirty={setDirty} />}
    {tab === 'board' && <Meeting key="board" part="board" d={d} url={url} />}
    {tab === 'members' && <Meeting key="general" part="general" d={d} url={url} />}
    {tab === 'offer' && <Letters key={key} d={d} url={url} edit={edit} setDirty={setDirty} />}
    {tab === 'money' && <Money key={key} d={d} url={url} edit={edit} setDirty={setDirty} />}
    {tab === 'documents' && <Documents d={d} url={url} />}
    {tab === 'forms' && <Forms d={d} url={url} />}
    {leave && <Dialog title="Leave without saving?" close={() => setLeave(null)}><p className="text-sm">What you typed here is not saved yet.</p><div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setLeave(null)}>Stay here</Button><Button variant="danger" onClick={() => go(leave)}>Leave</Button></div></Dialog>}
  </div>
}

function Steps({ d, go }: { d: Placement; go: (t: string) => void }) {
  const sum = (k: 'before' | 'after') => inr(d.holders.reduce((a, r) => a + r[k], 0))
  return <div className="space-y-4">
    <StepList steps={d.steps} go={go} />
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2">
      <Box tight title={`${d.offer.cls || 'Shares'}, before and after`}><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className={TR}><th>Shareholder</th><th className="text-right">Before</th><th className="text-right">After</th><th className="text-right">Part</th></tr></thead><tbody className={TD}>{d.holders.map((r) => <tr key={r.who} className={r.new ? 'font-medium' : ''}><td>{r.who}{r.new && !r.before ? ', new' : ''}</td><td className="text-right tabular-nums">{inr(r.before)}</td><td className="text-right tabular-nums">{inr(r.after)}</td><td className="text-right tabular-nums">{r.part}</td></tr>)}<tr className="font-semibold"><td>Total</td><td className="text-right tabular-nums">{sum('before')}</td><td className="text-right tabular-nums">{sum('after')}</td><td className="text-right">{d.holders.length ? '100%' : ''}</td></tr></tbody></table></div></Box>
      <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

// ---- details --------------------------------------------------------------------------------------------------------------------------------
type Patch = Partial<Offer>

function Details({ d, edit, url, setDirty }: { d: Placement; edit: Editing; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const [f, setF] = useState<Offer>(d.offer)
  const [said, setSaid] = useState('')
  const [touched, setTouched] = useState(false)
  const [who, setWho] = useState<{ id?: number } | null>(null)
  const can = d.can.prepare && (!d.locked || !!edit.why), pref = f.cls.toLowerCase().includes('pref'), cash = f.paid_in === 'money'
  const set = (x: Patch) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const line = (i: number, x: Partial<OfferLine>) => set({ lines: f.lines.map((y, j) => (j === i ? { ...y, ...x } : y)) })
  const save = useMutation({
    mutationFn: () => api(url, { method: 'PUT', body: { ...f, price: plain(f.price), value: plain(f.value), rate: plain(f.rate), lines: f.lines.filter((y) => y.who).map((y) => ({ ...y, shares: plain(y.shares) })), edit_reason: edit.why } }),
    onSuccess: async () => { const r = await api<Placement>(url); await fresh(); setF(r.offer); setTouched(false); setDirty(false); edit.end(); setSaid('Saved.') },
  })
  const text = (k: 'given' | 'redeem_how' | 'convert' | 'article' | 'bank' | 'link' | 'valuer' | 'valuer_no' | 'valuer_address' | 'method', label: string, place = '', max = 300, wide = false) => <div className={wide ? 'sm:col-span-3' : ''}><Field label={label}><Input maxLength={max} placeholder={place} value={f[k]} onChange={(e) => set({ [k]: e.target.value })} /></Field></div>
  const num = (k: 'price' | 'value' | 'rate', label: string) => <Field label={label}><Input inputMode="decimal" value={f[k] ?? ''} onChange={(e) => set({ [k]: e.target.value || null })} /></Field>
  const day = (k: 'opens' | 'closes' | 'value_on' | 'report_on' | 'redeem_on', label: string, past = false) => <Field label={label}><Input type="date" max={past ? today() : undefined} value={f[k] ?? ''} onChange={(e) => set({ [k]: e.target.value || null })} /></Field>
  const tick = (k: 'demat' | 'cumulative' | 'participating' | 'convertible', label: string) => <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5" checked={f[k]} onChange={(e) => set({ [k]: e.target.checked })} /><span>{label}</span></label>
  const sum = f.lines.reduce((a, y) => a + (Number(plain(y.shares)) || 0), 0), price = Number(plain(f.price)) || 0
  return <div className="space-y-4"><Said text={said} />
    {d.locked && !edit.why && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">It is passed and recorded. Press Edit above to change it.</p>}
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4"><fieldset disabled={!can} className="min-w-0 space-y-4">
      <Box title="The offer"><div className="grid gap-3 sm:grid-cols-3">
        <Field label="What is issued"><Select value={f.cls} onChange={(e) => set({ cls: e.target.value })}><option value="">Choose</option>{d.classes.map((c) => <option key={c.name} value={c.name}>{c.name} shares of ₹{inr(c.face)}</option>)}</Select></Field>
        <Field label="Paid for in"><Select value={f.paid_in} onChange={(e) => set({ paid_in: e.target.value as Offer['paid_in'] })}><option value="money">Money</option><option value="asset">An asset the company gets</option><option value="loan">A loan the company owes</option></Select></Field>
        <Field label="Offered to"><Select value={f.to} onChange={(e) => set({ to: e.target.value as Offer['to'] })}><option value="new">New persons, or new and present ones</option><option value="members">Only present shareholders</option></Select></Field>
        {num('price', 'Price for each share ₹')}{text('article', 'Article that allows it', '8', 100)}
        <Field label="Letters and forms signed by"><Select value={f.by ?? ''} onChange={(e) => set({ by: Number(e.target.value) || null })}><option value="">Choose</option>{[...new Set([...d.directors, ...(f.by ? [f.by] : [])])].map((i) => <option key={i} value={i}>{d.people.find((p) => p.id === i)?.name}</option>)}</Select></Field>
        {day('opens', 'Offer opens')}{day('closes', 'Offer closes')}
        {cash ? text('bank', 'Separate bank account', 'Name, number and IFSC') : text('given', f.paid_in === 'loan' ? 'The loan, with its amount' : 'The asset', '', 300)}
        <div className="sm:col-span-3"><Field label={cash ? 'What the money is for, with the amount for each' : 'Why the company needs it'}><textarea rows={2} maxLength={5000} className={AREA} value={f.objects} onChange={(e) => set({ objects: e.target.value })} /></Field></div>
        <div className="sm:col-span-3">{tick('demat', 'The new shares are in demat form, without paper certificates')}</div></div></Box>
      {pref && <Box title="Terms of the preference shares"><div className="grid gap-3 sm:grid-cols-3">{num('rate', 'Dividend, % a year')}{day('redeem_on', 'To be redeemed on')}{text('redeem_how', 'How they are redeemed', 'at face value, out of profits')}{tick('cumulative', 'Dividend is cumulative')}{tick('participating', 'Shares in surplus profit')}{tick('convertible', 'Can become equity shares')}{f.convertible && text('convert', 'Terms of conversion, and their part of the equity after it', '', 500, true)}</div></Box>}
      <Box tight title="Persons who get the offer" side={can && <div className="flex gap-2"><Button type="button" size="sm" variant="outline" onClick={() => setWho({})}>New person</Button><Button type="button" size="sm" variant="outline" onClick={() => set({ lines: [...f.lines, { who: 0, shares: null, abroad: false, border: false }] })}><Plus className="h-3.5 w-3.5" /> Add a line</Button></div>}>
        {f.lines.length ? <div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className={TR}><th>Name</th><th>Shares</th><th className="text-right">Amount</th><th>Lives in</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody className={TD}>{f.lines.map((y, i) => <tr key={i} className="align-top">
          <td><Select required aria-label={`Person ${i + 1}`} className="min-w-44" value={y.who || ''} onChange={(e) => line(i, { who: Number(e.target.value) })}><option value="">Choose</option>{d.people.filter((p) => p.id === y.who || !f.lines.some((z) => z.who === p.id)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>{!!y.who && can && <button type="button" className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setWho({ id: y.who })}>PAN, address and other details</button>}</td>
          <td><Input aria-label={`Shares of person ${i + 1}`} inputMode="numeric" className="w-28" value={y.shares ?? ''} onChange={(e) => line(i, { shares: e.target.value || null })} /></td><td className="whitespace-nowrap pt-4 text-right tabular-nums">{price && Number(plain(y.shares)) ? rs(price * Number(plain(y.shares))) : ''}</td>
          <td><Select aria-label={`Where person ${i + 1} lives`} className="w-44" value={y.border ? 'border' : y.abroad ? 'abroad' : 'india'} onChange={(e) => line(i, { abroad: e.target.value !== 'india', border: e.target.value === 'border' })}><option value="india">India</option><option value="abroad">Another country</option><option value="border">A land border country</option></Select></td>
          <td className="text-right">{can && <Button type="button" size="icon" variant="ghost" aria-label={`Take out person ${i + 1}`} onClick={() => set({ lines: f.lines.filter((_, j) => j !== i) })}><Trash2 className="h-4 w-4" /></Button>}</td></tr>)}
          <tr className="font-semibold"><td>Total</td><td className="tabular-nums">{inr(sum)}</td><td className="whitespace-nowrap text-right tabular-nums">{price && sum ? rs(price * sum) : ''}</td><td /><td /></tr></tbody></table></div> : <p className="p-4 text-sm text-muted-foreground">Add a line for each person. At most 200 in a year.</p>}
        <div className="border-t border-border p-4"><Field label="What these persons have to do with the Directors"><Input maxLength={300} placeholder="Known to the Directors, and not related to them" value={f.link} onChange={(e) => set({ link: e.target.value })} /></Field></div></Box>
      <Box title="Valuation report"><div className="grid gap-3 sm:grid-cols-3">{text('valuer', 'Registered valuer', '', 200)}{text('valuer_no', 'Registration number', '', 60)}{text('valuer_address', 'Address of the valuer')}{num('value', 'Value of each share ₹')}{day('value_on', 'Value on', true)}{day('report_on', 'Date of the report', true)}{text('method', 'Method', 'net asset value method', 100)}</div></Box>
      <Box title="Promoters"><div className="grid gap-2 text-sm sm:grid-cols-3">{d.people.filter((p) => d.holder_ids.includes(p.id) || f.promoters.includes(p.id)).map((p) => <label key={p.id} className="flex items-start gap-2"><input type="checkbox" className="mt-0.5" checked={f.promoters.includes(p.id)} onChange={(e) => set({ promoters: e.target.checked ? [...f.promoters, p.id] : f.promoters.filter((i) => i !== p.id) })} /><span>{p.name}</span></label>)}</div><p className="mt-2 text-xs text-muted-foreground">For the table of shares before and after, which shows promoters apart from the others.</p></Box>
      <Refused e={save.error as Error | null} />
      {can && <div className="sticky bottom-0 z-10 flex items-center justify-end gap-3 border-t border-border bg-background py-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>}
    </fieldset></div>
    <div className="space-y-4"><Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box>
      {(d.book || d.stamp) && <Box title="The price"><Lines rows={[...(d.book ? [[`Book value, ${dmy(d.book.on)}`, rs(d.book.each)] as [string, string]] : []), ['Value in the report', rs(d.offer.value)], ['Price of the new shares', rs(d.offer.price)], ['Stamp duty, 0.005%', rs(d.stamp)]]} /></Box>}
      <Kept d={d} url={url} only={['value', 'other']} /></div></div>
    {who && <PersonForm cid={d.client} person={d.people.find((p) => p.id === who.id)} close={() => setWho(null)} saved={(id) => { if (!who.id) set({ lines: [...f.lines.filter((y) => y.who), { who: id, shares: null, abroad: false, border: false }] }) }} />}
  </div>
}

// ---- its meetings ------------------------------------------------------------------------------------------------------------------------------
const TOLD: Record<PlacePart, [string, string, string]> = { board: ['Approved', 'Not approved', 'Decision of the Board'], general: ['Passed', 'Not passed', 'Decision of the members'], allot: ['Shares allotted', 'Not allotted', 'Decision of the Board'] }

function Decision({ part, d, url }: { part: PlacePart; d: Placement; url: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const m = d[part], mark = d.marks[part], [a, b, title] = TOLD[part]
  const [passed, setPassed] = useState(m?.result !== 'lost')
  const [sure, setSure] = useState(false)
  const [undo, setUndo] = useState(false)
  const go = useMutation({ mutationFn: () => api(`${url}/${part}/decide`, { body: { really: sure, passed } }), onSuccess: async () => { setSure(false); await fresh() } })
  const what = { board: 'The offer stops here.', general: 'No offer letter can go.', allot: d.money.length ? 'The money has to be paid back.' : 'No share is issued.' }[part]
  const next = { board: 'Next, the members pass the special resolution.', general: 'Next, file Form MGT-14. Only then the offer letters can go.', allot: 'The register of members is written. Next, file Form PAS-3.' }[part]
  return <><Box title={title}>{mark ? <div className="space-y-3 text-sm"><p>{mark === 'lost' ? `${b}. ${what}` : `${a}. ${next}`}</p>{boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => setUndo(true)}>It was recorded by mistake</button>}</div>
    : !m ? <p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first.</p> : m.on > today() ? <p className="text-sm text-muted-foreground">The day of the meeting is still to come. Record it after that day.</p> : !d.can.approve ? <p className="text-sm text-muted-foreground">Someone with the approve permission records it.</p>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>{([[true, a], [false, b]] as const).map(([v, l]) => <label key={l} className="flex items-center gap-2"><input type="radio" name={`passed-${part}`} checked={passed === v} onChange={() => setPassed(v)} /> {l}</label>)}
      {!passed && <p className="text-muted-foreground">{what}</p>}
      <label className="flex items-start gap-2 border-t border-border pt-3"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The {part === 'general' ? 'members' : 'Board'} really decided this at the meeting of {dmy(m.on)}.</span></label><Button disabled={go.isPending}>{go.isPending ? 'Saving…' : part === 'allot' && passed ? 'Record the allotment' : 'Record'}</Button>{!m.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}<Refused e={go.error as Error | null} /></form>}</Box>
    {undo && <Undo url={`${url}/${part}/undo`} part={part} close={() => setUndo(false)} done={async () => { setUndo(false); await fresh() }} />}</>
}

function Undo({ url, part, close, done }: { url: string; part: PlacePart; close: () => void; done: () => void }) {
  const [reason, setReason] = useState('')
  const go = useMutation({ mutationFn: () => api(url, { body: { reason } }), onSuccess: done })
  return <Dialog title="Recorded by mistake" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p>{part === 'allot' ? 'The allotment in the register is cancelled, and stays there with the reason.' : 'The decision is taken back.'} A meeting already held stays as held.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={go.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={go.isPending}>Undo</Button></div></form></Dialog>
}

const Extracts = ({ d, m }: { d: Placement; m: SeatMeeting }) => <Extract name={d.name} by={d.directors.includes(d.offer.by ?? 0) ? d.offer.by : null} m={m} />
const MeetPapers = ({ d, m }: { d: Placement; m: SeatMeeting }) => <><Docs rows={m.papers} url={`/api/roc/meetings/${m.id}`} name={`${d.name} ${m.on}`} /><Extracts d={d} m={m} /></>

function Meeting({ part, d, url }: { part: 'board' | 'general'; d: Placement; url: string }) {
  const m = d[part], board = part === 'board', words = m?.told ?? d.words[part]
  const change = m && !m.held && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {!board && !d.marks.board && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">The Board decides first, and calls this meeting. You can put both on the agenda now, so that the notice is ready.</p>}
    <MeetingBox d={d} part={part} url={url} />
    <Box title={board ? 'Resolution' : 'Special resolution'} side={change}><Paras text={words.resolution} /></Box>
    {board ? <Box title="For the minutes"><Paras text={words.minutes} /></Box> : <Box title="Explanatory statement" side={change}><div className="space-y-4"><Paras text={words.note} />{d.facts.some((r) => r[1].includes('[')) && <p className="text-sm text-muted-foreground">What is marked below is typed under Details or Offer letters. Fill it in before the notice goes.</p>}<Grid rows={[['Particulars, rules 13 and 14', ''], ...d.facts]} /><div><p className="mb-2 text-sm font-medium">Shareholding before and after the issue</p><Grid rows={d.pattern} right={[1, 2, 3, 4]} /></div></div></Box>}
  </div><div className="space-y-4">
    <Decision part={part} d={d} url={url} />
    {m && <Box tight title="Papers of the meeting"><MeetPapers d={d} m={m} /></Box>}
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

// ---- offer letters -----------------------------------------------------------------------------------------------------------------------------
type Part = { d: Placement; url: string; edit: Editing; setDirty: (v: boolean) => void }

function Letters({ d, url, edit, setDirty }: Part) {
  const fresh = useFresh()
  const boss = useSuper()
  const [rows, setRows] = useState<Record<number, Sent>>(() => Object.fromEntries(d.sent.map((y) => [y.who, y])))
  const [touched, setTouched] = useState(false)
  const [ask, setAsk] = useState(false)
  const can = d.can.prepare && !d.gone && !!d.mgt14 && (!d.fixed || !!edit.why)
  const put = (who: number, x: Partial<Sent> | null) => { setTouched(true); setDirty(true); setRows((v) => { const n = { ...v }; if (x === null) delete n[who]; else n[who] = { ...(n[who] ?? { who, on: '', how: 'Email' }), ...x }; return n }) }
  const save = useMutation({ mutationFn: () => api(`${url}/sent`, { method: 'PUT', body: { rows: d.offer.lines.filter((y) => rows[y.who]?.on).map((y) => rows[y.who]), edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); await fresh() } })
  const open = useMutation({ mutationFn: () => api(`${url}/withdraw`, { method: 'DELETE' }), onSuccess: fresh })
  const name = (i: number) => d.people.find((p) => p.id === i)
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {!d.mgt14 && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">A letter can go only after the members pass the special resolution and Form MGT-14 is filed. You can read the letters before that, under Documents.</p>}
    <Box tight title="Offer letters, Form PAS-4">{d.offer.lines.length ? <><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className={TR}><th>No.</th><th>To</th><th className="text-right">Shares</th><th>Sent on</th><th>How</th></tr></thead><tbody className={TD}>{d.offer.lines.map((y, i) => { const r = rows[y.who]; return <tr key={y.who}><td>{i + 1}</td><td>{name(y.who)?.name}<span className="block text-xs text-muted-foreground">{name(y.who)?.email || 'No email yet'}</span></td><td className="text-right tabular-nums">{inr(y.shares ?? 0)}</td>
      <td>{can ? <Input type="date" aria-label={`Letter ${i + 1} sent on`} className="w-40" min={d.mgt14!} max={today()} value={r?.on ?? ''} onChange={(e) => put(y.who, e.target.value ? { on: e.target.value } : null)} /> : r ? dmy(r.on) : 'Not yet'}</td><td>{can ? <Select aria-label={`How letter ${i + 1} went`} className="w-40" disabled={!r} value={r?.how ?? 'Email'} onChange={(e) => put(y.who, { how: e.target.value })}>{['Email', 'By hand', 'Post or courier'].map((h) => <option key={h}>{h}</option>)}</Select> : r?.how}</td></tr> })}</tbody></table></div>
      {can && <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border p-4"><Refused e={save.error as Error | null} /><Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save what was sent'}</Button></div>}</> : <p className="p-4 text-sm text-muted-foreground">Add the persons under Details first.</p>}</Box>
    <Asks key={edit.round} d={d} url={url} edit={edit} setDirty={setDirty} />
  </div><div className="space-y-4">
    <Box tight title="Papers"><Docs rows={d.papers.filter((p) => p.group === 'Offer')} url={url} name={d.name} off={touched} /></Box>
    <Box title="The offer is"><div className="space-y-3 text-sm"><Lines rows={[['Open from', d.offer.opens ? dmy(d.offer.opens) : ''], ['Until', d.offer.closes ? dmy(d.offer.closes) : ''], ...(d.letters_by ? [['Letters to go by', dmy(d.letters_by)] as [string, string]] : [])]} />
      {d.gone ? boss && !d.back.length && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => open.mutate()}>It was withdrawn by mistake</button> : d.marks.general === 'passed' && !d.fixed && d.can.approve && <Button size="sm" variant="outline" onClick={() => setAsk(true)}>Withdraw the offer</Button>}<Refused e={open.error as Error | null} /></div></Box>
    <Box title="Not allowed"><p className="text-sm">No advertisement, social media post or agent may tell the public about the offer. A person who did not get a letter cannot apply.</p></Box>
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
    {ask && <Withdraw d={d} url={url} close={() => setAsk(false)} />}
  </div>
}

function Withdraw({ d, url, close }: { d: Placement; url: string; close: () => void }) {
  const fresh = useFresh()
  const [on, setOn] = useState(today())
  const [why, setWhy] = useState('')
  const go = useMutation({ mutationFn: () => api(`${url}/withdraw`, { body: { on, why } }), onSuccess: async () => { close(); await fresh() } })
  return <Dialog title="Withdraw the offer?" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}><p>No shares are issued. {d.money.length ? 'The money that came has to be paid back to the same bank accounts.' : 'After that, the company can make a new offer.'}</p><Field label="Date"><Input required type="date" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field><Field label="Reason"><Input required minLength={3} maxLength={500} value={why} onChange={(e) => setWhy(e.target.value)} /></Field><Refused e={go.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={go.isPending}>Withdraw</Button></div></form></Dialog>
}

const ROWS: [Exclude<keyof YearNums, 'fy'>, string][] = [['pbt', 'Profit before tax'], ['pat', 'Profit after tax'], ['dividend', 'Dividend'], ['interest', 'Interest paid'], ['capital', 'Share capital'], ['reserves', 'Reserves'], ['borrowings', 'Borrowings'], ['others', 'Trade payables and others'], ['fixed', 'Fixed assets'], ['stock', 'Stock'], ['receivables', 'Trade receivables and others'], ['cash', 'Cash and bank']]

/** What only the offer letter asks: questions in words, and the figures of three years. */
function Asks({ d, url, edit, setDirty }: Part) {
  const fresh = useFresh()
  const boss = useSuper()
  const empty = (l: PlaceLetter): PlaceLetter => ({ ...l, years: d.years.map((y) => l.years.find((z) => z.fy === y.fy) ?? { fy: y.fy }).concat(l.years.filter((z) => !d.years.some((y) => y.fy === z.fy))).slice(0, 3) })
  const [f, setF] = useState(() => empty(d.letter))
  const [touched, setTouched] = useState(false)
  const [said, setSaid] = useState('')
  const can = d.can.prepare && (!d.letters_fixed || (boss && !!edit.why))
  const set = (x: Partial<PlaceLetter>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const ans = (k: string, v: string) => set({ answers: { ...f.answers, [k]: v } })
  const nums = (y: YearNums) => Object.fromEntries(Object.entries(y).map(([k, v]) => [k, k === 'fy' ? v : plain(v)]))
  const save = useMutation({ mutationFn: () => api(`${url}/letter`, { method: 'PUT', body: { ...f, years: f.years.map(nums), edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); setSaid('Saved.'); await fresh() } })
  const left = d.asks.filter((a) => !f.answers[a.key]?.trim()).length, known = d.years.some((y) => Object.keys(y).length > 1)
  return <Box title="What the letter asks" side={<Badge tone={left ? 'medium' : 'high'}>{left ? `${left} to answer` : 'Answered'}</Badge>}><fieldset disabled={!can} className="min-w-0 space-y-4">
    {d.letters_fixed && !edit.why && <p className="text-sm text-muted-foreground">A letter is sent, so these stay as they were sent. A Super Admin can edit them.</p>}
    <div className="grid gap-3 sm:grid-cols-2"><Field label="Phone for the offer"><Input maxLength={60} value={f.phone} onChange={(e) => set({ phone: e.target.value })} /></Field><Field label="Website, if any"><Input maxLength={200} value={f.website} onChange={(e) => set({ website: e.target.value })} /></Field></div>
    {d.asks.map((a) => <div key={a.key} className="flex items-end gap-2"><div className="min-w-0 flex-1"><Field label={a.ask}><textarea rows={f.answers[a.key]?.length > 90 ? 3 : 1} maxLength={2000} className={AREA} placeholder={a.hint} value={f.answers[a.key] ?? ''} onChange={(e) => ans(a.key, e.target.value)} /></Field></div>{can && a.hint.startsWith('None') && !f.answers[a.key] && <Button type="button" size="sm" variant="outline" className="mb-2" aria-label={`None, ${a.ask}`} onClick={() => ans(a.key, 'None')}>None</Button>}</div>)}
    {f.years.length > 0 && <div className="space-y-2"><div className="flex flex-wrap items-center justify-between gap-2"><p className="text-sm font-medium">Figures of the last {f.years.length === 1 ? 'year' : `${f.years.length} years`}, in ₹</p>{known && can && <Button type="button" size="sm" variant="outline" onClick={() => set({ years: f.years.map((y) => { const z = d.years.find((v) => v.fy === y.fy); return { ...Object.fromEntries(Object.entries(z ?? {}).filter(([, v]) => v !== null)), ...Object.fromEntries(Object.entries(y).filter(([, v]) => v !== null && v !== '')), fy: y.fy } }) })}>Bring in from the annual filing</Button>}</div>
      <div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className="text-left text-xs text-muted-foreground [&>th]:p-1 [&>th]:font-medium"><th />{f.years.map((y) => <th key={y.fy}>FY {y.fy}</th>)}</tr></thead><tbody className="[&_td]:p-1">{ROWS.map(([k, l]) => <tr key={k}><td className="whitespace-nowrap pr-3">{l}</td>{f.years.map((y, i) => <td key={y.fy}><Input aria-label={`${l}, ${y.fy}`} inputMode="decimal" className="min-w-28 text-right" value={y[k] ?? ''} onChange={(e) => set({ years: f.years.map((z, j) => (j === i ? { ...z, [k]: e.target.value } : z)) })} /></td>)}</tr>)}</tbody></table></div><p className="text-xs text-muted-foreground">As in the audited accounts. What is brought in fills only the empty boxes. Look at each figure.</p></div>}
    <Refused e={save.error as Error | null} />
    {can && <div className="flex items-center justify-end gap-3">{touched ? <span className="text-sm text-muted-foreground">Not saved yet</span> : said && <span className="text-sm text-muted-foreground">{said}</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save the answers'}</Button></div>}</fieldset></Box>
}

// ---- money and allotment -----------------------------------------------------------------------------------------------------------------------
function Money({ d, url, edit, setDirty }: Part) {
  const fresh = useFresh()
  const first = d.sent[0]?.who ?? 0
  const [rows, setRows] = useState<Receipt[]>(d.money)
  const [touched, setTouched] = useState(false)
  const can = d.can.prepare && d.cash && d.sent.length > 0 && (!d.fixed || !!edit.why), m = d.allot, words = m?.told ?? d.words.allot
  const change = (x: Receipt[]) => { setTouched(true); setDirty(true); setRows(x) }
  const line = (i: number, x: Partial<Receipt>) => change(rows.map((y, j) => (j === i ? { ...y, ...x } : y)))
  const save = useMutation({ mutationFn: () => api(`${url}/money`, { method: 'PUT', body: { rows: rows.map((y) => ({ ...y, amount: plain(y.amount) })), edit_reason: edit.why } }), onSuccess: async () => { setTouched(false); setDirty(false); edit.end(); await fresh() } })
  const name = (i: number) => d.people.find((p) => p.id === i)?.name
  const due = (i: number) => { const y = d.offer.lines.find((z) => z.who === i); return y && d.offer.price ? String(Number(y.shares) * Number(d.offer.price)) : '' }
  const sum = rows.reduce((a, y) => a + (Number(plain(y.amount)) || 0), 0)
  const mark = (v: boolean, yes: string, no: string) => <Badge tone={v ? 'high' : 'low'}>{v ? yes : no}</Badge>
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    {d.cash ? <Box tight title="Money received" side={can && <Button size="sm" variant="outline" onClick={() => { const who = d.sent.find((y) => !rows.some((r) => r.who === y.who))?.who ?? first; change([...rows, { who, on: today(), amount: due(who), own: true, signed: true, ref: '' }]) }}><Plus className="h-3.5 w-3.5" /> Add</Button>}>
      {rows.length ? <div className="relative overflow-x-auto"><table className={cn('w-full text-sm', can && '[&_td]:!px-2 [&_th]:!px-2')}><thead><tr className={TR}><th>From</th><th>Received on</th><th className={can ? '' : 'text-right'}>Amount ₹</th><th>Bank reference</th><th>Own bank account</th><th>Part B signed</th>{can && <th><span className="sr-only">Actions</span></th>}</tr></thead><tbody className={TD}>{rows.map((y, i) => <tr key={i}>{can ? <>
        <td><Select aria-label={`Payment ${i + 1}, from`} className="min-w-28" value={y.who} onChange={(e) => line(i, { who: Number(e.target.value) })}>{d.sent.map((s) => <option key={s.who} value={s.who}>{name(s.who)}</option>)}</Select></td><td><Input type="date" aria-label={`Payment ${i + 1}, received on`} className="w-36" max={today()} value={y.on} onChange={(e) => line(i, { on: e.target.value })} /></td><td><Input aria-label={`Payment ${i + 1}, amount`} inputMode="decimal" className="w-26 text-right" value={y.amount} onChange={(e) => line(i, { amount: e.target.value })} /></td><td><Input aria-label={`Payment ${i + 1}, reference`} maxLength={60} className="w-24" value={y.ref} onChange={(e) => line(i, { ref: e.target.value })} /></td>
        <td><input type="checkbox" aria-label={`Payment ${i + 1}, from the own bank account`} checked={y.own} onChange={(e) => line(i, { own: e.target.checked })} /></td><td><input type="checkbox" aria-label={`Payment ${i + 1}, Part B signed`} checked={y.signed} onChange={(e) => line(i, { signed: e.target.checked })} /></td><td><Button size="icon" variant="ghost" aria-label={`Take out payment ${i + 1}`} onClick={() => change(rows.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></Button></td></>
        : <><td>{name(y.who)}</td><td className="whitespace-nowrap">{dmy(y.on)}</td><td className="text-right tabular-nums">{inr(y.amount)}</td><td>{y.ref}</td><td>{mark(y.own, 'Yes', 'No')}</td><td>{mark(y.signed, 'Signed', 'Not yet')}</td></>}</tr>)}<tr className="font-semibold"><td>Total</td><td /><td className="text-right tabular-nums">{inr(sum)}</td><td colSpan={can ? 4 : 3} className="font-normal text-muted-foreground">{d.total ? `of ${rs(d.total)}` : ''}</td></tr></tbody></table></div>
        : <p className="p-4 text-sm text-muted-foreground">{d.sent.length ? 'No money recorded yet. It comes by bank, from the own account of each person, never in cash.' : 'Record first which offer letters were sent.'}</p>}
      {can && <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border p-4"><Refused e={save.error as Error | null} />{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save the money'}</Button></div>}</Box>
      : <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">No money comes for these shares. They are issued for {d.offer.given || 'what the company gets'}.</p>}
    {d.refunds && <Refunds key={d.back.length} d={d} url={url} />}
    {!d.gone && <><MeetingBox d={d} part="allot" url={url} />
      <Box title="Resolution of the allotment" side={m && !m.held && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>}><Paras text={words.resolution} /></Box></>}
    {d.rows.length > 0 && !d.gone && d.marks.allot !== 'lost' && <Box tight title={d.marks.allot ? 'New shares' : 'New shares, as they will be numbered'}><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className={TR}><th>Name</th><th>Folio</th><th className="text-right">Shares</th><th>Share numbers</th><th>Certificate</th></tr></thead><tbody className={TD}>{d.rows.map((r) => <tr key={r.to}><td>{r.who}</td><td>{r.folio}</td><td className="text-right tabular-nums">{inr(r.shares)}</td><td>{r.nos || 'In demat'}</td><td>{r.cert && `No. ${r.cert}`}</td></tr>)}</tbody></table></div></Box>}
  </div><div className="space-y-4">
    {!d.gone && <Decision part="allot" d={d} url={url} />}
    {m && <Box tight title="Papers of the meeting"><MeetPapers d={d} m={m} /></Box>}
    {d.cash && d.allot_by && !d.marks.allot && <Box title="Dates"><Lines rows={[['Allot by', dmy(d.allot_by)], ['If not, pay back by', d.back_by ? dmy(d.back_by) : ''], ['After that, interest', '12% a year']]} /></Box>}
    <Kept d={d} url={url} only={['apply', 'bank']} />
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
  </div>
}

function Refunds({ d, url }: { d: Placement; url: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const who = [...new Set(d.money.map((y) => y.who))]
  const [rows, setRows] = useState<Record<number, Back>>(() => Object.fromEntries(d.back.map((y) => [y.who, y])))
  const [touched, setTouched] = useState(false)
  const put = (i: number, x: Partial<Back>) => { setTouched(true); setRows((v) => ({ ...v, [i]: { ...(v[i] ?? { who: i, on: '', ref: '' }), ...x } })) }
  const save = useMutation({ mutationFn: () => api(`${url}/back`, { method: 'PUT', body: { rows: who.map((i) => rows[i]).filter((y) => y?.on) } }), onSuccess: async () => { setTouched(false); await fresh() } })
  const all = who.every((i) => d.back.some((y) => y.who === i)), can = d.can.prepare && (!all || boss)
  return <Box tight title="Money paid back" side={d.back_by && !all && <span className="text-xs text-muted-foreground">By {dmy(d.back_by)}</span>}><div className="relative overflow-x-auto"><table className="w-full text-sm"><thead><tr className={TR}><th>To</th><th className="text-right">Amount</th><th className="text-right">Interest</th><th>Paid on</th><th>Bank reference</th></tr></thead><tbody className={TD}>{who.map((i) => <tr key={i}><td>{d.people.find((p) => p.id === i)?.name}</td><td className="text-right tabular-nums">{rs(d.money.filter((y) => y.who === i).reduce((a, y) => a + Number(y.amount), 0))}</td><td className="text-right tabular-nums">{Number(d.interest[i]) ? rs(d.interest[i]) : 'None'}</td><td>{can ? <Input type="date" aria-label="Paid back on" className="w-40" max={today()} value={rows[i]?.on ?? ''} onChange={(e) => put(i, { on: e.target.value })} /> : rows[i] ? dmy(rows[i].on) : ''}</td><td>{can ? <Input aria-label="Reference of the payment back" maxLength={60} className="w-36" value={rows[i]?.ref ?? ''} onChange={(e) => put(i, { ref: e.target.value })} /> : rows[i]?.ref}</td></tr>)}</tbody></table></div>
    <div className="flex flex-wrap items-center justify-between gap-3 border-t border-border p-4"><p className="text-xs text-muted-foreground">Interest is counted up to the day it is paid, or today.</p>{can && <Button disabled={!touched || save.isPending} onClick={() => save.mutate()}>Save</Button>}<Refused e={save.error as Error | null} /></div></Box>
}

// ---- documents and forms -----------------------------------------------------------------------------------------------------------------------
function Documents({ d, url }: { d: Placement; url: string }) {
  const meet = (m: SeatMeeting | null) => m && <Box key={m.id} tight title={`${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}`}><MeetPapers d={d} m={m} /></Box>
  return <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><div className="space-y-4">{meet(d.board)}{meet(d.general)}{meet(d.allot)}{!d.board && !d.general && <Box title="Meetings"><p className="text-sm text-muted-foreground">Put it on the agenda of a meeting first. Then its notice, minutes and extract come here.</p></Box>}<Kept d={d} url={url} /></div>
    <div className="space-y-4">{[...new Set(d.papers.map((p) => p.group))].map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}{d.certs && <Certificates d={d} />}</div></div>
}

function Certificates({ d }: { d: Placement }) {
  const fresh = useFresh()
  const boss = useSuper()
  const get = useSave()
  const [on, setOn] = useState(today())
  const c = d.certs!
  const give = useMutation({ mutationFn: (undo: boolean) => (undo ? api(`/api/roc/clients/${d.client}/done/${c.key}`, { method: 'DELETE' }) : api(`/api/roc/clients/${d.client}/done`, { method: 'PUT', body: { key: c.key, on } })), onSuccess: fresh })
  return <Box tight title="Share certificates, Form SH-1"><ul className="divide-y divide-border text-sm">{d.certificates.map((x) => <li key={x.no} className="flex items-start justify-between gap-3 px-4 py-2.5"><div><p className="font-medium">No. {x.no}, {x.who}</p><p className="text-xs text-muted-foreground">{inr(x.shares)} shares, {x.nos}</p></div><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `/api/roc/clients/${d.client}/certificate.pdf?cls=${encodeURIComponent(x.cls)}&no=${encodeURIComponent(x.no)}`, name: `Share certificate ${x.no} ${d.name}.pdf` })}><Download className="h-3.5 w-3.5" /> PDF</Button></li>)}</ul>
    <div className="space-y-2 border-t border-border p-4 text-sm">{c.done ? <p>Given on {dmy(c.done.on)}. {boss && <button type="button" className="cursor-pointer text-primary hover:underline" disabled={give.isPending} onClick={() => give.mutate(true)}>Take this mark away</button>}</p> : <><p className="text-muted-foreground">To be given by {dmy(c.by)}, signed by two Directors{d.stamp ? `, with stamp duty of ${rs(d.stamp)} on the issue` : ''}.</p>{d.can.prepare && <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); give.mutate(false) }}><Field label="Given on"><Input required type="date" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field><Button disabled={give.isPending}>Mark as given</Button></form>}</>}<Refused e={(give.error ?? get.error) as Error | null} /></div></Box>
}

function Forms({ d, url }: { d: Placement; url: string }) {
  const get = useSave()
  return <div className="space-y-5"><div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">Copy these into the forms on the MCA site. The app does not file, sign or pay.</p><Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/forms.xlsx`, name: `MGT-14 and PAS-3 ${d.name}.xlsx` })}><Download className="h-3.5 w-3.5" /> Excel</Button></div><Refused e={get.error as Error | null} />
    {d.forms.map((f) => <div key={f.part} className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-[1fr_21rem]"><FormRows title={f.title} rows={f.rows} /><div className="space-y-4">
      <FileIt d={d} f={f} wait={f.part === 'general' ? 'After the special resolution is recorded. The form is filed before any offer letter goes.' : 'After the allotment is recorded. The form is due within 15 days. If it is late, the penalty is ₹1,000 a day.'} />
      <Box title="Keep ready as PDF"><ul className="list-disc space-y-1 pl-4 text-sm">{f.need.map((x) => <li key={x}>{x}</li>)}</ul></Box></div></div>)}
    <div className="grid items-start gap-4 [&>*]:min-w-0 lg:grid-cols-2"><Box title="After that"><Lines rows={d.later.map((x) => [x[0], x[1]] as [string, string])} /></Box><Kept d={d} url={url} only={['mgt14', 'pas3']} /></div></div>
}
