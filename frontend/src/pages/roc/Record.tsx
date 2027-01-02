import { useMutation } from '@tanstack/react-query'
import { AlertTriangle, Plus } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { TYPE, idLabel, inr, today, useRecord, type Due, type Person, type RocEvent, type RocType, type Started } from '@/lib/roc'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Empty, Head, Refused, Said, UploadButton } from '../payroll/shared'
import { FromMca, facts } from './FromMca'
import { AREA, AddPaper, DeletePerson, Field, Lines, ListOn, Papers, PersonForm, Table, Tabs, WHEN, useFresh, useSave, useSuper } from './shared'

const COMPANY = [['details', 'Details'], ['directors', 'Directors'], ['shareholders', 'Shareholders'], ['capital', 'Share capital'], ['charges', 'Charges'], ['auditor', 'Auditor and meetings'], ['people', 'People'], ['due', 'Due dates'], ['history', 'History']] as const
const LLP = [['details', 'Details'], ['partners', 'Partners'], ['charges', 'Charges'], ['auditor', 'Auditor and meetings'], ['people', 'People'], ['due', 'Due dates'], ['history', 'History']] as const
type Tab = (typeof COMPANY)[number][0] | 'partners'
type P = { d: Started; cid: number }

export function RocRecordPage() {
  const { cid, client, data: d, error } = useRecord()
  if (!client) return <Empty title="No client yet">Add the client first, under Clients.</Empty>
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title={client.name} /><Refused e={error} /></div>
  if (!d.started) return <div className="mx-auto max-w-3xl space-y-5"><Head title={client.name} about="Start the record of this company or LLP. The registers and dates come from it." />{d.can.prepare ? <Start key={cid} cid={cid} first={d.suggest} /> : <Card><CardContent className="p-5 text-sm text-muted-foreground">The record is not started yet, and you can only view this client.</CardContent></Card>}</div>
  return <Loaded key={cid} d={d} cid={cid} />
}

/** The number brings the details; or they are typed. */
function Start({ cid, first }: { cid: number; first: import('@/lib/roc').Suggest }) {
  const [got, setGot] = useState(false)
  return <><FromMca cid={cid} no={first.cin} found={setGot} />{!got && <Card><CardHeader><CardTitle>Or type the details yourself</CardTitle></CardHeader><CardContent className="p-5"><DetailsForm cid={cid} first={first} /></CardContent></Card>}</>
}

