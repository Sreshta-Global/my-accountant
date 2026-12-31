import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CircleCheck, Copy, Download, Mail, MessageCircle, Plus, Search, Undo2, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Area, BinButton, Field, Lines, Link2, Money, PencilButton, Tick, useDrag, useUndo } from '@/components/proposals/bits'
import { PackTable } from '@/components/proposals/PackTable'
import { AddTask, Invoices } from '@/components/proposals/After'
import { AddOwn } from '@/components/proposals/OwnService'
import { FeeFields, ScopeEditor } from '@/components/proposals/Service'
import { waNumber } from '@/components/ShareDoc'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api, ApiError, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { KINDS, SETUP, STATUS, former, grouped, newKey, type Doc, type PData, type PService, type Proposal, type SetupAll, type Sums } from '@/lib/proposals'
import { cn, fmtDateTime, money } from '@/lib/utils'
import { AddClient, NewProposal } from '@/pages/Proposals'
import { NoLists, useSetup } from '@/pages/ProposalSetup'
import { Dialog, Problem } from '@/pages/Registrations'

// on a phone the steps scroll sideways
const inView = (el: HTMLElement | null) => el?.scrollIntoView({ block: 'nearest', inline: 'center' })
const STEPS = [['client', 'Firm and client'], ['services', 'Services and fees'], ['documents', 'Documents'], ['send', 'Preview and send']] as const
type Step = (typeof STEPS)[number][0]
type Put = (x: Partial<PData>) => void

export function ProposalEditPage() {
  const id = Number(useParams().id)
  const { data, error } = useQuery<Proposal>({ queryKey: ['proposal', id], queryFn: () => api(`/api/proposals/${id}`), refetchOnWindowFocus: false })
  if (error) return <Card className="mx-auto max-w-lg space-y-3 p-6 text-sm"><p>{error.message}</p><Link className="text-primary underline" to="/proposals/list">See all proposals</Link></Card>
  if (!data) return <p className="text-sm text-muted-foreground">Opening…</p>
  const over = data.status === 'accepted' || data.status === 'declined'
  return <div className="mx-auto max-w-6xl">{over ? <Finished p={data} /> : <Editor key={data.id} first={data} />}</div>
}

function Top({ p, name, children }: { p: Proposal; name: string; children?: ReactNode }) {
  const { data } = useSetup()
  const [tone, look] = [STATUS[p.status][1], STATUS[p.status][0]]
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0"><Link to="/proposals/list" className="text-sm text-muted-foreground hover:underline">Proposals</Link><h1 className="text-xl font-semibold">{name || 'New proposal'}</h1><p className="mt-0.5 flex flex-wrap items-center gap-2 text-sm text-muted-foreground">{p.number}<Badge tone={tone}>{look}</Badge>{data?.entities.find((e) => e.id === p.entity_id)?.name}</p></div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  )
}

/** Keeps what is typed: saved by itself a moment after the last change, one save at a time. */
function useDraft(first: Proposal) {
  const qc = useQueryClient()
  const [p, setP] = useState(first)
  const [data, setData] = useState(first.data)
  const [state, setState] = useState<'saved' | 'saving' | 'waiting'>('saved')
  const [error, setError] = useState<Error | null>(null)
  const now = useRef({ data: first.data, rev: first.rev, entity: 0, stale: false, busy: null as Promise<boolean> | null })
  const save = useCallback((): Promise<boolean> => {
    const n = now.current
    if (n.busy) return n.busy.then(() => (n.stale ? save() : true))
    if (!n.stale) return Promise.resolve(true)
    const sent = n.data
    n.stale = false
    setState('saving')
    n.busy = api<Proposal>(`/api/proposals/${first.id}`, { method: 'PUT', body: { rev: n.rev, data: sent, entity_id: n.entity || null } }).then((r) => {
      n.rev = r.rev
      n.entity = 0
      setP(r)
      qc.setQueryData(['proposal', first.id], r)
      if (n.data === sent) { n.data = r.data; setData(r.data); setState('saved') } else n.stale = true
      setError(null)
      return true
    }).catch((e: Error) => { n.stale = true; setError(e); setState('waiting'); return false }).finally(() => { n.busy = null })
    return n.busy
  }, [first.id, qc])
  useEffect(() => {
    if (state !== 'waiting' || error) return // tried again at the next change
    const t = setTimeout(() => void save(), 900)
    return () => clearTimeout(t)
  }, [data, state, save, error])
  useEffect(() => {
    const h = (e: BeforeUnloadEvent) => { if (now.current.stale || now.current.busy) e.preventDefault() }
    window.addEventListener('beforeunload', h)
    return () => { window.removeEventListener('beforeunload', h); if (now.current.stale) void save() }
  }, [save])
  const put: Put = (x) => { now.current.data = { ...now.current.data, ...x }; now.current.stale = true; setData(now.current.data); setState('waiting'); setError(null) }
  const entity = (id: number) => { now.current.entity = id; now.current.stale = true; void save() }
  const take = (r: Proposal) => { now.current.rev = r.rev; now.current.data = r.data; now.current.stale = false; setP(r); setData(r.data); qc.setQueryData(['proposal', first.id], r); void qc.invalidateQueries({ queryKey: ['proposals'] }) }
  return { p, data, put, save, state, error, entity, take }
}

