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
import { inr, useRecord, type Mca, type McaFound, type McaKey } from '@/lib/roc'
import { Empty, Head, Refused, Said } from '../payroll/shared'
import { AREA, Field, Lines, Table, useFresh } from './shared'

const Out = ({ to, children }: { to: string; children: ReactNode }) => <a className="inline-flex items-center gap-1 text-primary hover:underline" href={to} target="_blank" rel="noreferrer">{children}<ExternalLink className="h-3 w-3" /></a>
const useKey = () => useQuery<McaKey>({ queryKey: ['roc-mca-key'], queryFn: () => api('/api/roc/mca/key') })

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
  const key = useKey()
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
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); look.mutate('cin') }}><div className="w-72"><Field label="CIN or LLPIN"><Input required maxLength={60} className="uppercase" value={cin} onChange={(e) => setCin(e.target.value)} /></Field></div><Button disabled={look.isPending || !key.data?.set}><Download className="h-4 w-4" /> {look.isPending && look.variables === 'cin' ? 'Fetching…' : 'Fetch'}</Button></form>
        {key.data && !key.data.set && <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">{key.data.can_change ? <>The firm's free key is needed once. <Link className="text-primary hover:underline" to="/roc/rules?tab=mca">Type the key</Link></> : 'The firm’s key for data.gov.in is not typed yet. Ask a Super Admin to type it under Forms and rules, MCA data.'}</p>}
        <p className="text-xs text-muted-foreground">Gives the name, type, date of incorporation, ROC, registered office, capital and status from MCA's open data on data.gov.in. It is a copy that MCA updates from time to time, and it has no directors or charges.</p>
        <Refused e={from('cin')} /></CardContent></Card>
      <Card><CardHeader><CardTitle>Directors and charges, from MCA's own page</CardTitle></CardHeader><CardContent className="space-y-3 p-5 text-sm">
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
  const take = useMutation({
    mutationFn: () => api<{ started: boolean; details: number; people: number; drafts: number }>(`/api/roc/clients/${cid}/mca/take`, { body: {
      name: found.name, sure, details: Object.fromEntries(d.rows.filter((_, i) => rows.has(i)).map((x) => [x.key, x.value])),
      facts: d.confirm ? {} : Object.fromEntries(Object.entries(found).filter(([, v]) => typeof v === 'string' && v)),
      directors: people.filter((_, i) => who.has(i)).map(({ name, din, pan, post, from, to }) => ({ name, din, pan, post, from: from || null, to: to || null })),
      charges: charges.filter((_, i) => owed.has(i)).map((x) => ({ charge_id: x.charge_id, holder: x.holder, address: x.address, amount: x.amount, on: x.on, paid: x.paid || null })),
    } }),
    onSuccess: async (r) => { await fresh(); nav(r.drafts ? '/roc/record?tab=history' : r.people ? '/roc/record?tab=people' : '/roc/record'); window.scrollTo(0, 0) },
  })
  const box = (on: Set<number>, set: (f: (s: Set<number>) => Set<number>) => void, i: number, label: string, off: boolean) => <input type="checkbox" aria-label={label} checked={on.has(i)} disabled={off} onChange={() => set((s) => flip(s, i))} />
  const nothing = d.started && !rows.size && !who.size && !owed.size
  const see = facts(found), half = Math.ceil(see.length / 2)
  return (
    <div className="space-y-5">
      <Card><CardHeader><CardTitle>{found.name || 'From MCA'}</CardTitle><Button size="sm" variant="outline" onClick={back}>Fetch again</Button></CardHeader><CardContent className="space-y-3 p-5">
        <p className="text-sm text-muted-foreground">{[found.cin, found.source === 'data.gov.in' ? `MCA's open data on data.gov.in${found.as_on ? `, last updated on ${dmy(found.as_on)}` : ''}` : "MCA's own page, as you copied it"].filter(Boolean).join('. ')}.</p>
        {see.length > 0 && <div className="grid gap-x-8 sm:grid-cols-2"><Lines rows={see.slice(0, half)} /><Lines rows={see.slice(half)} /></div>}
        {d.notes.length > 0 && <ul className="space-y-1 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm">{d.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        {d.confirm && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm">No CIN was found in what you gave, so see that it is {d.client}.</p>}
        {!d.same_name && <div className="space-y-2 rounded-md border border-danger/40 bg-danger/10 px-4 py-3 text-sm"><p>MCA has this number as <strong>{found.name}</strong>. The client here is <strong>{d.client}</strong>.</p><label className="flex items-center gap-2"><input type="checkbox" checked={sure} onChange={(e) => setSure(e.target.checked)} /> It is the same company, for example after a change of name</label></div>}
      </CardContent></Card>
      <Refused e={d.refused ? new Error(d.refused) : null} />
      {!d.refused && <>
        {d.rows.length > 0 && <Table heads={['Use', 'Detail', d.started ? 'In the record' : 'Known here', 'At MCA', '']} empty="" rows={d.rows.map((x, i) => [x.same && d.started ? '' : box(rows, setRows, i, `Use ${x.label} of MCA`, !!x.why), <span className="font-medium">{x.label}</span>, x.key === 'incorporated' && x.mine ? dmy(x.mine) : x.mine || <span className="text-muted-foreground">Empty</span>, x.key === 'incorporated' ? dmy(x.theirs) : x.theirs, x.same ? <Badge tone="high">Same</Badge> : x.why ? <span className="text-xs text-muted-foreground">{x.why}</span> : x.mine ? <Badge tone="medium">Different</Badge> : <Badge tone="info">New</Badge>])} />}
        {found.directors && <section className="space-y-3"><h2 className="font-semibold">{d.llp ? 'Partners' : 'Directors and managers'}</h2>
          <Table heads={['Use', 'Name', 'DIN', 'Post', 'From', 'Until', '']} empty="None on the page." rows={people.map((x, i) => [x.state === 'in' ? '' : box(who, setWho, i, `Use ${x.name}`, !!x.why && !d.llp), <span className="font-medium">{x.name}</span>, x.din, x.post, <Day on={x.from} />, <Day on={x.to} />, <><Badge tone={x.state === 'new' ? 'info' : x.state === 'left' ? 'medium' : 'high'}>{x.state === 'new' ? 'New' : x.state === 'left' ? 'Has left' : 'In the record'}</Badge>{x.why && !d.llp && <span className="block text-xs text-muted-foreground">{x.why}</span>}</>])} />
          {d.llp && <p className="text-xs text-muted-foreground">They go into the list of people. Record their contribution and profit share after that, as MCA's page does not show it.</p>}</section>}
        {found.charges && <section className="space-y-3"><h2 className="font-semibold">Charges</h2>
          <Table right={[5]} heads={['Use', 'Charge holder', 'Charge ID', 'Created', 'Paid off', 'Amount ₹', '']} empty="None on the page." rows={charges.map((x, i) => [x.state === 'in' ? '' : box(owed, setOwed, i, `Use charge ${x.charge_id} of ${x.holder}`, !!x.why), <span className="font-medium">{x.holder}</span>, x.charge_id, <Day on={x.on} />, <Day on={x.paid} />, x.amount && inr(x.amount), <><Badge tone={x.state === 'new' ? 'info' : x.state === 'paid' ? 'medium' : 'high'}>{x.state === 'new' ? 'New' : x.state === 'paid' ? 'Paid off' : 'In the record'}</Badge>{(x.why || x.note) && <span className="block text-xs text-muted-foreground">{x.why || x.note}</span>}</>])} /></section>}
        <div className="flex flex-wrap items-center justify-end gap-3">{(who.size > 0 || owed.size > 0) && !d.llp && <p className="text-sm text-muted-foreground">Directors and charges go in as drafts. Someone who approves confirms each one.</p>}<Button disabled={take.isPending || nothing || (!d.same_name && !sure)} onClick={() => take.mutate()}>{take.isPending ? 'Saving…' : d.started ? 'Bring in what is ticked' : 'Start the record with this'}</Button></div>
        <Refused e={take.error as Error | null} /></>}
    </div>
  )
}

/** The firm's own free key. It is typed once and never shown again. */
export function McaKeyCard() {
  const fresh = useFresh()
  const { data: k, error } = useKey()
  const [v, setV] = useState('')
  const save = useMutation({ mutationFn: () => api<{ said: string }>('/api/roc/mca/key', { method: 'PUT', body: { key: v } }), onSuccess: async () => { setV(''); await fresh() } })
  const drop = useMutation({ mutationFn: () => api('/api/roc/mca/key', { method: 'DELETE' }), onSuccess: async () => { save.reset(); await fresh() } })
  return (
    <Card><CardHeader><CardTitle>Key for MCA's open data</CardTitle>{k && <Badge tone={k.set ? 'high' : 'medium'}>{k.set ? 'Typed' : 'Not typed yet'}</Badge>}</CardHeader><CardContent className="space-y-4 p-5 text-sm">
      <p>With this key the app fetches the details of a company or LLP by its CIN or LLPIN from data.gov.in, the Government's open data site. The key is free, and one key serves the whole firm.</p>
      {k?.set && <p className="text-muted-foreground">Typed by {k.by}{k.at && ` on ${dmy(k.at)}`}. It is kept encrypted and is not shown again.</p>}
      {k?.can_change && <><ol className="list-decimal space-y-1 pl-5"><li>Open <Out to="https://www.data.gov.in">data.gov.in</Out>, press Login, and sign up with Jan Parichay. Add your email there as the Primary Email Id.</li><li>Then open <Out to="https://www.data.gov.in/user/myaccount">your account page on data.gov.in</Out>. It is not in the menu of the site.</li><li>In the box API Key press Generate Key, then Yes, and copy the key.</li><li>Paste it here and press Save.</li></ol>
        <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); save.mutate() }}><div className="w-96 max-w-full"><Field label={k.set ? 'New key' : 'Key'}><Input required type="password" autoComplete="off" maxLength={200} value={v} onChange={(e) => setV(e.target.value)} /></Field></div><Button disabled={save.isPending}>{save.isPending ? 'Trying it…' : 'Save'}</Button>{k.set && <Button type="button" variant="outline" disabled={drop.isPending} onClick={() => drop.mutate()}>Remove the key</Button>}</form></>}
      {k && !k.can_change && !k.set && <p>A Super Admin types it here.</p>}
      <Said text={save.data ? save.data.said || 'The key works and is saved.' : ''} /><Refused e={(error ?? save.error ?? drop.error) as Error | null} /></CardContent></Card>
  )
}