function Loaded({ d, cid }: P) {
  const [q, setQ] = useSearchParams()
  const nav = useNavigate()
  const fresh = useFresh()
  const get = useSave()
  const [said, setSaid] = useState('')
  const [form, setForm] = useState<'details' | 'sheet' | Person | null>(null)
  const llp = d.type === 'llp'
  const tabs = (llp ? LLP : COMPANY) as readonly (readonly [Tab, string])[]
  const tab = tabs.find(([k]) => k === q.get('tab'))?.[0] ?? 'details'
  const clean = !d.events.some((e) => e.source === 'app')
  const up = UploadButton({ url: `/api/roc/clients/${cid}/upload`, label: 'Choose the filled sheet', onDone: async (r) => { await fresh(); setForm(null); setSaid(`${r.entries} entries and ${r.people} people saved${r.replaced ? ', in place of the last upload' : ''}. Check the shareholders and directors now.`) } })
  const name = (i: number) => d.people.find((p) => p.id === i)?.name ?? ''
  const todo = d.missing.length + d.differs.length
  const change = (kind: string) => nav(`/roc/record/change?kind=${kind}`)
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title={d.name} about="All ROC papers and registers read from this record.">
        {!llp && clean && d.can.approve && <Button variant="outline" onClick={() => setForm('sheet')}>Upload old registers</Button>}
        {d.can.prepare && <Button variant="outline" onClick={() => nav('/roc/record/mca')}>Get details from MCA</Button>}
        {d.can.prepare && <Button onClick={() => change(llp ? 'terms' : 'transfer')}><Plus className="h-4 w-4" /> Record a change</Button>}
      </Head>
      <Tabs label="Parts of the record" tabs={tabs} at={tab} go={(t) => { setSaid(''); setQ({ tab: t }, { replace: true }) }} />
      <Said text={said} />
      {tab === 'details' && (
        <>
          {todo > 0 && <div className="flex gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" /><div className="min-w-0 flex-1 space-y-1.5"><p className="font-medium">{todo} {todo === 1 ? 'thing' : 'things'} to complete or check</p>
            {d.missing.map((m) => <div key={m.text} className="flex flex-wrap items-center justify-between gap-2"><span>{m.person ? `Missing for ${m.text}` : `Missing: ${m.text}`}</span>{d.can.prepare && <Button size="sm" variant="outline" onClick={() => (m.details ? setForm('details') : m.kind ? change(m.kind) : setForm(d.people.find((p) => p.id === m.person) ?? null))}>Add</Button>}</div>)}
            {d.differs.map((t) => <p key={t}>{t}</p>)}</div></div>}
          <div className="grid gap-4 lg:grid-cols-2">
            <Card><CardHeader><CardTitle>{llp ? 'LLP' : 'Company'}</CardTitle>{d.can.prepare && <Button size="sm" variant="outline" onClick={() => setForm('details')}>Change</Button>}</CardHeader><CardContent className="py-2"><Lines rows={[
              [idLabel(d.type), d.cin], ['Date of incorporation', dmy(d.incorporated)], ['Type', TYPE[d.type]], ...(d.type === 'private_company' ? [['Small company', d.small ? 'Yes' : 'No'] as [string, string]] : []), ['ROC', d.roc], ['Registered office', d.office_now], ['Email', d.email], ['Signs the registers', [d.signs_name, d.signs_as].filter(Boolean).join(', ')],
            ]} /></CardContent></Card>
            <Card><CardHeader><CardTitle>{llp ? 'Contribution' : 'Share capital'}</CardTitle></CardHeader><CardContent className="py-2"><Lines rows={llp ? [['Partners', String(d.partners.filter((p) => !p.left).length)], ['Designated partners', String(d.partners.filter((p) => !p.left && p.designated).length)], ['Total contribution', `₹${inr(d.partners.filter((p) => !p.left).reduce((a, p) => a + Number(p.contribution), 0))}`]]
              : [...d.classes.flatMap((c) => [[`Authorised, ${c.cls}`, `${inr(c.shares)} shares of ₹${inr(c.face)}, ₹${inr(c.shares * Number(c.face))}`], [`Issued, ${c.cls}`, `${inr(c.issued)} shares`]] as [string, string][]), ['Paid up', `₹${inr(d.paid_up)}`], ['Shareholders', String(d.holders)], ['Shares held as', d.demat && d.paper ? 'Demat and paper certificates' : d.demat ? 'Demat' : d.paper ? 'Paper certificates' : ''], ...(d.isin ? [['ISIN', d.isin] as [string, string]] : [])]} />
              <h3 className="mt-4 text-sm font-semibold">Auditor</h3><Lines rows={[['Firm', d.auditors.at(-1)?.name], ['Appointed until', d.auditors.at(-1)?.until]]} /></CardContent></Card>
          </div>
          {d.mca && <Card><CardHeader><CardTitle>At MCA</CardTitle><p className="text-xs text-muted-foreground">{d.mca.source !== 'MCA' ? `From ${d.mca.source}${d.mca.as_on ? `, as it was on ${dmy(d.mca.as_on)}` : ''}` : "From MCA's own page"}. Brought in by {d.mca.by} on {dmy(d.mca.at)}.</p></CardHeader><CardContent className="grid gap-x-8 py-2 lg:grid-cols-2">{((rows) => [rows.slice(0, Math.ceil(rows.length / 2)), rows.slice(Math.ceil(rows.length / 2))].map((x, i) => <Lines key={i} rows={x} />))(facts(d.mca))}</CardContent></Card>}
          <Sources d={d} />
        </>
      )}
      {tab === 'directors' && <>
        <Waiting d={d} kinds={['director_in', 'director_out']} what="director" />
        <Table heads={['Name', 'DIN', 'Post', 'From', 'Until', '']} empty="No directors recorded yet." rows={[...d.directors].sort((a, b) => Number(!!a.to) - Number(!!b.to)).map((x) => { const p = d.people.find((y) => y.id === x.who)!; return [<span className={x.to ? 'text-muted-foreground' : 'font-medium'}>{p.name}</span>, p.din, x.post, dmy(x.from), x.to ? <>{dmy(x.to)}<span className="block text-xs text-muted-foreground">{x.reason}</span></> : '', d.can.prepare && <div className="flex justify-end gap-1"><Button size="sm" variant="outline" onClick={() => setForm(p)}>Details</Button><DeletePerson cid={cid} what="directors" pid={x.who} name={p.name} /></div>] })} />
        {d.can.prepare && <div className="flex gap-2"><Button variant="outline" onClick={() => change('director_in')}>A director joins or changes post</Button>{d.directors.some((x) => !x.to) && <Button variant="outline" onClick={() => change('director_out')}>A director leaves</Button>}</div>}
      </>}
      {tab === 'shareholders' && <><ListOn cid={cid} name={d.name} what="holders" title="Shareholders" start={d.incorporated} drop={d.can.prepare} /><Changes d={d} kinds={['allot', 'transfer', 'call_paid', 'reduce', 'reissue', 'restore', 'demat', 'certificate']} title="Changes in shareholding" /></>}
      {tab === 'capital' && <><Waiting d={d} kinds={['capital']} what="capital" /><Table right={[1, 2, 3, 4]} heads={['Class', 'Face value ₹', 'Authorised', 'Issued', 'Not issued yet']} empty="No authorised capital recorded yet." rows={d.classes.map((c) => [<span className="font-medium">{c.cls}</span>, inr(c.face), inr(c.shares), inr(c.issued), inr(c.shares - c.issued)])} /><Changes d={d} kinds={['capital', 'allot', 'call_paid', 'reduce', 'reissue', 'restore']} title="Changes in capital" />{d.can.prepare && <div className="flex gap-2"><Button variant="outline" onClick={() => change('capital')}>Change the authorised capital</Button><Button variant="outline" onClick={() => change('allot')}>Allot shares</Button></div>}</>}
      {tab === 'partners' && <>
        <ListOn cid={cid} name={d.name} what="partners" title="Partners" start={d.incorporated} />
        <h2 className="font-semibold">Details of partners</h2>
        <Table heads={['Partner', 'Since', 'Left', '']} empty="No partners recorded yet." rows={d.partners.map((x) => [name(x.who), dmy(x.since), x.left ? `${dmy(x.left)}${x.reason ? `, ${x.reason}` : ''}` : '', d.can.prepare && <div className="text-right"><Button size="sm" variant="outline" onClick={() => setForm(d.people.find((p) => p.id === x.who)!)}>Details</Button></div>])} />
        <h2 className="font-semibold">Beneficial interest declared, Forms 4B and 4C</h2>
        <Table right={[3]} heads={['Received on', 'In the register', 'Has the benefit', 'Contribution ₹', 'Nature']} empty="None declared." rows={d.declared.map((x) => [dmy(x.on), name(x.who), name(x.owner), inr(x.amount), x.nature])} />
        {d.can.prepare && <div className="flex gap-2"><Button variant="outline" onClick={() => change('declared')}>Record a declaration</Button></div>}
        <Changes d={d} kinds={['terms']} title="Changes of partners" /></>}
      {tab === 'charges' && <><Waiting d={d} kinds={['charge', 'charge_change', 'charge_paid']} what="charge" /><Table right={[3]} heads={['Charge holder', 'Charge ID', 'Date', 'Amount ₹', 'Property', 'Now']} empty="No charges recorded." rows={d.charges.map((c) => [c.holder, c.charge_id, dmy(c.on), inr(c.amount), c.property, c.ended ? <Badge>Paid off on {dmy(c.ended)}</Badge> : <Badge tone="info">Open</Badge>])} />{d.can.prepare && <div className="flex gap-2"><Button variant="outline" onClick={() => change('charge')}>A charge is created</Button>{d.charges.some((c) => !c.ended) && <><Button variant="outline" onClick={() => change('charge_change')}>A charge is changed</Button><Button variant="outline" onClick={() => change('charge_paid')}>A charge is paid off</Button></>}</div>}</>}
      {tab === 'auditor' && <>
        <h2 className="font-semibold">Auditors</h2><Table heads={['Firm', 'Registration number', 'Appointed on', 'Until']} empty="No auditor recorded yet." rows={[...d.auditors].reverse().map((a) => [a.name, a.frn, dmy(a.on), a.until])} />
        <h2 className="font-semibold">Meetings</h2><Table heads={['Date', 'Meeting', 'Place', 'Note']} empty="No meetings recorded yet." rows={d.meetings.map((m) => [dmy(m.on), m.type + (m.fy ? ` for FY ${m.fy}` : ''), m.place, m.note])} />
        {d.can.prepare && <div className="flex gap-2"><Button variant="outline" onClick={() => change('auditor')}>Auditor appointed</Button><Button variant="outline" onClick={() => change('meeting')}>Meeting held</Button></div>}</>}
      {tab === 'people' && <><Table heads={['Name', 'Folio', 'DIN or DPIN', 'Address', '']} empty="Nobody yet. Add shareholders, directors and partners here, or while recording a change." rows={d.people.map((p) => [<span className="font-medium">{p.name}</span>, p.folio, p.din, p.address, d.can.prepare && <div className="text-right"><Button size="sm" variant="outline" onClick={() => setForm(p)}>Details</Button></div>])} /><p className="text-xs text-muted-foreground">Someone in this list is not a shareholder, director or partner until a change says so.</p></>}
      {tab === 'due' && <DueList d={d} cid={cid} />}
      {tab === 'history' && <History d={d} />}
      {form === 'details' && <Dialog wide title="Details" close={() => setForm(null)}><DetailsForm cid={cid} now={d} done={() => setForm(null)} /></Dialog>}
      {form === 'sheet' && <Dialog title="Upload old registers" close={() => setForm(null)}><div className="space-y-4 text-sm">
        <p>1. Download the empty sheet and fill in the people, share capital, share movements and directors.</p><Button variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: '/api/roc/template', name: 'Company record.xlsx' })}>Download the empty sheet</Button>
        <p>2. Upload it here. Every row is checked, and nothing is saved if one can't be used. {d.events.some((e) => e.source === 'upload') ? 'It takes the place of what you uploaded before.' : 'You can upload it again until the first change is recorded here.'}</p>{up.button}<Refused e={(up.error ?? get.error) as Error | null} /></div></Dialog>}
      {form && typeof form === 'object' && <PersonForm key={form.id} cid={cid} person={form} drop close={() => setForm(null)} />}
    </div>
  )
}