function Editor({ first }: { first: Proposal }) {
  const w = useDraft(first)
  const { p, data: d, put } = w
  const setup = useSetup()
  const [q, setQ] = useSearchParams()
  const step = (STEPS.find(([k]) => k === q.get('step'))?.[0] ?? 'client') as Step
  const at = STEPS.findIndex(([k]) => k === step)
  const go = async (k: Step) => { if (await w.save()) { setQ({ step: k }, { replace: true }); window.scrollTo(0, 0) } }
  const ok: Record<Step, boolean> = { client: !!d.client.name, services: (!!d.pack || !!d.services.length) && !p.missing.some((m) => !m.startsWith('Choose the client')), documents: !!d.docs.length, send: false }
  return (
    <div className="space-y-5">
      <Top p={p} name={d.client.name}>
        <span role="status" className="text-sm text-muted-foreground">{w.state === 'saving' ? 'Saving…' : w.state === 'waiting' ? 'Not saved yet' : 'Saved'}</span>
        {step === 'send' ? <Button variant="outline" onClick={() => void download(`/api/proposals/${p.id}/pdf`, `Proposal ${p.number.replaceAll('/', '-')}.pdf`)}><Download className="h-4 w-4" /> Download PDF</Button> : <Button onClick={() => void go(STEPS[at + 1][0])}>Next: {STEPS[at + 1][1].toLowerCase()}</Button>}
      </Top>
      {w.error && <div className="flex flex-wrap items-center gap-3 rounded-lg border border-danger/40 bg-danger/5 px-4 py-3"><Problem e={w.error} />{w.error instanceof ApiError && w.error.status === 409 && <Button size="sm" variant="outline" onClick={async () => w.take(await api(`/api/proposals/${p.id}`))}>Open the newest</Button>}</div>}
      {p.version > 0 && <SentNote p={p} take={w.take} />}
      <nav aria-label="Steps" className="flex gap-1 overflow-x-auto border-b border-border">
        {STEPS.map(([k, label]) => <button key={k} ref={k === step ? inView : undefined} type="button" aria-current={k === step ? 'step' : undefined} onClick={() => void go(k)} className={cn('-mb-px flex cursor-pointer items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', k === step ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{ok[k] && <CircleCheck className="h-4 w-4 text-success" aria-label="Filled" />}{label}</button>)}
      </nav>
      <Problem e={setup.error} />
      {setup.data && (step === 'client' ? <ClientStep p={p} d={d} put={put} setup={setup.data} entity={w.entity} /> : step === 'services' ? <ServicesStep p={p} d={d} put={put} setup={setup.data} /> : step === 'documents' ? <DocsStep p={p} d={d} put={put} /> : <SendStep w={w} />)}
      {step !== 'send' && <div className="flex justify-end"><Button onClick={() => void go(STEPS[at + 1][0])}>Next: {STEPS[at + 1][1].toLowerCase()}</Button></div>}
    </div>
  )
}

function SentNote({ p, take }: { p: Proposal; take: (r: Proposal) => void }) {
  const [box, setBox] = useState<'yes' | 'copy' | null>(null)
  const back = useMutation({ mutationFn: () => api<Proposal>(`/api/proposals/${p.id}/withdraw`, { method: 'POST' }), onSuccess: take })
  const live = p.status !== 'withdrawn'
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-card px-4 py-3 text-sm">
      <p className="min-w-56 flex-1">{!live ? 'Withdrawn. The client’s link is closed until you send it again.' : p.changed ? `The client still sees version ${p.version}. Send it again to show them your changes.` : `Version ${p.version} sent ${dmy(p.sent_at!)}. ${p.opened_at ? `Opened ${fmtDateTime(p.opened_at)}.` : 'Not opened yet.'}`}</p>
      {live && <><Button size="sm" variant="outline" onClick={() => setBox('yes')}>Client accepted another way</Button><Button size="sm" variant="outline" disabled={back.isPending} onClick={() => back.mutate()}><Undo2 className="h-4 w-4" /> Withdraw</Button></>}
      <Button size="sm" variant="outline" onClick={() => setBox('copy')}><Copy className="h-4 w-4" /> Copy</Button>
      <Problem e={back.error} />
      {box === 'yes' && <SaidYes p={p} close={() => setBox(null)} />}
      {box === 'copy' && <NewProposal copy={{ id: p.id, entity: p.entity_id }} close={() => setBox(null)} />}
    </div>
  )
}

/** The client said yes on the phone, on paper, by email or in a meeting. */
function SaidYes({ p, close }: { p: Proposal; close: () => void }) {
  const qc = useQueryClient()
  const d = p.data
  const offers = d.pack?.options.filter((o) => !o.off) ?? []
  const [v, setV] = useState({ name: d.client.contact, designation: '', how: 'on the phone' })
  const [c, setC] = useState({ option: offers.length === 1 ? offers[0].key : '', extras: {} as Record<string, number>, services: d.services.filter((s) => s.optional).map((s) => s.ref) })
  const go = useMutation({ mutationFn: () => api(`/api/proposals/${p.id}/accept`, { body: { ...v, choice: c } }), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['proposal', p.id] }); void qc.invalidateQueries({ queryKey: ['proposals'] }); close() } })
  return (
    <Dialog title="Client accepted another way" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        {p.changed && <p className="rounded-md bg-warning/15 px-3 py-2 text-sm">This accepts version {p.version}, the one that was sent. Your later changes are not in it.</p>}
        <div className="grid gap-4 sm:grid-cols-2"><Field label="Who accepted"><Input required minLength={2} value={v.name} onChange={(e) => setV({ ...v, name: e.target.value })} /></Field><Field label="Designation" hint="optional"><Input value={v.designation} onChange={(e) => setV({ ...v, designation: e.target.value })} /></Field></div>
        <Field label="How"><Select value={v.how} onChange={(e) => setV({ ...v, how: e.target.value })}>{['on the phone', 'on paper', 'by email', 'in a meeting'].map((x) => <option key={x} value={x}>{x[0].toUpperCase() + x.slice(1)}</option>)}</Select></Field>
        {offers.length > 0 && <Field label="Package"><Select required value={c.option} onChange={(e) => setC({ ...c, option: e.target.value })}><option value="">Choose</option>{offers.map((o) => <option key={o.key} value={o.key}>{o.name}, {money(o.fee)}</option>)}</Select></Field>}
        {d.pack?.extras.map((x) => <Field key={x.key} label={x.name}><Input type="number" min={0} max={x.many ? 50 : 1} value={c.extras[x.key] ?? 0} onChange={(e) => setC({ ...c, extras: { ...c.extras, [x.key]: Number(e.target.value) } })} /></Field>)}
        {d.services.filter((s) => s.optional).map((s) => <Tick key={s.ref} on={c.services.includes(s.ref)} set={(on) => setC({ ...c, services: on ? [...c.services, s.ref] : c.services.filter((r) => r !== s.ref) })}>{s.name}</Tick>)}
        <Problem e={go.error} />
        <Button type="submit" disabled={go.isPending}>Mark as accepted</Button>
      </form>
    </Dialog>
  )
}

