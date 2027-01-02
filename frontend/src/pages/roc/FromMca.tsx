import { useMutation, useQuery } from '@tanstack/react-query'
import { Download, ExternalLink } from 'lucide-react'
import { useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { inr, useRecord, type Mca, type McaFound, type McaKeys } from '@/lib/roc'
import { Empty, Head, Refused, Said } from '../payroll/shared'
import { AREA, Field, Lines, Table, useFresh } from './shared'

const Out = ({ to, children }: { to: string; children: ReactNode }) => <a className="inline-flex items-center gap-1 text-primary hover:underline" href={to} target="_blank" rel="noreferrer">{children}<ExternalLink className="h-3 w-3" /></a>
const useKey = () => useQuery<McaKeys>({ queryKey: ['roc-mca-key'], queryFn: () => api('/api/roc/mca/key') })

/** What MCA says of a company and the record does not keep for itself. */
export const facts = (m: Partial<Mca>): [string, ReactNode][] => ([['Status', m.status], ['Class', m.class], ['Category', m.category], ['Authorised capital', m.authorised && `₹${inr(m.authorised)}`], ['Paid up capital', m.paid_up && `₹${inr(m.paid_up)}`], ['Listed', m.listed], ['Industry', m.industry], ['Last AGM', m.agm_on && dmy(m.agm_on)], ['Last balance sheet', m.balance_on && dmy(m.balance_on)]] as [string, ReactNode][]).filter(([, v]) => v)

export function RocMcaPage() {
  const { cid, client, data: d, error } = useRecord()
  if (!client) return <Empty title="No client yet">Add the client first, under Clients.</Empty>
  if (!d) return <div className="mx-auto max-w-5xl space-y-5"><Head title="Details from MCA" /><Refused e={error} /></div>
  if (!d.can.prepare) return <Empty title="You can only view this client"><Link className="text-primary hover:underline" to="/roc/record">Open the company record</Link></Empty>
  return <div className="mx-auto max-w-5xl space-y-5"><Head title={`Details from MCA, ${d.name}`} about="See what MCA has next to what is recorded here, and bring in what you tick." /><FromMca key={cid} cid={cid} no={d.started ? d.cin : d.suggest.cin} /></div>
}

/** The number, or MCA's own page, then the two side by side. */
export function FromMca({ cid, no, found }: { cid: number; no: string; found?: (yes: boolean) => void }) {
  const [cin, setCin] = useState(no)
  const [text, setText] = useState('')
  const [round, setRound] = useState(0)
  const ref = useRef<HTMLInputElement>(null)
  const { data: key } = useKey()
  const none = key && !key.verizol.set && !key.data_gov.set
  const look = useMutation({
    mutationFn: (x: 'cin' | 'page' | File) => {
      const at = `/api/roc/clients/${cid}/mca/`
      if (x === 'cin') return api<McaFound>(at + 'fetch', { body: { no: cin } })
      if (x === 'page') return api<McaFound>(at + 'page', { body: { text } })
      const form = new FormData()
      form.append('file', x)
      return api<McaFound>(at + 'file', { form })
    },
    onSuccess: () => { setRound((n) => n + 1); found?.(true) },
  })
  if (look.data) return <Beside key={round} d={look.data} cid={cid} back={() => { look.reset(); found?.(false) }} />
  const from = (x: unknown) => look.error && (look.variables === 'cin') === (x === 'cin') ? look.error as Error : null
  return (
    <>
      <Card><CardHeader><CardTitle>Fetch by CIN or LLPIN</CardTitle></CardHeader><CardContent className="space-y-3 p-5">
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); look.mutate('cin') }}><div className="w-72"><Field label="CIN or LLPIN"><Input required maxLength={60} className="uppercase" value={cin} onChange={(e) => setCin(e.target.value)} /></Field></div><Button disabled={look.isPending || !key || none}><Download className="h-4 w-4" /> {look.isPending && look.variables === 'cin' ? 'Fetching…' : 'Fetch'}</Button></form>
        {none && <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">{key.can_change ? <>A key is needed once. <Link className="text-primary hover:underline" to="/roc/rules?tab=mca">Type the key</Link></> : 'No key is typed yet. Ask a Super Admin to type it under Forms and rules, MCA data.'}</p>}
        {key?.verizol.set ? <p className="text-xs text-muted-foreground">Gives the directors or partners from Verizol, a company that keeps a copy of MCA's data{key.data_gov.set ? ', and the details from data.gov.in' : ', and the details too'}. Each fetch uses one lookup of the firm's account at Verizol. Charges are not in it.</p>
          : <p className="text-xs text-muted-foreground">Gives the name, type, date of incorporation, ROC, registered office, capital and status from MCA's open data on data.gov.in. It is a copy that MCA updates from time to time, and it has no directors or charges.{key?.can_change && <> To fetch directors too, <Link className="text-primary hover:underline" to="/roc/rules?tab=mca">type a key of Verizol</Link>.</>}</p>}
        <Refused e={from('cin')} /></CardContent></Card>
      <Card><CardHeader><CardTitle>{key?.verizol.set ? 'Charges' : 'Directors and charges'}, from MCA's own page</CardTitle></CardHeader><CardContent className="space-y-3 p-5 text-sm">
        <ol className="list-decimal space-y-1 pl-5"><li>Open <Out to="https://www.mca.gov.in">mca.gov.in</Out> and sign in there with your own user ID.</li><li>Open MCA Services, then Master Data, then View Company/LLP Master Data.</li><li>Type the number and the code in the picture, and open the company.</li><li>Press Ctrl+A and then Ctrl+C on that page. On a Mac press Command+A and then Command+C. Paste it below. If charges and directors are on pages of their own, paste each one under the other.</li></ol>
        <textarea rows={6} aria-label="The MCA page" maxLength={300000} className={AREA} placeholder="Paste the page here" value={text} onChange={(e) => setText(e.target.value)} />
        <div className="flex flex-wrap gap-2"><Button disabled={look.isPending || !text.trim()} onClick={() => look.mutate('page')}>Read the page</Button>
          <input ref={ref} type="file" accept=".xlsx" className="hidden" aria-label="Excel file from MCA" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) look.mutate(f) }} /><Button variant="outline" disabled={look.isPending} onClick={() => ref.current?.click()}>Use an Excel file</Button></div>
        <Refused e={from('')} /></CardContent></Card>
    </>
  )
}