function Sources({ d }: { d: Started }) {
  const parts: [string, string[]][] = d.type === 'llp' ? [['Partners and contribution', ['terms', 'declared']], ['Charges', ['charge', 'charge_change', 'charge_paid']], ['Auditor', ['auditor']]] : [['Shareholders and capital', ['capital', 'allot', 'transfer', 'call_paid', 'reduce', 'reissue', 'restore', 'demat', 'certificate']], ['Directors', ['director_in', 'director_out']], ['Charges', ['charge', 'charge_change', 'charge_paid']], ['Auditor', ['auditor']]]
  return <section className="space-y-3"><div className="flex flex-wrap items-baseline justify-between gap-2"><h2 className="font-semibold">Where each part came from</h2><p className="text-xs text-muted-foreground">Only a recorded change alters these.</p></div>
    <Table heads={['Part', 'Taken from', 'Last change']} empty="" rows={parts.map(([name, kinds]) => {
      const mine = d.events.filter((e) => kinds.includes(e.kind) && e.confirmed_at && !e.cancelled_at), up = mine.some((e) => e.source === 'upload'), typed = mine.some((e) => e.source === 'app'), mca = mine.some((e) => e.source === 'mca')
      return [name, mine.length ? [up && 'Excel upload of the old registers', mca && 'MCA data', typed && 'Changes recorded here'].filter(Boolean).join(', and ') : 'Nothing recorded', mine.length ? dmy(mine.map((e) => e.on).sort().at(-1)!) : '']
    })} /></section>
}