// ---- 1. firm and client ------------------------------------------------------------------------------------------------
function ClientStep({ p, d, put, setup, entity }: { p: Proposal; d: PData; put: Put; setup: SetupAll; entity: (id: number) => void }) {
  const c = d.client
  const [old, setOld] = useState(!!c.tracker_id || (!c.name && !!setup.clients.length))
  const set = (x: Partial<PData['client']>) => put({ client: { ...c, ...x } })
  const typed = (name: string) => {
    const t = old ? setup.clients.find((x) => x.name.toLowerCase() === name.trim().toLowerCase()) : undefined
    set(t ? { tracker_id: t.id, name: t.name, entity: t.entity ?? '', contact: t.contact ?? '', mobile: (t.mobile ?? '').slice(0, 20), email: t.email ?? '', address: (t.address ?? '').slice(0, 300) } : { tracker_id: null, name })
  }
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card className="space-y-3 p-4"><h2 className="text-sm font-semibold">Issued by</h2>{setup.entities.map((e) => <label key={e.id} className={cn('flex cursor-pointer items-center gap-3 rounded-lg border px-4 py-3 text-sm', e.id === p.entity_id ? 'border-primary bg-primary/5 font-medium' : 'border-border', p.version > 0 && e.id !== p.entity_id && 'opacity-50')}><input type="radio" name="firm" checked={e.id === p.entity_id} disabled={p.version > 0} onChange={() => entity(e.id)} className="h-4 w-4 accent-[var(--color-primary)]" />{e.name}</label>)}<p className="text-xs text-muted-foreground">Its letterhead, bank account and UPI are on the proposal. The tasks in Work Tracker are the same for both.</p></Card>
      <Card className="space-y-4 p-4">
        <h2 className="text-sm font-semibold">Client</h2>
        <div className="flex flex-wrap gap-5 text-sm">{([[true, 'A client in Work Tracker'], [false, 'New enquiry']] as const).map(([k, l]) => <label key={l} className="flex cursor-pointer items-center gap-2"><input type="radio" name="who" checked={old === k} onChange={() => { setOld(k); set({ tracker_id: null, name: '' }) }} className="h-4 w-4 accent-[var(--color-primary)]" />{l}</label>)}</div>
        <Field label="Name" note={old && c.name && !c.tracker_id ? <span className="text-danger">Choose a name from the list, or press New enquiry.</span> : !old ? 'It is added to Work Tracker only when it accepts and you press Add client.' : c.entity}><Input list={old ? 'clients' : undefined} autoComplete="off" maxLength={200} value={c.name} onChange={(e) => typed(e.target.value)} placeholder={old ? 'Type a few letters' : 'Company or person'} /></Field>
        {old && <datalist id="clients">{setup.clients.map((x) => <option key={x.id} value={x.name} />)}</datalist>}
        <div className="grid gap-4 sm:grid-cols-2"><Field label="Contact person"><Input maxLength={200} value={c.contact} onChange={(e) => set({ contact: e.target.value })} /></Field><Field label="WhatsApp number"><Input type="tel" maxLength={20} value={c.mobile} onChange={(e) => set({ mobile: e.target.value })} /></Field></div>
        <Field label="Email"><Input type="email" maxLength={200} value={c.email} onChange={(e) => set({ email: e.target.value })} /></Field>
        <Field label="Address"><Input maxLength={300} value={c.address} onChange={(e) => set({ address: e.target.value })} /></Field>
      </Card>
    </div>
  )
}