const Day = ({ on }: { on: string }) => <span className="whitespace-nowrap">{on && dmy(on)}</span>
const flip = (s: Set<number>, i: number) => { const n = new Set(s); if (!n.delete(i)) n.add(i); return n }
const ticked = (rows: { tick: boolean }[] | null) => new Set((rows ?? []).flatMap((x, i) => (x.tick && !(x as { why?: string }).why ? [i] : [])))

function Beside({ d, cid, back }: { d: McaFound; cid: number; back: () => void }) {
  const fresh = useFresh()
  const nav = useNavigate()
  const { found } = d, people = found.directors ?? [], charges = found.charges ?? []
  const [rows, setRows] = useState(() => ticked(d.rows))
  const [who, setWho] = useState(() => ticked(found.directors))
  const [owed, setOwed] = useState(() => ticked(found.charges))
  const [sure, setSure] = useState(false)
  // what MCA's data lacks of a director, typed here from the papers
  const [typed, setTyped] = useState<Record<number, { post: string; from: string }>>({})
  const start = found.incorporated || d.rows.find((x) => x.key === 'incorporated')?.mine || '', today = new Date().toLocaleDateString('en-CA')
  const gap = (i: number) => !d.llp && people[i].state === 'new' && !!people[i].why
  const person = (i: number) => ({ ...people[i], ...(gap(i) ? typed[i] ?? { post: people[i].post, from: people[i].from >= start && people[i].from <= today ? people[i].from : '' } : {}) })
  const ready = (x: { post: string; from: string }) => !!x.post.trim() && x.from.length === 10 && x.from <= today && x.from >= start
  const type = (i: number, x: Partial<{ post: string; from: string }>) => {
    const now = { post: person(i).post, from: person(i).from, ...x }
    setTyped((t) => ({ ...t, [i]: now }))
    setWho((s) => { const n = new Set(s); if (ready(now)) n.add(i); else n.delete(i); return n })
  }
  const until = people.some((x) => x.to)
  const gaps = people.filter((_, i) => gap(i) && !ready(person(i))).length
  // MCA gives the amount only: the class and the face value are for the person to see
  const [cap, setCap] = useState({ on: !!d.capital, cls: 'Equity', face: '10', from: d.capital?.on ?? '' })
  const shares = d.capital && Number(cap.face) > 0 ? Number(d.capital.amount) / Number(cap.face) : 0
  const capOk = Number.isInteger(shares) && shares > 0 && !!cap.cls.trim() && cap.from.length === 10 && cap.from >= start && cap.from <= today
  const useCap = !!d.capital && cap.on && capOk
  const take = useMutation({
    mutationFn: () => api<{ started: boolean; details: number; people: number; drafts: number; recorded: number }>(`/api/roc/clients/${cid}/mca/take`, { body: {
      name: found.name, sure, details: Object.fromEntries(d.rows.filter((_, i) => rows.has(i)).map((x) => [x.key, x.value])),
      facts: d.confirm ? {} : Object.fromEntries(Object.entries(found).filter(([, v]) => typeof v === 'string' && v)),
      capital: useCap ? { amount: d.capital!.amount, cls: cap.cls.trim(), face: cap.face, on: cap.from } : null,
      directors: people.map((_, i) => person(i)).filter((_, i) => who.has(i)).map(({ name, din, pan, post, from, to }) => ({ name, din, pan, post, from: from || null, to: to || null })),
      charges: charges.filter((_, i) => owed.has(i)).map((x) => ({ charge_id: x.charge_id, holder: x.holder, address: x.address, amount: x.amount, on: x.on, paid: x.paid || null })),
    } }),
    onSuccess: async (r) => { await fresh(); nav(r.drafts + r.recorded ? `/roc/record?tab=${who.size ? 'directors' : useCap ? 'capital' : 'charges'}` : r.people ? '/roc/record?tab=people' : '/roc/record'); window.scrollTo(0, 0) },
  })
  const box = (on: Set<number>, set: (f: (s: Set<number>) => Set<number>) => void, i: number, label: string, off: boolean) => <input type="checkbox" aria-label={label} checked={on.has(i)} disabled={off} onChange={() => set((s) => flip(s, i))} />
  const nothing = d.started && !rows.size && !who.size && !owed.size && !useCap
  const see = facts(found), half = Math.ceil(see.length / 2)
  return (
    <div className="space-y-5">
      <Card><CardHeader><CardTitle>{found.name || 'From MCA'}</CardTitle><Button size="sm" variant="outline" onClick={back}>Fetch again</Button></CardHeader><CardContent className="space-y-3 p-5">
        <p className="text-sm text-muted-foreground">{[found.cin, found.source !== 'MCA' ? `${found.source === 'Verizol' ? "Verizol's copy of MCA's data" : "MCA's open data on data.gov.in"}${found.as_on ? `, last updated on ${dmy(found.as_on)}` : ''}` : "MCA's own page, as you copied it"].filter(Boolean).join('. ')}.{found.people_on != null && found.source !== 'Verizol' && ` Directors or partners: Verizol's copy${found.people_on ? ` of ${dmy(found.people_on)}` : ''}.`}{typeof found.left === 'number' && ` ${found.left} lookups are left at Verizol.`}</p>
        {see.length > 0 && <div className="grid gap-x-8 sm:grid-cols-2"><Lines rows={see.slice(0, half)} /><Lines rows={see.slice(half)} /></div>}
        {d.notes.length > 0 && <ul className="space-y-1 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        {d.confirm && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm">No CIN was found in what you gave, so see that it is {d.client}.</p>}
        {!d.same_name && <div className="space-y-2 rounded-md border border-danger/40 bg-danger/10 px-4 py-3 text-sm"><p>MCA has this number as <strong>{found.name}</strong>. The client here is <strong>{d.client}</strong>.</p><label className="flex items-center gap-2"><input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> It is the same company, for example after a change of name</label></div>}
      </CardContent></Card>
      <Refused e={d.refused ? new Error(d.refused) : null} />
      {!d.refused && <>
        {d.rows.length > 0 && <Table heads={['Use', 'Detail', d.started ? 'In the record' : 'Known here', 'At MCA', '']} empty="" rows={d.rows.map((x, i) => [x.same && d.started ? '' : box(rows, setRows, i, `Use ${x.label} of MCA`, !!x.why), <span className="font-medium">{x.label}</span>, x.key === 'incorporated' && x.mine ? dmy(x.mine) : x.mine || <span className="text-muted-foreground">Empty</span>, x.key === 'incorporated' ? dmy(x.theirs) : x.theirs, x.same ? <Badge tone="high">Same</Badge> : x.why ? <span className="text-xs text-muted-foreground">{x.why}</span> : x.mine ? <Badge tone="medium">Different</Badge> : <Badge tone="info">New</Badge>])} />}
        {d.capital && <section className="space-y-3"><h2 className="font-semibold">Authorised capital</h2>
          <Table heads={['Use', 'Amount ₹', 'Class', 'Face value ₹', 'Shares', 'From']} empty="" rows={[[<input type="checkbox" aria-label="Use the authorised capital" checked={cap.on && capOk} disabled={!capOk} onChange={() => setCap((c) => ({ ...c, on: !c.on }))} />, <span className="font-medium">{inr(d.capital.amount)}</span>,
            <Input aria-label="Class of shares" className="w-36" maxLength={60} value={cap.cls} onChange={(e) => setCap((c) => ({ ...c, cls: e.target.value }))} />, <Input aria-label="Face value" type="number" min="0" step="any" className="w-24" value={cap.face} onChange={(e) => setCap((c) => ({ ...c, face: e.target.value }))} />,
            capOk || (Number.isInteger(shares) && shares > 0) ? inr(shares) : <span className="text-xs text-danger">Not a whole number. See the face value.</span>, <Input type="date" aria-label="Authorised capital from" className="w-40" min={start} max={today} value={cap.from} onChange={(e) => setCap((c) => ({ ...c, from: e.target.value }))} />]]} />
          <p className="text-xs text-muted-foreground">MCA gives only the amount. Equity, ₹10 and the date of incorporation are filled in to start with: check them against the Memorandum. With more than one class, or when the capital was raised later, take off the tick and use Record a change.{found.paid_up && ` The paid up capital of ₹${inr(found.paid_up)} comes with the shareholders, when the allotments are recorded.`}</p></section>}
        {found.directors && <section className="space-y-3"><h2 className="font-semibold">{d.llp ? 'Partners' : 'Directors and managers'}</h2>
          {gaps > 0 && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm">{gaps === 1 ? 'One director' : `${gaps} directors`} can't be brought in yet, as a date or designation is missing or can't be right. Type it in the boxes below from Form DIR-12 or the incorporation papers, and the director is ticked.</p>}
          <Table heads={['Use', 'Name', 'DIN', 'Post', 'From', ...(until ? ['Until'] : []), '']} empty="None was given." rows={people.map((x, i) => [x.state === 'in' ? '' : box(who, setWho, i, `Use ${x.name}`, !!x.why && !d.llp && !(gap(i) && ready(person(i)))), <span className="font-medium">{x.name}</span>, x.din, gap(i) ? <Input aria-label={`Designation of ${x.name}`} className="w-44" maxLength={80} value={person(i).post} onChange={(e) => type(i, { post: e.target.value })} /> : x.post, gap(i) ? <Input type="date" aria-label={`Date of appointment of ${x.name}`} className="w-40" min={start} max={today} value={person(i).from} onChange={(e) => type(i, { from: e.target.value })} /> : <Day on={x.from} />, ...(until ? [<Day on={x.to} />] : []), <><Badge tone={x.state === 'new' ? 'info' : x.state === 'left' ? 'medium' : 'high'}>{x.state === 'new' ? 'New' : x.state === 'left' ? 'Has left' : 'In the record'}</Badge>{x.why && !d.llp && !(gap(i) && ready(person(i))) && <span className="block text-xs text-muted-foreground">{x.why}</span>}</>])} />
          {d.llp && <p className="text-xs text-muted-foreground">They go into the list of people. Record their contribution and profit share after that, as MCA does not show it.</p>}{found.people_on != null && people.length > 0 && !d.llp && <p className="text-xs text-muted-foreground">Verizol gives the directors of now, not those who left. Check the dates against Form DIR-12.</p>}</section>}
        {found.charges && <section className="space-y-3"><h2 className="font-semibold">Charges</h2>
          <Table right={[5]} heads={['Use', 'Charge holder', 'Charge ID', 'Created', 'Paid off', 'Amount ₹', '']} empty="None on the page." rows={charges.map((x, i) => [x.state === 'in' ? '' : box(owed, setOwed, i, `Use charge ${x.charge_id} of ${x.holder}`, !!x.why), <span className="font-medium">{x.holder}</span>, x.charge_id, <Day on={x.on} />, <Day on={x.paid} />, x.amount && inr(x.amount), <><Badge tone={x.state === 'new' ? 'info' : x.state === 'paid' ? 'medium' : 'high'}>{x.state === 'new' ? 'New' : x.state === 'paid' ? 'Paid off' : 'In the record'}</Badge>{(x.why || x.note) && <span className="block text-xs text-muted-foreground">{x.why || x.note}</span>}</>])} /></section>}
        <div className="flex flex-wrap items-center justify-end gap-3">{(who.size > 0 || owed.size > 0 || useCap) && !d.llp && <p className="text-sm text-muted-foreground">{d.may ? 'What you tick goes into the record and the registers at once.' : 'Capital, directors and charges wait until someone who approves confirms them.'}</p>}<Button disabled={take.isPending || nothing || (!d.same_name && !sure)} onClick={() => take.mutate()}>{take.isPending ? 'Saving…' : d.started ? 'Bring in what is ticked' : 'Start the record with this'}</Button></div>
        <Refused e={take.error as Error | null} /></>}
    </div>
  )
}

const SITES = {
  verizol: { title: 'Verizol, for details and directors', about: <>With this key one Fetch brings the details and the directors of a company, or the partners of an LLP. Verizol is a private company that keeps a copy of MCA's data. Its price page gives 100 free lookups a month, and ₹750 plus GST for 1,000 more. Only the CIN or LLPIN is sent there.</>,
    steps: <><li>Open <Out to="https://verizol.ai">verizol.ai</Out>, and sign up with your email.</li><li>Then open <Out to="https://verizol.ai/userApiKeys">the API keys page of Verizol</Out>.</li><li>Create a key and copy it at once. It starts with vz_live_, and Verizol shows it only once.</li><li>Paste it here and press Save.</li></> },
  data_gov: { title: 'data.gov.in, for details only', about: <>With this key the app fetches the details of a company or LLP from data.gov.in, the Government's open data site. It is free, and has no directors. When both keys are typed, the details come from here and only the directors from Verizol, as this copy is newer.</>,
    steps: <><li>Open <Out to="https://www.data.gov.in">data.gov.in</Out>, press Login, and sign up with Jan Parichay. Add your email there as the Primary Email Id.</li><li>Then open <Out to="https://www.data.gov.in/user/myaccount">your account page on data.gov.in</Out>. It is not in the menu of the site.</li><li>In the box API Key press Generate Key, then Yes, and copy the key.</li><li>Paste it here and press Save.</li></> },
}

/** The firm's own keys. Each is typed once and never shown again. */
export const McaKeyCards = () => <div className="space-y-5"><McaKeyCard site="verizol" /><McaKeyCard site="data_gov" /></div>

function McaKeyCard({ site }: { site: keyof typeof SITES }) {
  const fresh = useFresh()
  const { data, error } = useKey()
  const k = data?.[site], may = data?.can_change, it = SITES[site]
  const [v, setV] = useState('')
  const save = useMutation({ mutationFn: () => api<{ said: string }>(`/api/roc/mca/key/${site}`, { method: 'PUT', body: { key: v } }), onSuccess: async () => { setV(''); await fresh() } })
  const drop = useMutation({ mutationFn: () => api(`/api/roc/mca/key/${site}`, { method: 'DELETE' }), onSuccess: async () => { save.reset(); await fresh() } })
  return (
    <section aria-label={it.title}><Card><CardHeader><CardTitle>{it.title}</CardTitle>{k && <Badge tone={k.set ? 'high' : 'medium'}>{k.set ? 'Key typed' : 'No key yet'}</Badge>}</CardHeader><CardContent className="space-y-4 p-5 text-sm">
      <p>{it.about}</p>
      {k?.set && <p className="text-muted-foreground">Typed by {k.by}{k.at && ` on ${dmy(k.at)}`}. It is kept encrypted and is not shown again.</p>}
      {k && may && <>{!k.set && <ol className="list-decimal space-y-1 pl-5">{it.steps}</ol>}
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate() }}><div className="w-96 max-w-full"><Field label={k.set ? 'New key' : 'Key'}><Input required type="password" autoComplete="off" maxLength={200} value={v} onChange={(e) => setV(e.target.value)} /></Field></div><Button disabled={save.isPending}>{save.isPending ? 'Trying it…' : 'Save'}</Button>{k.set && <Button type="button" variant="outline" disabled={drop.isPending} onClick={() => drop.mutate()}>Remove the key</Button>}</form></>}
      {k && !may && !k.set && <p>A Super Admin types it here.</p>}
      <Said text={save.data ? save.data.said || 'The key works and is saved.' : ''} /><Refused e={(error ?? save.error ?? drop.error) as Error | null} /></CardContent></Card></section>
  )
}