function DetailsForm({ cid, first, now, done }: { cid: number; first?: import('@/lib/roc').Suggest; now?: Started; done?: () => void }) {
  const fresh = useFresh()
  const src = now ?? first!
  const [f, setF] = useState({ type: (src.type ?? '') as RocType | '', small: src.small, cin: src.cin, incorporated: now?.incorporated ?? '', roc: now?.roc ?? '', office: src.office, email: src.email, phone: src.phone, isin: now?.isin ?? '', signs_name: now?.signs_name ?? '', signs_as: now?.signs_as ?? '' })
  const set = (x: Partial<typeof f>) => setF((v) => ({ ...v, ...x }))
  const save = useMutation({ mutationFn: () => api(`/api/roc/clients/${cid}`, { method: 'PUT', body: f }), onSuccess: async () => { await fresh(); done?.() } })
  const llp = f.type === 'llp', moved = !!now?.offices.length
  const txt = (k: 'cin' | 'roc' | 'email' | 'phone' | 'isin' | 'signs_name' | 'signs_as', label: string) => <Field label={label}><Input value={f[k]} onChange={(e) => set({ [k]: e.target.value })} /></Field>
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
      {first && first.from.length > 0 && <p className="rounded-md bg-muted px-3 py-2 text-sm">Filled in from {first.from.join(' and ')}. Please check each one.{first.people.length > 0 && ` ${first.people.join(', ')} will be in the list of people, to choose from when you record directors, shareholders or partners.`}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Type"><Select required value={f.type} onChange={(e) => set({ type: e.target.value as RocType })}><option value="" disabled>Choose the type</option>{Object.entries(TYPE).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="Date of incorporation"><Input required type="date" max={today()} value={f.incorporated} onChange={(e) => set({ incorporated: e.target.value })} /></Field>
        {txt('cin', llp ? 'LLPIN' : 'CIN')}{txt('roc', 'ROC, for example Bengaluru')}
        <Field wide label={moved ? 'Registered office at the start. Record a change for a move' : 'Registered office'}><textarea rows={2} className={AREA} value={f.office} onChange={(e) => set({ office: e.target.value })} /></Field>
        {txt('email', 'Email')}{txt('phone', 'Phone')}{txt('signs_name', 'Who signs the registers')}{txt('signs_as', llp ? 'As, for example Designated partner' : 'As, for example Director')}{!llp && txt('isin', 'ISIN, when shares are in demat')}
      </div>
      {f.type === 'private_company' && <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-0.5" checked={f.small} onChange={(e) => set({ small: e.target.checked })} /><span>It is a small company<span className="block text-xs text-muted-foreground">It files MGT-7A in place of MGT-7, and can keep shares on paper. Financial statements uses the same choice.</span></span></label>}
      <Refused e={save.error as Error | null} /><div className="flex justify-end"><Button disabled={save.isPending}>{save.isPending ? 'Saving…' : first ? 'Start the record' : 'Save'}</Button></div>
    </form>
  )
}

function Entry({ e, d }: { e: RocEvent; d: Started }) {
  const fresh = useFresh()
  const nav = useNavigate()
  const [ask, setAsk] = useState<'cancel' | 'delete' | null>(null)
  const [reason, setReason] = useState('')
  const act = useMutation({ mutationFn: () => (ask === 'delete' ? api(`/api/roc/events/${e.id}`, { method: 'DELETE' }) : api(`/api/roc/events/${e.id}/cancel`, { body: { reason } })), onSuccess: async () => { setAsk(null); await fresh() } })
  const by = e.cancelled_at ? `Cancelled by ${e.cancelled_by} on ${dmy(e.cancelled_at)}: ${e.cancel_reason}` : e.confirmed_at ? `${e.source === 'upload' ? 'Uploaded' : e.source === 'mca' ? 'Brought in from MCA data, confirmed' : 'Confirmed'} by ${e.confirmed_by} on ${dmy(e.confirmed_at)}` : 'Draft. It is not in the registers until it is confirmed.'
  return (
    <li className="flex flex-wrap items-start gap-x-4 gap-y-2 px-4 py-3 text-sm">
      <span className="w-24 shrink-0 whitespace-nowrap tabular-nums">{dmy(e.on)}</span>
      <div className="min-w-0 flex-1"><p className={cn('font-medium', e.cancelled_at && 'text-muted-foreground line-through')}>{e.title}</p>{e.detail && <p className={cn(e.cancelled_at && 'text-muted-foreground line-through')}>{e.detail}</p>}<p className="text-xs text-muted-foreground">{by}</p><Papers files={e.files} canDrop={e.confirmed_at ? d.can.approve : d.can.prepare} /></div>
      <div className="flex flex-wrap items-center gap-1">
        {d.can.prepare && !e.cancelled_at && <AddPaper url={`/api/roc/events/${e.id}/files`} />}
        {!e.confirmed_at && d.can.prepare && <><Button size="sm" variant="ghost" onClick={() => setAsk('delete')}>Delete</Button><Button size="sm" variant="outline" onClick={() => nav(`/roc/record/change?draft=${e.id}`)}>Open</Button></>}
        {e.confirmed_at && !e.cancelled_at && d.can.approve && <Button size="sm" variant="ghost" onClick={() => setAsk('cancel')}>Cancel entry</Button>}
      </div>
      {ask && <Dialog title={ask === 'delete' ? 'Delete this draft?' : 'Cancel this entry?'} close={() => { setAsk(null); act.reset() }}><form className="space-y-4 text-sm" onSubmit={(x) => { x.preventDefault(); act.mutate() }}><p>{ask === 'delete' ? `${e.title}, ${dmy(e.on)}. Its papers are deleted too.` : `${e.title}, ${dmy(e.on)}. It stops counting, and stays to be seen in the register with your reason. Then record the correct entry.`}</p>
        {ask === 'cancel' && <Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(x) => setReason(x.target.value)} /></Field>}<Refused e={act.error as Error | null} /><div className="flex justify-end"><Button variant="danger" disabled={act.isPending}>{ask === 'delete' ? 'Delete the draft' : 'Cancel the entry'}</Button></div></form></Dialog>}
    </li>
  )
}