// ---- 2. services and fees ----------------------------------------------------------------------------------------------
function ServicesStep({ p, d, put, setup }: { p: Proposal; d: PData; put: Put; setup: SetupAll }) {
  const [find, setFind] = useState('')
  const [adding, setAdding] = useState(false)
  const terms = useUndo(d.terms, (t) => put({ terms: t }))
  const waits = (x: PData): PData => { const f = former(x); return f ? { ...x, services: x.services.map((s) => (s.waits || `svc:${s.ref}` === f ? s : { ...s, waits: f })) } : x }
  const toggle = (s: SetupAll['services'][0], on: boolean) => {
    if (!on) return put({ services: d.services.filter((x) => x.ref !== s.ref).map((x) => (x.waits === `svc:${s.ref}` ? { ...x, waits: '' } : x)) })
    const had = former(d)
    const next = { ...d, services: [...d.services, { ref: s.ref, kind: s.kind, name: s.name, scope: s.setup.scope, fee: s.setup.fee, optional: false, waits: had, days: s.setup.days, start: null, task: s.task ?? true }] }
    put({ services: had ? next.services : waits(next).services })
  }
  const pack = (id: number) => {
    const set = setup.packages.find((x) => x.id === id)
    if (!set) return put({ pack: null, services: d.services.map((x) => (x.waits.startsWith('grp:') ? { ...x, waits: '' } : x)) })
    const next = waits({ ...d, pack: { ...set.data, set_id: id } })
    put({ pack: next.pack, services: next.services })
  }
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[17rem_1fr]">
      <Card>
        <div className="border-b border-border p-4"><h2 className="mb-2 text-sm font-semibold">Package</h2><Select aria-label="Package" value={d.pack ? d.pack.set_id ?? -1 : ''} onChange={(e) => pack(Number(e.target.value))}><option value="">None</option>{setup.packages.map((x) => <option key={x.id} value={x.id}>{x.data.name}</option>)}{d.pack && !setup.packages.some((x) => x.id === d.pack!.set_id) && <option value={d.pack.set_id ?? -1}>{d.pack.name}</option>}</Select></div>
        <div className="space-y-3 border-b border-border p-4"><h2 className="text-sm font-semibold">Services</h2><div className="relative"><Search className="absolute right-3 top-2.5 h-4 w-4 text-muted-foreground" /><Input aria-label="Search services" placeholder="Search" value={find} onChange={(e) => setFind(e.target.value)} /></div></div>
        <div className="max-h-[26rem] space-y-4 overflow-y-auto p-4">
          {!setup.at && <p className="text-sm text-muted-foreground">Nothing has come from Work Tracker yet.</p>}
          {grouped(setup.services, find).map(([k, title, list]) => <div key={k} className="space-y-2"><p className="text-xs font-medium text-muted-foreground">{title}</p>{list.map((s) => <Tick key={s.ref} on={d.services.some((x) => x.ref === s.ref)} set={(on) => toggle(s, on)}>{s.name}</Tick>)}</div>)}
          {!!find.trim() && !grouped(setup.services, find).length && <p className="text-sm text-muted-foreground">No service with this name. Add it below.</p>}
        </div>
        <div className="border-t border-border p-4"><Button size="sm" variant="outline" className="w-full" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add your own service</Button><p className="mt-2 text-xs text-muted-foreground">For work that is not in Work Tracker, such as accounting or payroll.</p></div>
        {adding && <AddOwn name={grouped(setup.services, find).length ? '' : find.trim()} close={() => setAdding(false)} done={(s) => { setFind(''); toggle(s, true) }} />}
      </Card>
      <div className="min-w-0 space-y-4">
        {!setup.at && <NoLists />}
        {!d.pack && !d.services.length && setup.at && <Card className="p-8 text-center text-sm text-muted-foreground">Tick the services on the left, or choose a package.</Card>}
        {d.pack && <PackPart d={d} put={put} setup={setup} />}
        {d.services.map((s) => <ServiceCard key={s.ref} s={s} d={d} setup={setup} put={(x) => put({ services: d.services.map((y) => (y.ref === s.ref ? { ...y, ...x } : y)) })} drop={() => toggle({ ref: s.ref } as SetupAll['services'][0], false)} />)}
        {(d.pack || !!d.services.length) && <SumsCard p={p} d={d} put={put} />}
        <Card className="grid gap-4 p-4 md:grid-cols-2">
          <Field label="Remarks for the client" hint="optional"><Area rows={6} maxLength={1500} value={d.remarks} onChange={(e) => put({ remarks: e.target.value })} /></Field>
          <div><h3 className="mb-1 text-xs font-medium text-muted-foreground">Terms and conditions</h3><div className="rounded-lg border border-border"><Lines what="Term" add="Add a term" value={d.terms} set={terms.change} /></div>{terms.undo}</div>
        </Card>
      </div>
    </div>
  )
}

function Usual({ save }: { save: () => Promise<unknown> }) {
  const qc = useQueryClient()
  const go = useMutation({ mutationFn: save, onSuccess: () => qc.invalidateQueries({ queryKey: ['proposal-setup'] }) })
  return <><Problem e={go.error} /><Button size="sm" variant="outline" disabled={go.isPending} onClick={() => go.mutate()}>{go.isSuccess ? 'Saved as your usual list' : 'Save as my usual list'}</Button></>
}

function PackPart({ d, put, setup }: { d: PData; put: Put; setup: SetupAll }) {
  const pack = d.pack!
  const usual = setup.packages.find((x) => x.id === pack.set_id)
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center gap-3"><div className="mr-auto"><h2 className="text-base font-semibold">{pack.name}</h2><p className="text-xs text-muted-foreground">Changes here are for this client only.</p></div>{usual && <Usual save={() => api(`${SETUP}/packages/${usual.id}`, { method: 'PUT', body: { ...usual.data, groups: pack.groups.map((g) => ({ ...g, lines: g.lines.map((l) => ({ ...l, on: l.on.filter((k) => usual.data.options.some((o) => o.key === k)) })) })) } })} />}</div>
      <PackTable here pack={pack} set={(x) => put({ pack: x })} />
    </section>
  )
}

function ServiceCard({ s, d, setup, put, drop }: { s: PService; d: PData; setup: SetupAll; put: (x: Partial<PService>) => void; drop: () => void }) {
  const [open, setOpen] = useState(false)
  const usual = setup.services.find((x) => x.ref === s.ref)
  const others = [...(d.pack?.groups.map((g) => [`grp:${g.key}`, g.name]) ?? []), ...d.services.filter((x) => x.ref !== s.ref && x.waits !== `svc:${s.ref}`).map((x) => [`svc:${x.ref}`, x.name])]
  const lines = s.scope.reduce((n, g) => n + g.lines.length, 0)
  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-2"><h3 className="text-sm font-semibold">{s.name}</h3><Badge>{s.ref.startsWith('own:') ? 'Your own' : KINDS.find(([k]) => k === s.kind)![2]}</Badge><span className="ml-auto flex items-center gap-1"><Link2 className="px-1" onClick={() => setOpen(true)}>Scope{lines ? `, ${lines} ${lines === 1 ? 'line' : 'lines'}` : ', empty'}</Link2><BinButton label={`Remove ${s.name}`} onClick={drop} /></span></div>
      <FeeFields fee={s.fee} set={(fee) => put({ fee })}>
        <Field label="Starts"><Select value={s.waits} onChange={(e) => put({ waits: e.target.value })}><option value="">When the client accepts</option>{others.map(([k, l]) => <option key={k} value={k}>After {l}</option>)}</Select></Field>
        {s.kind === 'recurring' ? <Field label="From" hint="optional"><Input type="date" value={s.start ?? ''} onChange={(e) => put({ start: e.target.value || null })} /></Field> : <Field label="Days to finish"><Input type="number" min={1} max={1500} value={s.days || ''} onChange={(e) => put({ days: Number(e.target.value) })} /></Field>}
      </FeeFields>
      <Tick on={s.optional} set={(optional) => put({ optional })}>The client may leave this out</Tick>
      {s.ref.startsWith('own:') && <Tick on={s.task} set={(task) => put({ task })}>Make a task in Work Tracker when the client accepts</Tick>}
      {open && <Dialog wide title={`Scope of ${s.name}`} close={() => setOpen(false)}><div className="space-y-4"><p className="text-sm text-muted-foreground">Changes here are for this client only.</p><ScopeEditor value={s.scope} set={(scope) => put({ scope })} /><div className="flex flex-wrap items-center gap-3 border-t border-border pt-4"><Button onClick={() => setOpen(false)}>Done</Button>{usual && <Usual save={() => api(`${SETUP}/services/${s.ref}`, { method: 'PUT', body: { ...usual.setup, scope: s.scope } })} />}</div></div></Dialog>}
    </Card>
  )
}

