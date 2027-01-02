import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowLeft, Check, Download } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Deal, FairIn, Transfer } from '@/lib/rocWork'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, AddPaper, EditLine, EditPassed, type Editing, Field, Lines, Papers, PersonForm, Remove, Tabs, gone, useEditing, useFresh, useSave, useSuper } from './shared'
import { Box, Checks, Docs, Say } from './yearParts'

const TABS = [['steps', 'Steps'], ['details', 'Details'], ['board', 'Board meeting'], ['documents', 'Documents'], ['after', 'After approval']] as const
type Tab = (typeof TABS)[number][0]
const FAIR: [keyof FairIn, string][] = [['a', 'Assets, other than the three below, less income-tax paid ₹'], ['b', 'Jewellery and art, market price ₹'], ['c', 'Shares and securities, fair value ₹'], ['d', 'Land and buildings, stamp duty value ₹'], ['l', 'Liabilities, without capital and reserves ₹']]
const plain = (v: string | number | null) => (v === null ? null : String(v).replace(/[,\s₹]/g, '') || null)

export function RocTransferPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<Transfer>({ queryKey: ['roc-transfer', id], queryFn: () => api(`/api/roc/transfers/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the transfer, and choosing another company there leaves it
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav('/roc/compliances?work=transfer')
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Share transfer" /><Refused e={error as Error | null} /></div>
  return <Loaded key={d.id} d={d} />
}

function Loaded({ d }: { d: Transfer }) {
  const nav = useNavigate()
  const get = useSave()
  const [q, setQ] = useSearchParams()
  const tab: Tab = TABS.find(([k]) => k === q.get('tab') && (k !== 'after' || d.decided === 'approved'))?.[0] ?? 'steps'
  const [dirty, setDirty] = useState(false)
  const [leave, setLeave] = useState<Tab | null>(null)
  const edit = useEditing()
  const go = (t: string) => { setDirty(false); setLeave(null); setQ({ tab: t }, { replace: true }); window.scrollTo(0, 0) }
  const url = `/api/roc/transfers/${d.id}`
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title={d.how === 'After a death' ? 'Shares after a death' : d.how === 'Gift' ? 'Gift of shares' : 'Share transfer'} about={`${d.title}, ${d.name}`}>
        <Button variant="outline" onClick={() => nav('/roc/compliances?work=transfer')}><ArrowLeft className="h-4 w-4" /> All share transfers</Button>
        <Badge tone={d.decided === 'refused' ? 'low' : !d.state.open || d.decided ? 'high' : d.state.late ? 'low' : 'medium'}>{d.decided ? `${d.decided === 'approved' ? 'Approved' : 'Refused'} on ${dmy(d.decided_on!)}` : 'Open'}</Badge>
        {d.locked && !edit.why && <EditPassed go={(why) => { edit.start(why); go(tab === 'board' && d.decided === 'refused' ? 'board' : 'details') }} />}
        <Remove of={d.delete} what="this share transfer" url={url} info={gone(d.delete)} after={() => nav('/roc/compliances?work=transfer', { replace: true })} />
        <Button disabled={get.isPending || dirty} title={dirty ? 'Save first' : undefined} onClick={() => get.mutate({ url: `${url}/papers.zip`, name: `Share transfer ${d.name}.zip` })}><Download className="h-4 w-4" /> All documents</Button>
      </Head>
      <Tabs label="Parts of the share transfer" tabs={TABS.filter(([k]) => k !== 'after' || d.decided === 'approved')} at={tab} go={(t) => (dirty && t !== tab ? setLeave(t) : go(t))} />
      <Refused e={get.error as Error | null} />
      <EditLine edit={edit} of={d.edited} stop={() => setDirty(false)} />
      {d.cancelled && !d.decided && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">The approval was recorded and then cancelled: {d.cancelled}</p>}
      {tab === 'steps' && <Steps d={d} go={go} />}
      {tab === 'details' && <Details key={`${d.locked} ${edit.round}`} edit={edit} d={d} url={url} setDirty={setDirty} />}
      {tab === 'board' && <Board key={`${d.decided} ${edit.round}`} edit={edit} d={d} url={url} go={go} />}
      {tab === 'documents' && <Documents d={d} url={url} />}
      {tab === 'after' && d.decided === 'approved' && <After d={d} url={url} />}
      {leave && <Dialog title="Leave without saving?" close={() => setLeave(null)}><p className="text-sm">What you typed here is not saved yet.</p><div className="mt-4 flex justify-end gap-2"><Button variant="outline" onClick={() => setLeave(null)}>Stay here</Button><Button variant="danger" onClick={() => go(leave)}>Leave</Button></div></Dialog>}
    </div>
  )
}

function Steps({ d, go }: { d: Transfer; go: (t: string) => void }) {
  return <div className="space-y-4">
    <Box tight title="What to do"><ol className="divide-y divide-border">{d.steps.map((s, i) => <li key={s.text} className="flex items-start gap-3 px-4 py-3 text-sm"><span className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-semibold', s.done ? 'bg-success/15 text-success' : s.late ? 'bg-danger/15 text-danger' : 'bg-muted text-muted-foreground')}>{s.done ? <Check aria-label="Done" className="h-3.5 w-3.5" /> : i + 1}</span>
      <div className="min-w-0 flex-1"><p className="font-medium">{s.text}</p><p className="text-xs text-muted-foreground">{s.note}{s.by && !s.done && <span className={cn(s.late && 'text-danger')}>{s.note && '. '}Last date {dmy(s.by)}</span>}</p></div>{(s.tab !== 'after' || d.decided === 'approved') && <Button size="sm" variant="outline" onClick={() => go(s.tab)}>Open</Button>}</li>)}</ol></Box>
    <div className="grid items-start gap-4 lg:grid-cols-2">
      {d.holders.length > 0 && <Box tight title="Before and after"><Holders d={d} /></Box>}
      <Box title="Checks"><Checks rows={d.checks} /></Box></div>
    <p className="text-xs text-muted-foreground">No separate form goes to the Registrar for a share transfer. It is shown in the annual return, and the app puts it there.</p>
  </div>
}

const Holders = ({ d }: { d: Transfer }) => <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th>Shareholder</th><th className="text-right">Before</th><th className="text-right">After</th><th className="text-right">Part</th></tr></thead><tbody className="divide-y divide-border [&_td]:px-4 [&_td]:py-2 [&_td+td]:text-right [&_td+td]:tabular-nums">{d.holders.map(([n, a, b, c]) => <tr key={n} className={a !== b ? 'font-medium' : ''}><td>{n}</td><td>{inr(a)}</td><td>{inr(b)}</td><td>{c}</td></tr>)}</tbody></table></div>

function Details({ d, edit, url, setDirty }: { d: Transfer; edit: Editing; url: string; setDirty: (v: boolean) => void }) {
  const fresh = useFresh()
  const [f, setF] = useState<Deal>(d.deal)
  const [said, setSaid] = useState('')
  const [who, setWho] = useState<null | { side?: 'giver' | 'to'; id?: number }>(null)
  const [touched, setTouched] = useState(false)
  const can = d.can.prepare && (!d.locked || !!edit.why), dead = f.how === 'transmission', sale = f.how === 'transfer'
  const set = (x: Partial<Deal>) => { setSaid(''); setTouched(true); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const save = useMutation({
    mutationFn: () => api(url, { method: 'PUT', body: { ...f, shares: plain(f.shares), price: plain(f.price), stamp: plain(f.stamp), fair: f.fair && { on: f.fair.on, ...Object.fromEntries(FAIR.map(([k]) => [k, plain(f.fair![k]) ?? '0'])) }, edit_reason: edit.why } }),
    onSuccess: async () => { const r = await api<Transfer>(url); await fresh(); setF(r.deal); setTouched(false); setDirty(false); edit.end(); setSaid('Saved.') },
  })
  const text = (k: keyof Deal, label: string, more: { num?: boolean; place?: string; wide?: boolean; max?: number } = {}) => <Field label={label} wide={more.wide}><Input inputMode={more.num ? 'decimal' : undefined} maxLength={more.max ?? 300} placeholder={more.place} value={(f[k] as string | number | null) ?? ''} onChange={(e) => set({ [k]: e.target.value } as Partial<Deal>)} /></Field>
  const day = (k: keyof Deal, label: string, ahead = false) => <Field label={label}><Input type="date" max={ahead ? undefined : today()} value={(f[k] as string | null) ?? ''} onChange={(e) => set({ [k]: e.target.value || null } as Partial<Deal>)} /></Field>
  const pick = (k: keyof Deal, label: string, opts: [string, string][]) => <Field label={label}><Select value={(f[k] as string | null) ?? ''} onChange={(e) => set({ [k]: e.target.value || null } as Partial<Deal>)}><option value="">Choose</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
  const person = (side: 'giver' | 'to', label: string) => <div><Field label={label}><Select value={f[side] ?? ''} onChange={(e) => (e.target.value === 'new' ? setWho({ side }) : set({ [side]: Number(e.target.value) || null }))}><option value="">Choose</option>{d.people.filter((p) => side === 'to' || p.folio || p.id === f[side]).map((p) => <option key={p.id} value={p.id}>{p.name}{p.folio ? `, folio ${p.folio}` : ''}</option>)}{side === 'to' && <option value="new">Add someone new…</option>}</Select></Field>{f[side] && can && <button type="button" className="mt-1 cursor-pointer text-xs text-primary hover:underline" onClick={() => setWho({ id: f[side]! })}>Name, PAN, address and other details</button>}</div>
  const fair = f.fair, setFair = (x: Partial<FairIn>) => set({ fair: { ...(fair ?? { on: null, a: '0', b: '0', c: '0', d: '0', l: '0' }), ...x } })
  return <div className="space-y-4"><Said text={said} />
    {d.locked && !edit.why && <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">It is passed and recorded. Press Edit above to change it. </p>}
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_21rem]"><fieldset disabled={!can} className="min-w-0 space-y-4">
      <Box title="The shares"><div className="grid gap-3 sm:grid-cols-3">
        <Field label="Type"><Select value={f.how} onChange={(e) => set({ how: e.target.value as Deal['how'] })}><option value="transfer">Sale</option><option value="gift">Gift</option><option value="transmission">After the death of a shareholder</option></Select></Field>{person('giver', dead ? 'Shareholder who died' : 'From')}{person('to', dead ? 'Who claims the shares' : 'To')}
        <Field label="Class of shares"><Select value={f.cls} onChange={(e) => set({ cls: e.target.value })}><option value="">Choose</option>{d.classes.map((c) => <option key={c}>{c}</option>)}</Select></Field>{text('shares', 'Number of shares', { num: true })}{text('nos', 'Share numbers. Left empty, the first ones', { place: d.numbers.nos })}
        {sale && text('price', 'Price for all the shares ₹', { num: true })}{f.how === 'gift' && text('relation', 'The receiver is the giver’s', { place: 'daughter', max: 100 })}{pick('abroad', dead ? 'Does the claimant live outside India?' : 'Does either live outside India?', [['no', 'No'], ['yes', 'Yes']])}
        <label className="flex items-start gap-2 text-sm sm:col-span-3"><input type="checkbox" className="mt-0.5" checked={f.endorse} onChange={(e) => set({ endorse: e.target.checked })} /><span>Write it on the back of the old certificate, without a new one<span className="block text-xs text-muted-foreground">Only when all the shares of the certificate go to the same person.</span></span></label></div></Box>
      {dead ? <Box title="Death and claim"><div className="grid gap-3 sm:grid-cols-3">{day('died_on', 'Date of death')}{day('claim_on', 'Claim received on')}{pick('claims_as', 'Claims as', [['nominee', 'Nominee, form SH-13'], ['executor', 'Executor or administrator'], ['heir', 'Legal heir']])}{text('proof', 'Proof of the right, with its number and date', { wide: true, place: 'Succession certificate no. … dated …' })}</div></Box> : <>
        <Box title="Offer to the other shareholders"><div className="grid gap-3 sm:grid-cols-3">{pick('offer', 'Do the articles ask for it?', [['yes', 'Yes'], ['no', 'No']])}{f.offer === 'yes' && <>{text('article', 'Which article', { place: 'article 12', max: 100 })}{day('offer_on', 'Offer sent on')}{day('reply_by', 'Reply by', true)}{day('replied_on', 'All gave up their right on')}</>}</div></Box>
        <Box title="Form SH-4"><div className="grid gap-3 sm:grid-cols-3">{day('sh4_date', 'Signed on')}{day('sh4_received', 'Received by the Company on')}{text('stamp', 'Stamp duty ₹', { num: true, place: sale && d.stamp ? inr(d.stamp) : '' })}{pick('stamp_how', 'Paid by', [['e-stamp', 'E-stamp'], ['share transfer stamps', 'Share transfer stamps']])}{text('stamp_no', 'E-stamp number', { max: 60 })}{text('witness', 'Witness, name and address')}</div></Box>
        <Box title="Fair value, for income tax" side={can && d.accounts && <Button type="button" size="sm" variant="outline" onClick={() => setFair({ on: d.accounts!.on, a: d.accounts!.a, l: d.accounts!.l })}>Take from the accounts of {d.accounts.fy}</Button>}>{fair ? <div className="space-y-3"><div className="grid gap-3 sm:grid-cols-2"><Field label="Figures of which day"><Input type="date" value={fair.on ?? ''} onChange={(e) => setFair({ on: e.target.value || null })} /></Field>{FAIR.map(([k, l]) => <Field key={k} label={l}><Input inputMode="decimal" value={Number(fair[k]) === 0 ? '' : (fair[k] ?? '')} placeholder="0" onChange={(e) => setFair({ [k]: e.target.value })} /></Field>)}</div>
          <p className="text-xs text-muted-foreground">Move land, shares and jewellery out of the assets and type them at their market value. The rule asks for the figures of the day of the transfer.</p>{can && <button type="button" className="cursor-pointer text-xs text-primary hover:underline" onClick={() => set({ fair: null })}>Take the fair value out</button>}</div> : <div className="space-y-2 text-sm"><p className="text-muted-foreground">A price under the fair value is taxed for the seller and the buyer. The working follows rule 57.</p>{can && <Button type="button" size="sm" variant="outline" onClick={() => setFair({})}>Type the figures</Button>}</div>}</Box></>}
      <Box title="Letters of the Company"><div className="grid gap-3 sm:grid-cols-3"><Field label="Signed by"><Select value={f.by ?? ''} onChange={(e) => set({ by: Number(e.target.value) || null })}><option value="">Choose</option>{[...new Set([...d.directors, ...(f.by ? [f.by] : [])])].map((i) => <option key={i} value={i}>{d.people.find((p) => p.id === i)?.name}</option>)}</Select></Field></div></Box>
      <Refused e={save.error as Error | null} />
      {can && <div className="sticky bottom-0 flex items-center justify-end gap-3 border-t border-border bg-background py-3"><div className="flex items-center gap-3">{touched && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!touched || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div></div>}
    </fieldset><div className="space-y-4"><Box title="Checks" side={touched && <span className="text-xs text-muted-foreground">As saved last</span>}><Checks rows={d.checks} /></Box>
      {d.numbers.nos && <Box title="Numbers"><Lines rows={[['Share numbers', d.numbers.nos], ['Certificate given up', d.numbers.old.join(', ')], ...(d.deal.endorse ? [] : [['New certificate', d.numbers.cert], ...Object.values(d.numbers.rest).map((n) => ['For the balance', n])] as [string, string][]), ['Folio', d.numbers.folio]]} /></Box>}
      {d.fair && <Box title="Fair value"><Lines rows={[['Assets less liabilities', `₹${inr(d.fair.net)}`], ['Fair value of a share', `₹${inr(d.fair.each)}`], ['Of all these shares', `₹${inr(d.fair.whole)}`], ['Price', d.fair.price === null ? '' : `₹${inr(d.fair.price)}`], ['Under the fair value by', d.fair.gap === null ? '' : `₹${inr(d.fair.gap)}`]]} /></Box>}</div></div>
    {who && <PersonForm cid={d.client} person={d.people.find((p) => p.id === who.id)} close={() => setWho(null)} saved={(id) => who.side && set({ [who.side]: id })} />}
  </div>
}

function Board({ d, edit, url, go }: { d: Transfer; edit: Editing; url: string; go: (t: string) => void }) {
  const fresh = useFresh()
  const m = d.meeting
  const [pick, setPick] = useState('')
  const [on, setOn] = useState('')
  const [board, setBoard] = useState(d.deal.board)
  const [why, setWhy] = useState(d.deal.reason)
  const [article, setArticle] = useState(d.deal.refuse_article)
  const [sure, setSure] = useState(false)
  const [reason, setReason] = useState<string | null>(null)
  const changed = board !== d.deal.board || (board === 'refuse' && (why !== d.deal.reason || article !== d.deal.refuse_article))
  const put = useMutation({ mutationFn: () => api(`${url}/meeting`, { body: pick && pick !== 'new' ? { meeting: Number(pick) } : { on } }), onSuccess: fresh })
  const off = useMutation({ mutationFn: () => api(`${url}/meeting`, { method: 'DELETE' }), onSuccess: async () => { setPick(''); await fresh() } })
  const say = useMutation({ mutationFn: () => api(url, { method: 'PUT', body: { ...d.deal, board, reason: why, refuse_article: article, edit_reason: edit.why } }), onSuccess: async () => { await fresh(); edit.end() } })
  const decide = useMutation({ mutationFn: () => api(`${url}/decide`, { body: { really: sure } }), onSuccess: async () => { await fresh(); go(d.deal.board === 'approve' ? 'after' : 'documents') } })
  const undo = useMutation({ mutationFn: () => api(`${url}/undo`, { body: { reason } }), onSuccess: async () => { setReason(null); await fresh() } })
  const boss = useSuper()
  const words = m?.told ?? d.words
  return <div className="grid items-start gap-4 lg:grid-cols-[1fr_21rem]"><div className="min-w-0 space-y-4">
    <Box title={m ? `Board meeting of ${dmy(m.on)}${m.no ? `, No. ${m.no}` : ''}` : 'Which Board meeting?'} side={m?.held && <Badge tone="info">Held</Badge>}>{m ? <div className="space-y-3 text-sm">
      <p>{m.ready ? `Notice ${m.notice_on ? `sent on ${dmy(m.notice_on)}` : 'date not typed'}. ${m.came[0]} of ${m.came[1]} Directors marked as present.` : 'Open the meeting to type its time, the chair, the notice date and who was present.'}</p><div className="flex flex-wrap gap-2"><Link to={`/roc/compliances/meeting/${m.id}`}><Button type="button" size="sm" variant={m.ready ? 'outline' : 'default'}>Open the meeting</Button></Link>{d.can.prepare && !d.decided && !m.files.length && (boss || !m.held) && <Button size="sm" variant="outline" disabled={off.isPending} onClick={() => off.mutate()}>Take it off this agenda</Button>}</div><Refused e={off.error as Error | null} /></div>
      : d.can.prepare ? <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); put.mutate() }}><Field label="Meeting"><Select required className="w-72" value={pick} onChange={(e) => setPick(e.target.value)}><option value="">Choose</option><option value="new">A new Board meeting</option>{d.meetings.map((x) => <option key={x.id} value={x.id}>{dmy(x.on)}{x.no ? `, No. ${x.no}` : ''}{x.held ? ', held' : ''}</option>)}</Select></Field>{pick === 'new' && <Field label="Date of the meeting"><Input required type="date" value={on} onChange={(e) => setOn(e.target.value)} /></Field>}<Button disabled={put.isPending}>Put it on the agenda</Button><Refused e={put.error as Error | null} /></form> : <p className="text-sm text-muted-foreground">Not on the agenda of a meeting yet.</p>}</Box>
    <Box title="Resolution" side={m && !d.locked && d.can.prepare && <Link className="text-xs text-primary hover:underline" to={`/roc/compliances/meeting/${m.id}`}>Change the words in the meeting</Link>}><div className="space-y-2.5 text-justify text-sm leading-relaxed">{words.resolution.split('\n').map((x, i) => <p key={i}><Say text={x} /></p>)}</div></Box>
    <Box title="For the minutes"><div className="space-y-2.5 text-justify text-sm leading-relaxed">{words.minutes.split('\n').map((x, i) => <p key={i}><Say text={x} /></p>)}</div></Box>
  </div><div className="space-y-4">
    <Box title="Decision of the Board">{d.decided && !(edit.why && d.decided === 'refused') ? <div className="space-y-3 text-sm"><p>{d.decided === 'approved' ? 'Approved, and entered in the register of members.' : 'Refused. Send the letter of refusal to both.'}</p>{boss && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => { undo.reset(); setReason('') }}>It was recorded by mistake</button>}</div> : <div className="space-y-3 text-sm">
      <fieldset disabled={(d.locked && !edit.why) || !d.can.prepare} className="space-y-3">{([['approve', 'Approve'], ['refuse', 'Refuse, with the reason']] as const).map(([k, l]) => <label key={k} className="flex items-center gap-2"><input type="radio" name="board" checked={board === k} onChange={() => setBoard(k)} /> {l}</label>)}
        {board === 'refuse' && <><Field label="Reason"><textarea rows={3} maxLength={2000} className={AREA} value={why} onChange={(e) => setWhy(e.target.value)} /></Field><Field label="Under which article"><Input maxLength={100} placeholder="article 14" value={article} onChange={(e) => setArticle(e.target.value)} /></Field></>}</fieldset>
      {changed && <><p className="text-xs text-muted-foreground">Save this first. The resolution follows it.</p><Button size="sm" variant="outline" disabled={say.isPending} onClick={() => say.mutate()}>Save</Button></>}<Refused e={say.error as Error | null} />
      {!changed && !d.decided && d.can.approve && m && <form className="space-y-3 border-t border-border pt-3" onSubmit={(e) => { e.preventDefault(); decide.mutate() }}>{m.on > today() ? <p className="text-muted-foreground">The day of the meeting is still to come. Record the decision after it.</p> : <><label className="flex items-start gap-2"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The Board really {d.deal.board === 'approve' ? 'approved' : 'refused'} this at its meeting of {dmy(m.on)}.</span></label><Button disabled={decide.isPending}>{decide.isPending ? 'Saving…' : d.deal.board === 'approve' ? 'Record, and enter in the register' : 'Record the refusal'}</Button>{!m.held && <p className="text-xs text-muted-foreground">The meeting is recorded as held too.</p>}</>}<Refused e={decide.error as Error | null} /></form>}</div>}</Box>
    <Box title="Checks"><Checks rows={d.checks} /></Box></div>
    {reason !== null && <Dialog title="Recorded by mistake" close={() => setReason(null)}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); undo.mutate() }}><p>{d.event ? 'The entry in the register is cancelled, and stays there with the reason.' : 'The refusal is taken back.'} The meeting stays as held. To change something in it, use Edit instead.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field><Refused e={undo.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={undo.isPending}>Undo</Button></div></form></Dialog>}
  </div>
}

function Extract({ d }: { d: Transfer }) {
  const get = useSave()
  const m = d.meeting!
  if (!m.held || m.result === 'lost') return null
  return <><div className="flex items-start justify-between gap-3 border-t border-border px-4 py-2.5 text-sm"><div><p className="font-medium">Extract of the resolution</p><p className="text-xs text-muted-foreground">Certified true copy, dated today</p></div><div className="flex gap-1.5">{(['docx', 'pdf'] as const).map((k) => <Button key={k} size="sm" variant="outline" disabled={get.isPending} aria-label={`Extract, ${k === 'pdf' ? 'PDF' : 'Word'}`} onClick={() => get.mutate({ url: `/api/roc/meetings/${m.id}/extract.${k}?items=${m.item}&on=${today()}${d.deal.by && d.directors.includes(d.deal.by) ? `&by=${d.deal.by}` : ''}`, name: `Extract ${m.on} ${d.name}.${k}` })}><Download className="h-3.5 w-3.5" /> {k === 'pdf' ? 'PDF' : 'Word'}</Button>)}</div></div><Refused e={get.error as Error | null} /></>
}

function Documents({ d, url }: { d: Transfer; url: string }) {
  const boss = useSuper()
  const groups = [...new Set(d.papers.map((p) => p.group))]
  return <div className="grid items-start gap-4 lg:grid-cols-2"><div className="space-y-4">{groups.map((g) => <Box key={g} tight title={g}><Docs rows={d.papers.filter((p) => p.group === g)} url={url} name={d.name} /></Box>)}</div>
    <div className="space-y-4">{d.meeting ? <Box tight title={`Board meeting of ${dmy(d.meeting.on)}`}><Docs rows={d.meeting.papers} url={`/api/roc/meetings/${d.meeting.id}`} name={`${d.name} ${d.meeting.on}`} /><Extract d={d} /></Box> : <Box title="Board meeting"><p className="text-sm text-muted-foreground">Put it on the agenda of a Board meeting first. Then its notice, minutes and extract come here.</p></Box>}
      <Box tight title="Signed papers"><ul className="divide-y divide-border text-sm">{d.kept.map((k) => <li key={k.key} className="px-4 py-2.5"><div className="flex items-center justify-between gap-3"><span className="font-medium">{k.name}</span>{d.can.prepare && <AddPaper url={`${url}/files/${k.key}`} label="Add" />}</div><Papers files={k.files} canDrop={d.can.approve && (boss || !d.delete.done)} /></li>)}</ul></Box></div></div>
}

function After({ d, url }: { d: Transfer; url: string }) {
  const boss = useSuper()
  const fresh = useFresh()
  const get = useSave()
  const [on, setOn] = useState(today())
  const give = useMutation({ mutationFn: (undo: boolean) => (undo ? api(`/api/roc/clients/${d.client}/done/certs:${d.event}`, { method: 'DELETE' }) : api(`/api/roc/clients/${d.client}/done`, { method: 'PUT', body: { key: `certs:${d.event}`, on } })), onSuccess: fresh })
  return <div className="grid items-start gap-4 lg:grid-cols-2"><div className="space-y-4">
    <Box tight title="Share certificates"><ul className="divide-y divide-border text-sm">{d.certs.map((c) => <li key={c.no} className="flex items-start justify-between gap-3 px-4 py-2.5"><div><p className="font-medium">No. {c.no}, {c.who}</p><p className="text-xs text-muted-foreground">{inr(c.shares)} shares, {c.nos}</p></div>{c.ended ? <Badge>Cancelled later</Badge> : !d.deal.endorse && <Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `/api/roc/clients/${d.client}/certificate.pdf?cls=${encodeURIComponent(c.cls)}&no=${encodeURIComponent(c.no)}`, name: `Share certificate ${c.no} ${d.name}.pdf` })}><Download className="h-3.5 w-3.5" /> PDF</Button>}</li>)}</ul>
      <div className="space-y-2 border-t border-border p-4 text-sm">{d.given ? <p>Given on {dmy(d.given)}. {boss && <button type="button" className="cursor-pointer text-primary hover:underline" disabled={give.isPending} onClick={() => give.mutate(true)}>Take this mark away</button>}</p> : <><p className="text-muted-foreground">To be given by {dmy(d.certs_by!)}, signed by two Directors.</p>{d.can.prepare && <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); give.mutate(false) }}><Field label="Given on"><Input required type="date" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field><Button disabled={give.isPending}>Mark as given</Button></form>}</>}<Refused e={(give.error ?? get.error) as Error | null} /></div></Box>
    <Box tight title="Letters"><Docs rows={d.papers.filter((p) => p.key === 'letters')} url={url} name={d.name} /></Box></div>
    <div className="space-y-4"><Box tight title="Shareholders"><Holders d={d} /></Box><Box title="Done by the app"><ul className="list-disc space-y-1 pl-4 text-sm"><li>Entered in the <Link className="text-primary hover:underline" to="/roc/registers">register of members</Link></li><li>{d.deal.endorse ? 'The certificate now stands in the new name' : `Certificate ${d.numbers.old.join(', ')} cancelled, and the new ones made`}</li><li>Added to the transfers in the annual return of the year</li></ul></Box></div></div>
}