const List = ({ d, events }: { d: Started; events: RocEvent[] }) => <Card>{events.length ? <ul className="divide-y divide-border">{events.map((e) => <Entry key={e.id} e={e} d={d} />)}</ul> : <p className="p-8 text-center text-sm text-muted-foreground">No entries yet.</p>}</Card>
const Changes = ({ d, kinds, title }: { d: Started; kinds: string[]; title: string }) => <section className="space-y-3"><h2 className="font-semibold">{title}</h2><List d={d} events={d.events.filter((e) => kinds.includes(e.kind))} /></section>

/** Entries that are not in the register yet, where the person looks for them. */
function Waiting({ d, kinds, what }: { d: Started; kinds: string[]; what: string }) {
  const fresh = useFresh()
  const rows = d.events.filter((e) => kinds.includes(e.kind) && !e.confirmed_at && !e.cancelled_at).sort((a, b) => a.on.localeCompare(b.on) || a.id - b.id)
  const yes = useMutation({ mutationFn: async () => { for (const e of rows) await api(`/api/roc/events/${e.id}/confirm`, { method: 'POST' }) }, onSettled: fresh })
  if (!rows.length) return <Refused e={yes.error as Error | null} />
  return <div className="space-y-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"><div className="flex flex-wrap items-center justify-between gap-3"><p className="font-medium">{rows.length === 1 ? `1 ${what} entry waits` : `${rows.length} ${what} entries wait`} to be confirmed</p>{d.can.approve ? <Button size="sm" disabled={yes.isPending} onClick={() => yes.mutate()}>{yes.isPending ? 'Confirming…' : rows.length === 1 ? 'Confirm it' : 'Confirm all'}</Button> : <span>Someone who approves confirms them.</span>}</div>
    <ul className="space-y-1">{rows.map((e) => <li key={e.id}>{e.title}, {e.detail ? `${e.detail.charAt(0).toLowerCase()}${e.detail.slice(1)}, ` : ''}{dmy(e.on)}</li>)}</ul><Refused e={yes.error as Error | null} /></div>
}