function SumsCard({ p, d, put }: { p: Proposal; d: PData; put: Put }) {
  const rows: [string, Sums][] = d.pack ? d.pack.options.filter((o) => !o.off && p.sums[o.key]).map((o) => [o.name, p.sums[o.key]]) : p.sums[''] ? [['', p.sums['']]] : []
  const counted = d.advance === 'half' || d.advance === 'full'
  const yearly = d.services.filter((s) => s.fee.kind === 'year' && Number(s.fee.amount))
  const later = d.services.filter((s) => !['once', 'year'].includes(s.fee.kind))
  const cols = ([['once', 'One time'], ['month', 'Every month'], ['quarter', 'Every quarter'], ['year', 'Every year']] as const).filter(([k]) => rows.some(([, s]) => Number(s[k]) || (k === 'month' && s.grows)))
  return (
    <Card className="space-y-4 p-4">
      <h3 className="text-sm font-semibold">Totals, GST extra</h3>
      <div className="overflow-x-auto"><table className="text-sm"><thead><tr className="text-left text-xs text-muted-foreground [&>th]:pb-1 [&>th]:pr-10 [&>th]:font-medium">{d.pack && <th>Package</th>}{cols.map(([k, l]) => <th key={k}>{l}</th>)}<th>Advance with GST</th></tr></thead><tbody>{rows.map(([name, s]) => <tr key={name} className="[&>td]:whitespace-nowrap [&>td]:py-1 [&>td]:pr-10">{d.pack && <td>{name}</td>}{cols.map(([k]) => <td key={k} className="font-semibold">{k === 'month' && s.grows ? 'from ' : ''}{money(s[k])}</td>)}<td className="font-semibold">{money(s.advance_total)}</td></tr>)}</tbody></table></div>
      {d.services.some((s) => s.optional) && <p className="text-xs text-muted-foreground">With every service taken, also those that the client may leave out.</p>}
      <div className="grid gap-3 sm:grid-cols-3">
        <Field label="Advance to ask for" note="The UPI QR code carries this amount."><Select value={d.advance} onChange={(e) => put({ advance: e.target.value as PData['advance'] })}><option value="half">Half of the fees below</option><option value="full">All of the fees below</option><option value="amount">An amount</option><option value="none">No advance</option></Select></Field>
        {d.advance === 'amount' && <Field label="Advance, before GST"><Money value={d.advance_amount} onChange={(advance_amount) => put({ advance_amount })} placeholder="0" /></Field>}
        <Field label="GST, %"><Input type="number" min={0} max={40} step="0.01" value={Number(d.gst_rate)} onChange={(e) => put({ gst_rate: e.target.value || '0' })} /></Field>
      </div>
      {counted && (
        <div className="space-y-2 text-sm">
          <p className="text-xs font-medium text-muted-foreground">The advance is counted on{d.pack ? `, for ${rows[0][0]}` : ''}</p>
          <ul className="max-w-md divide-y divide-border rounded-lg border border-border">{rows[0]?.[1].advance_parts.map(([n, v], i) => <li key={i} className="flex justify-between gap-4 px-3 py-2"><span>{n}</span><span className="font-medium">{money(v)}</span></li>)}</ul>
          {yearly.length > 0 && <Tick on={d.advance_year} set={(advance_year) => put({ advance_year })}>Count the first year of {yearly.map((s) => s.name).join(', ')}</Tick>}
          {later.length > 0 && <p className="text-xs text-muted-foreground">Not counted, as it is paid month by month or quarter by quarter: {later.map((s) => s.name).join(', ')}.</p>}
        </div>
      )}
    </Card>
  )
}

// ---- 3. documents ------------------------------------------------------------------------------------------------------
function DocsStep({ p, d, put }: { p: Proposal; d: PData; put: Put }) {
  const [edit, setEdit] = useState('')
  const [back, setBack] = useState<{ docs: Doc[]; off: string[]; name: string } | null>(null)
  const change = (docs: Doc[], x: Partial<PData> = {}) => { setBack(null); put({ docs, ...x }) }
  const label = (k: string) => p.names[k] ?? d.services.find((s) => `svc:${s.ref}` === k)?.name ?? ''
  const waits = [...new Set([...d.docs.map((x) => x.stage), ...d.services.map((s) => s.waits && `after:${s.waits}`)].filter((s) => s.startsWith('after:')))]
  const stages: [string, string, string][] = [['now', 'Needed now', 'Asked as soon as the client accepts.'], ...waits.map((s): [string, string, string] => [s, `Later, after ${label(s.slice(6)) || 'the first work'}`, 'Nothing to send yet.']), ['start', 'Later, when the regular work starts', '']]
  const drop = (id: string, on: string) => {
    const x = d.docs.find((y) => y.id === id)!
    const rest = d.docs.filter((y) => y !== x)
    const target = rest.findIndex((y) => y.id === on)
    if (target >= 0) rest.splice(target, 0, { ...x, stage: rest[target].stage })
    else rest.push({ ...x, stage: on.slice(6) })
    change(rest)
  }
  const step = (id: string, by: number) => {
    const x = d.docs.find((y) => y.id === id)!
    const mates = d.docs.filter((y) => y.stage === x.stage)
    const next = mates[mates.indexOf(x) + by]
    if (!next) { const s = stages[stages.findIndex(([k]) => k === x.stage) + by]; if (s) change(d.docs.map((y) => (y === x ? { ...y, stage: s[0] } : y))); return }
    change(d.docs.map((y) => (y === x ? next : y === next ? x : y)))
  }
  const { handle, mark } = useDrag(drop, step)
  const put1 = (id: string, x: Partial<Doc>) => change(d.docs.map((y) => (y.id === id ? { ...y, ...x } : y)))
  const add = (stage: string) => { const id = `own${newKey()}`; change([...d.docs, { id, name: 'New document', help: '', stage, need: [], ours: false, own: true }]); setEdit(id) }
  const remove = (x: Doc) => { setBack({ docs: d.docs, off: d.docs_off, name: x.name }); put({ docs: d.docs.filter((y) => y !== x), docs_off: x.own ? d.docs_off : [...d.docs_off, x.id] }) }
  const shared = d.docs.filter((x) => x.need.length > 1).length
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_17rem]">
      <div className="space-y-4">
        {stages.map(([k, title, about]) => (
          <Card key={k} data-drop={`stage:${k}`} className={mark(`stage:${k}`)}>
            <div className="border-b border-border px-4 py-3"><h2 className="text-sm font-semibold">{title}</h2>{about && <p className="text-xs text-muted-foreground">{about}</p>}</div>
            <ul className="divide-y divide-border">
              {d.docs.filter((x) => x.stage === k).map((x) => (
                <li key={x.id} data-drop={x.id} className={cn('flex min-h-12 flex-wrap items-center gap-2 px-3 py-1.5 text-sm', mark(x.id))}>
                  {handle(x.id, x.name)}
                  {edit === x.id ? (
                    <div className="grid min-w-0 flex-1 gap-3 py-2 sm:grid-cols-2">
                      <Field label="Document"><Input autoFocus maxLength={300} value={x.name} onFocus={(e) => { if (x.name === 'New document') e.target.select() }} onChange={(e) => put1(x.id, { name: e.target.value })} /></Field><Field label="Help for the client" hint="optional"><Input maxLength={200} value={x.help} onChange={(e) => put1(x.id, { help: e.target.value })} /></Field>
                      <Field label="When"><Select value={x.stage} onChange={(e) => put1(x.id, { stage: e.target.value })}>{stages.map(([s, l]) => <option key={s} value={s}>{l}</option>)}</Select></Field>
                      <Tick className="self-end pb-2" on={x.ours} set={(ours) => put1(x.id, { ours })}>We will have it or prepare it</Tick>
                      <div><Link2 disabled={!x.name.trim()} onClick={() => setEdit('')}>Done</Link2></div>
                    </div>
                  ) : (
                    <><span className="min-w-40 flex-1">{x.name}{(x.help || x.ours) && <span className="block text-xs text-muted-foreground">{x.help || 'We will have this'}</span>}</span><span className="flex flex-wrap gap-1">{x.need.map((n) => label(n) && <Badge key={n}>{label(n)}</Badge>)}</span><span className="flex"><PencilButton label={`Change ${x.name}`} onClick={() => setEdit(x.id)} /><BinButton label={`Remove ${x.name}`} onClick={() => remove(x)} /></span></>
                  )}
                </li>
              ))}
            </ul>
            <Link2 className="px-4 py-2.5" onClick={() => add(k)}><Plus className="h-4 w-4" /> Add a document</Link2>
          </Card>
        ))}
        {back && <div role="status" className="sticky bottom-4 flex w-fit items-center gap-5 rounded-lg bg-foreground px-4 py-3 text-sm text-background shadow-lg">“{back.name}” removed<button type="button" className="cursor-pointer font-semibold underline underline-offset-2" onClick={() => { put({ docs: back.docs, docs_off: back.off }); setBack(null) }}>Undo</button></div>}
      </div>
      <div className="space-y-4 lg:sticky lg:top-4">
        <Card className="space-y-1 p-4 text-sm"><h2 className="font-semibold">{d.docs.length} documents</h2><p className="text-muted-foreground">{shared ? `${shared} ${shared === 1 ? 'is' : 'are'} needed for more than one service, and asked only once.` : 'Each one is asked only once.'}</p></Card>
        {p.alike.slice(0, 1).map((x) => (
          <Card key={x.pair} className="space-y-3 p-4 text-sm">
            <h2 className="font-semibold">Are these the same?</h2>
            {[[x.a_name, x.a_need], [x.b_name, x.b_need]].map(([n, need], i) => <p key={i}>{n as string}<span className="block text-xs text-muted-foreground">{(need as string[]).map(label).filter(Boolean).join(', ')}</span></p>)}
            <div className="flex gap-2"><Button size="sm" onClick={() => change(d.docs.filter((y) => y.id !== x.b), { docs_same: { ...d.docs_same, [x.b]: x.a } })}>Same, ask once</Button><Button size="sm" variant="outline" onClick={() => put({ docs_apart: [...d.docs_apart, x.pair] })}>Different</Button></div>
          </Card>
        ))}
        <Card className="p-4 text-sm"><h2 className="font-semibold">To change when it is asked</h2><p className="text-muted-foreground">Drag a document to another box, or press its pencil. This changes only this proposal.</p></Card>
      </div>
    </div>
  )
}