function History({ d }: { d: Started }) {
  const drafts = d.events.filter((e) => !e.confirmed_at)
  return <>{drafts.length > 0 && <section className="space-y-3"><h2 className="font-semibold">To be confirmed</h2><List d={d} events={drafts} /></section>}<section className="space-y-3">{drafts.length > 0 && <h2 className="font-semibold">In the record</h2>}<List d={d} events={d.events.filter((e) => e.confirmed_at)} /></section></>
}

function DueList({ d, cid }: P) {
  const fresh = useFresh()
  const [mark, setMark] = useState<Due | null>(null)
  const boss = useSuper()
  const [f, setF] = useState({ on: today(), srn: '' })
  const save = useMutation({ mutationFn: () => api(`/api/roc/clients/${cid}/done`, { method: 'PUT', body: { key: mark!.key, ...f } }), onSuccess: async () => { setMark(null); await fresh() } })
  const undo = useMutation({ mutationFn: (k: string) => api(`/api/roc/clients/${cid}/done/${encodeURIComponent(k)}`, { method: 'DELETE' }), onSuccess: fresh })
  const act = (x: Due) => {
    if (x.done) return <span className="text-xs text-muted-foreground">{[x.done.srn && `SRN ${x.done.srn}`, dmy(x.done.on)].filter(Boolean).join(', ')}{boss && <button type="button" className="ml-2 cursor-pointer text-primary hover:underline" onClick={() => undo.mutate(x.key)}>Undo</button>}</span>
    if (!d.can.prepare) return null
    if (x.rule === 'agm') return <Link className="text-primary hover:underline" to="/roc/record/change?kind=meeting">Record the AGM</Link>
    if (x.rule === 'entry') return <Link className="text-primary hover:underline" to={`/roc/record/change?draft=${x.event}`}>Open the draft</Link>
    return <Button size="sm" variant="outline" onClick={() => { setF({ on: today(), srn: '' }); save.reset(); setMark(x) }}>{x.rule === 'certs' ? 'Mark as given' : 'Mark as filed'}</Button>
  }
  return (
    <>
      <Refused e={undo.error as Error | null} />
      <Table heads={['Form or work', 'For', 'Last date', 'Now', '']} empty="Nothing is due." rows={d.dues.map((x) => [<span className="font-medium">{x.form}</span>, x.what, <span className="whitespace-nowrap">{dmy(x.by)}{!x.usual && <span className="block text-xs text-muted-foreground">Later last date, by circular</span>}</span>, <Badge tone={WHEN[x.state].tone} className="whitespace-nowrap">{WHEN[x.state].text}</Badge>, <div className="text-right">{act(x)}</div>])} />
      <p className="text-xs text-muted-foreground">The app does not file anything. File on the MCA portal, then type the SRN here. The rule behind each date is under <Link className="text-primary hover:underline" to="/roc/rules">Forms and rules</Link>. Yearly forms are listed from FY 2025-26, and other forms for changes recorded here within a year of their date, so old history brings no false reminders.</p>
      {mark && <Dialog title={`${mark.form}, ${mark.what}`} close={() => setMark(null)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}><div className="grid gap-3 sm:grid-cols-2"><Field label={mark.rule === 'certs' ? 'Given on' : 'Filed on'}><Input required type="date" max={today()} value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} /></Field>{mark.rule !== 'certs' && <Field label="SRN"><Input required maxLength={30} value={f.srn} onChange={(e) => setF({ ...f, srn: e.target.value })} /></Field>}</div><Refused e={save.error as Error | null} /><div className="flex justify-end"><Button disabled={save.isPending}>Save</Button></div></form></Dialog>}
    </>
  )
}