// ---- 4. preview and send -----------------------------------------------------------------------------------------------
type Sent = { link: string; text: string; subject: string; proposal: Proposal }
function SendStep({ w }: { w: ReturnType<typeof useDraft> }) {
  const { p, data: d, put, save, take } = w
  const nav = useNavigate()
  const [msg, setMsg] = useState<(Sent & { how: 'whatsapp' | 'email' }) | null>(null)
  const [sure, setSure] = useState(false)
  const saved = w.state === 'saved'
  const bare = d.pages.scope ? d.services.filter((s) => !s.scope.some((x) => x.lines.length)) : []
  const { data, error, isFetching } = useQuery<{ pages: string[] }>({ queryKey: ['proposal-pages', p.id, p.rev, p.entity_id], queryFn: () => api(`/api/proposals/${p.id}/pages`), enabled: saved, placeholderData: (x) => x, staleTime: 0, gcTime: 0, retry: false })
  const go = useMutation({
    mutationFn: async (how: 'whatsapp' | 'email') => { if (!(await save())) throw new Error('Save it first: see the message above.'); return { ...(await api<Sent>(`/api/proposals/${p.id}/send`, { method: 'POST' })), how } },
    onSuccess: (r) => { take(r.proposal); setMsg(r) },
  })
  const drop = useMutation({ mutationFn: () => api(`/api/proposals/${p.id}`, { method: 'DELETE' }), onSuccess: () => nav('/proposals/list') })
  const c = d.client
  const pages = (k: keyof PData['pages'], label: string) => <Tick on={d.pages[k]} set={(v) => put({ pages: { ...d.pages, [k]: v } })}>{label}</Tick>
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_18rem]">
      <div className="relative min-h-64 rounded-lg bg-[oklch(0.93_0.005_265)] p-4">
        <Problem e={error} />
        {!data && !error && <p className="p-8 text-center text-sm text-muted-foreground">Drawing the pages…</p>}
        <div className={cn('grid grid-cols-2 gap-4 transition-opacity xl:grid-cols-3', isFetching && 'opacity-60')}>{data?.pages.map((x, i) => <a key={i} href={x} onClick={(e) => { e.preventDefault(); void look(p.id) }} title="Open the PDF"><img src={x} alt={`Page ${i + 1}`} className="w-full shadow-md" /></a>)}</div>
      </div>
      <div className="space-y-4 lg:sticky lg:top-4">
        <Card className="space-y-4 p-4">
          <Field label="Contact person"><Input value={c.contact} maxLength={200} onChange={(e) => put({ client: { ...c, contact: e.target.value } })} /></Field>
          <Field label="WhatsApp number"><Input type="tel" value={c.mobile} maxLength={20} onChange={(e) => put({ client: { ...c, mobile: e.target.value } })} /></Field>
          <Field label="Email"><Input type="email" value={c.email} maxLength={200} onChange={(e) => put({ client: { ...c, email: e.target.value } })} /></Field>
          <Field label="Valid until"><Input type="date" value={d.valid_until ?? ''} onChange={(e) => put({ valid_until: e.target.value || null })} /></Field>
          {saved && p.missing.length > 0 && <ul className="list-disc space-y-1 pl-4 text-sm text-danger">{p.missing.map((m) => <li key={m}>{m}</li>)}</ul>}
          {bare.length > 0 && <p className="text-sm text-muted-foreground">No scope is written for {bare.map((s) => s.name).join(', ')}, so only the name shows. You can add lines under Services and fees.</p>}
          <Problem e={go.error} />
          <div className="grid gap-2"><Button className="bg-wa hover:opacity-90" disabled={go.isPending || (saved && p.missing.length > 0)} onClick={() => go.mutate('whatsapp')}><MessageCircle className="h-4 w-4" /> Send on WhatsApp</Button><Button variant="outline" disabled={go.isPending || (saved && p.missing.length > 0)} onClick={() => go.mutate('email')}><Mail className="h-4 w-4" /> Send by email</Button></div>
          <p className="text-xs text-muted-foreground">WhatsApp or your email opens with the message and link ready. You press Send.</p>
        </Card>
        <Card className="space-y-2.5 p-4"><h2 className="text-sm font-semibold">Pages</h2>{pages('intro', 'Introduction and What we do')}{pages('scope', 'Scope of each service')}{pages('docs', 'Document checklist')}{pages('payment', 'Payment details')}<p className="text-xs text-muted-foreground">For a small job, untick the introduction to get a short proposal.</p></Card>
        {!p.version && (sure ? <div className="space-y-2 text-sm"><p>Delete this draft?</p><div className="flex gap-2"><Button size="sm" variant="danger" onClick={() => drop.mutate()}>Delete</Button><Button size="sm" variant="outline" onClick={() => setSure(false)}>Keep it</Button></div></div> : <Button size="sm" variant="ghost" className="text-danger" onClick={() => setSure(true)}>Delete this draft</Button>)}
      </div>
      {msg && <SendBox m={msg} to={msg.how === 'whatsapp' ? c.mobile : c.email} close={() => setMsg(null)} />}
    </div>
  )
}

const look = async (id: number) => { const url = URL.createObjectURL(await api<Blob>(`/api/proposals/${id}/pdf`)); window.open(url, '_blank') }

function SendBox({ m, to: first, close }: { m: Sent & { how: 'whatsapp' | 'email' }; to: string; close: () => void }) {
  const wa = m.how === 'whatsapp'
  const [to, setTo] = useState(first)
  const [text, setText] = useState(m.text)
  const [copied, setCopied] = useState(false)
  const number = wa ? waNumber(to) : null
  const bad = !!to.trim() && (wa ? !number : !/^\S+@\S+\.\S+$/.test(to.trim()))
  const href = wa ? `https://wa.me/${number ?? ''}?text=${encodeURIComponent(text)}` : `mailto:${encodeURIComponent(to.trim())}?subject=${encodeURIComponent(m.subject)}&body=${encodeURIComponent(text)}`
  return (
    <Dialog title={wa ? 'Send on WhatsApp' : 'Send by email'} close={close}>
      <div className="space-y-4">
        <Field label={wa ? 'Mobile number' : 'Email address'} note={bad ? <span className="text-danger">{wa ? 'Enter a 10-digit mobile number' : 'Check this address'}</span> : undefined}><Input value={to} aria-invalid={bad} onChange={(e) => setTo(e.target.value)} placeholder={wa ? 'Empty to choose in WhatsApp' : 'name@example.com'} /></Field>
        <Field label="Message"><Area rows={13} value={text} onChange={(e) => setText(e.target.value)} /></Field>
        <div className="flex flex-wrap items-center gap-3"><a href={bad ? undefined : href} {...(wa ? { target: '_blank', rel: 'noopener noreferrer' } : {})} className={cn('inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary', bad && 'pointer-events-none opacity-50')}>{wa ? 'Open WhatsApp' : 'Open email'}</a><Button variant="outline" onClick={() => void navigator.clipboard.writeText(m.link).then(() => setCopied(true))}><Copy className="h-4 w-4" /> {copied ? 'Copied' : 'Copy the link'}</Button></div>
        <p className="text-xs text-muted-foreground">You press Send there. Anyone with this link can read and accept the proposal, so send it only to the client.</p>
      </div>
    </Dialog>
  )
}

// ---- accepted or declined ----------------------------------------------------------------------------------------------
const TONES: Record<string, 'high' | 'medium' | 'neutral' | 'info'> = { completed: 'high', waiting: 'medium', wip: 'info', on: 'high' }
function Finished({ p }: { p: Proposal }) {
  const qc = useQueryClient()
  const { data: setup } = useSetup()
  const [box, setBox] = useState<'add' | 'copy' | 'task' | null>(null)
  const d = p.data
  const a = p.answer!
  const t = p.tracker
  const yes = p.status === 'accepted'
  const more = t?.waiting ?? []
  const wait = yes && p.work > 0 && (!t?.made || more.length > 0) && (!!t?.client || !!t?.add) && !t?.problem
  useEffect(() => { if (!wait) return; const x = setInterval(() => void qc.invalidateQueries({ queryKey: ['proposal', p.id] }), 15_000); return () => clearInterval(x) }, [wait, p.id, qc])
  const option = d.pack?.options.find((o) => o.key === a.choice?.option)
  const took = [option && `${option.name}, ${d.pack!.name}`, ...(d.pack?.extras ?? []).filter((x) => a.choice?.extras[x.key]).map((x) => `${x.name}${a.choice!.extras[x.key] > 1 ? ` x ${a.choice!.extras[x.key]}` : ''}`), ...d.services.filter((s) => !s.optional || a.choice?.services.includes(s.ref)).map((s) => s.name)].filter(Boolean)
  return (
    <div className="space-y-5">
      <Top p={p} name={d.client.name}><Button variant="outline" onClick={() => setBox('copy')}><Copy className="h-4 w-4" /> Copy to a new one</Button><Button variant="outline" onClick={() => void download(`/api/proposals/${p.id}/pdf?what=accepted`, `Proposal ${p.number.replaceAll('/', '-')}.pdf`)}><Download className="h-4 w-4" /> Download PDF</Button></Top>
      <Card className="space-y-2 p-4 text-sm">
        <h2 className="flex items-center gap-2 text-base font-semibold">{yes ? <CircleCheck className="h-5 w-5 text-success" /> : <X className="h-5 w-5 text-danger" />}{yes ? 'Accepted' : 'Declined'} {fmtDateTime(a.at)}</h2>
        {yes ? <p>By {[a.name, a.designation].filter(Boolean).join(', ')}{a.how === 'link' ? ', on the proposal’s own page' : `, ${a.how}. Recorded by ${a.staff}`}. Version {a.version}.</p> : <p>{a.reason ? `Reason: ${a.reason}` : 'No reason was given.'}</p>}
      </Card>
      {yes && (
        <div className="grid items-start gap-4 lg:grid-cols-2">
          <Card className="p-4 text-sm"><h2 className="mb-2 font-semibold">What the client took</h2><ul className="list-disc space-y-1 pl-5">{took.map((x) => <li key={x as string}>{x}</li>)}</ul></Card>
          <Card className="space-y-3 p-4 text-sm">
            <h2 className="font-semibold">Work Tracker</h2>
            {t?.made ? <><p>{t.client_name}</p>{t.problem && <p className="text-danger">{t.problem}</p>}<ul className="divide-y divide-border">{t.progress?.map((x) => <li key={x.key} className="flex items-center justify-between gap-3 py-2"><span>{x.label.replace(/: [^:]*$/, '')}{x.due && <span className="block text-xs text-muted-foreground">Due {dmy(x.due)}</span>}</span><Badge tone={TONES[x.status] ?? 'neutral'} className="shrink-0">{x.label.match(/: ([^:]*)$/)?.[1]}</Badge></li>)}{more.map((x, i) => <li key={`w${i}`} className="flex items-center justify-between gap-3 py-2"><span>{x.title}{x.due && <span className="block text-xs text-muted-foreground">Due {dmy(x.due)}</span>}</span><Badge className="shrink-0">On its way</Badge></li>)}</ul></>
              : !p.work ? <p>No task was asked for in this proposal. Add one here if you want it in Work Tracker.</p>
              : wait ? <p>{t!.client ? `${setup?.clients.find((c) => c.id === t!.client)?.name ?? 'The client'} is chosen.` : 'The client is being added.'} Its {p.work === 1 ? 'task is' : `${p.work} tasks are`} made within about a minute.</p>
              : <><p>{t?.problem ?? 'This client is not in Work Tracker yet.'}</p><Button onClick={() => setBox('add')}>Add client and create tasks</Button></>}
            <Button variant="outline" onClick={() => setBox('task')}><Plus className="h-4 w-4" /> Add a task</Button>
          </Card>
          <Invoices p={p} />
        </div>
      )}
      {box === 'task' && <AddTask id={p.id} close={() => setBox(null)} />}
      {box === 'add' && <AddClient id={p.id} name={d.client.name} close={() => setBox(null)} />}
      {box === 'copy' && <NewProposal copy={{ id: p.id, entity: p.entity_id }} close={() => setBox(null)} />}
    </div>
  )
}
