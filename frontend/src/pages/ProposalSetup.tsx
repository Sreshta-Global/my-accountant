import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, Plus, Search, Trash2, Upload } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Area, Field, Lines, useUndo } from '@/components/proposals/bits'
import { AddOwn, OwnFields, type OwnValue } from '@/components/proposals/OwnService'
import { PackTable } from '@/components/proposals/PackTable'
import { DocsEditor, FeeFields, ScopeEditor } from '@/components/proposals/Service'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api } from '@/lib/api'
import { SETUP, grouped, newKey, type Pack, type Setup, type SetupAll } from '@/lib/proposals'
import { cn } from '@/lib/utils'
import { Problem } from '@/pages/Registrations'

export const useSetup = () => useQuery<SetupAll>({ queryKey: ['proposal-setup'], queryFn: () => api(SETUP) })

/** Asks before leaving with something not saved. */
function useKeep(dirty: boolean) {
  useEffect(() => {
    if (!dirty) return
    const h = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', h)
    return () => window.removeEventListener('beforeunload', h)
  }, [dirty])
}

const Head = ({ title, text, children }: { title: string; text: string; children?: ReactNode }) => (
  <div className="flex flex-wrap items-start justify-between gap-3"><div><h1 className="text-xl font-semibold">{title}</h1><p className="text-sm text-muted-foreground">{text}</p></div><div className="flex flex-wrap items-center gap-2">{children}</div></div>
)
const Saved = ({ show }: { show: boolean }) => (show ? <span role="status" className="inline-flex items-center gap-1 text-sm text-[oklch(0.42_0.12_150)]"><Check className="h-4 w-4" /> Saved</span> : null)
export const NoLists = () => <Card><CardContent className="p-6 text-sm">The services come from Work Tracker by themselves, about a minute after both apps are updated and connected. Nothing has come yet.</CardContent></Card>

// ---- services ----------------------------------------------------------------------------------------------------------
export function ServicesPage() {
  const { data, error } = useSetup()
  const [q, setQ] = useSearchParams()
  const [find, setFind] = useState('')
  const [adding, setAdding] = useState(false)
  const at = data?.services.find((s) => s.ref === q.get('service')) ?? data?.services[0]
  const has = (s: SetupAll['services'][0]) => s.setup.scope.some((g) => g.lines.length)
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Services and fees" text="The usual scope, fee and documents of each service. A proposal starts from these, and you can still change it there."><Button disabled={!data} onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add your own service</Button></Head>
      <Problem e={error} />
      {adding && <AddOwn close={() => setAdding(false)} done={(s) => setQ({ service: s.ref })} />}
      {data && !data.at && <NoLists />}
      {at && (
        <div className="grid items-start gap-4 lg:grid-cols-[17rem_1fr]">
          <Card className="lg:sticky lg:top-4">
            <div className="relative border-b border-border p-3"><Search className="absolute right-6 top-5.5 h-4 w-4 text-muted-foreground" /><Input aria-label="Search services" placeholder="Search" value={find} onChange={(e) => setFind(e.target.value)} /></div>
            <div className="max-h-[22rem] overflow-y-auto p-2 lg:max-h-[calc(100vh-11rem)]">
              {grouped(data!.services, find).map(([k, title, list]) => {
                return <div key={k} className="mb-2"><p className="px-2 py-1 text-xs font-medium text-muted-foreground">{title}</p>{list.map((s) => <button key={s.ref} type="button" aria-current={s === at} onClick={() => setQ({ service: s.ref })} className={cn('flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-muted', s === at && 'bg-primary/10 font-medium text-primary')}><span className="flex-1">{s.name}</span>{!has(s) && <span className="text-xs font-normal text-muted-foreground">No scope</span>}</button>)}</div>
              })}
            </div>
          </Card>
          <ServiceForm key={at.ref} s={at} />
        </div>
      )}
    </div>
  )
}

function ServiceForm({ s }: { s: SetupAll['services'][0] }) {
  const qc = useQueryClient()
  const [v, setV] = useState<Setup>(s.setup)
  const [dirty, setDirty] = useState(false)
  useKeep(dirty)
  const put = (x: Partial<Setup>) => { setV({ ...v, ...x }); setDirty(true); save.reset() }
  const [own, setOwn] = useState<OwnValue>({ name: s.name, kind: s.kind === 'onetime' ? 'onetime' : 'recurring', task: s.task ?? true })
  const [sure, setSure] = useState(false)
  const drop = useMutation({ mutationFn: () => api(`${SETUP}/services/${s.ref}`, { method: 'DELETE' }), onSuccess: () => { setDirty(false); void qc.invalidateQueries({ queryKey: ['proposal-setup'] }) } })
  const save = useMutation({ mutationFn: () => api(`${SETUP}/services/${s.ref}`, { method: 'PUT', body: s.own ? { ...v, own } : v }), onSuccess: () => { setDirty(false); void qc.invalidateQueries({ queryKey: ['proposal-setup'] }) } })
  const { change, undo } = useUndo(v.gives, (gives) => put({ gives }))
  return (
    <div className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-center gap-3"><h2 className="mr-auto text-base font-semibold">{s.name}</h2><Saved show={save.isSuccess} />{s.own && (sure ? <span className="flex flex-wrap items-center gap-2 text-sm">Delete it? Proposals that have it keep it.<Button size="sm" variant="danger" disabled={drop.isPending} onClick={() => drop.mutate()}>Delete</Button><Button size="sm" variant="ghost" onClick={() => setSure(false)}>Cancel</Button></span> : <Button variant="ghost" onClick={() => setSure(true)}><Trash2 className="h-4 w-4" /> Delete</Button>)}<Button disabled={!dirty || save.isPending} onClick={() => save.mutate()}>Save</Button></div>
      <Problem e={save.error ?? drop.error} />
      {s.own && <Card className="space-y-4 p-4"><h3 className="text-sm font-semibold">Your own service</h3><OwnFields v={own} put={(x) => { setOwn({ ...own, ...x }); setDirty(true); save.reset() }} /></Card>}
      <Card className="space-y-3 p-4"><h3 className="text-sm font-semibold">Usual fee</h3><FeeFields fee={v.fee} set={(fee) => put({ fee })}>{(s.own ? own.kind : s.kind) !== 'recurring' && <Field label="Days to finish"><Input type="number" min={1} max={1500} value={v.days || ''} onChange={(e) => put({ days: Number(e.target.value) })} /></Field>}</FeeFields></Card>
      <Card className="space-y-3 p-4"><h3 className="text-sm font-semibold">Scope of work</h3><ScopeEditor value={v.scope} set={(scope) => put({ scope })} /></Card>
      <Card><h3 className="px-4 pt-4 text-sm font-semibold">Documents from the client</h3><DocsEditor value={v.docs} set={(docs) => put({ docs })} /></Card>
      <Card><h3 className="px-4 pt-4 text-sm font-semibold">Documents we have when it is done</h3><p className="px-4 text-xs text-muted-foreground">A later service that needs one of these doesn't ask the client for it.</p><Lines what="Document" add="Add a document" value={v.gives} set={change} />{undo && <div className="px-4 pb-3">{undo}</div>}</Card>
    </div>
  )
}

// ---- packages ----------------------------------------------------------------------------------------------------------
export function PackagesPage() {
  const { data, error } = useSetup()
  const qc = useQueryClient()
  const [q, setQ] = useSearchParams()
  const at = data?.packages.find((p) => p.id === Number(q.get('set'))) ?? data?.packages[0]
  const add = useMutation({ mutationFn: (body: Pack) => api<{ id: number }>(`${SETUP}/packages`, { body }), onSuccess: async (r) => { await qc.invalidateQueries({ queryKey: ['proposal-setup'] }); setQ({ set: String(r.id) }) } })
  const fresh = (): Pack => ({ set_id: null, name: 'New package set', options: ['Basic', 'Standard', 'Premium'].map((name, i) => ({ key: newKey(), name, about: '', fee: '0', best: i === 1, off: false })), groups: [], extras: [], note: '', excludes: '', docs: [], gives: [] })
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Packages" text="The usual packages. In a proposal you can change the fees and lines for that client only."><Button variant="outline" disabled={!data || add.isPending} onClick={() => add.mutate(fresh())}>New set</Button></Head>
      <Problem e={error ?? add.error} />
      {data && data.packages.length > 1 && <Tabs value={String(at?.id)} onChange={(v) => setQ({ set: v })} items={data.packages.map((p) => ({ value: String(p.id), label: p.data.name }))} />}
      {at && <PackForm key={at.id} id={at.id} data={at.data} copy={(p) => add.mutate({ ...p, name: `${p.name}, copy` })} gone={() => { setQ({}); void qc.invalidateQueries({ queryKey: ['proposal-setup'] }) }} />}
    </div>
  )
}

function PackForm({ id, data, copy, gone }: { id: number; data: Pack; copy: (p: Pack) => void; gone: () => void }) {
  const qc = useQueryClient()
  const [v, setV] = useState(data)
  const [dirty, setDirty] = useState(false)
  const [sure, setSure] = useState(false)
  useKeep(dirty)
  const set = (p: Pack) => { setV(p); setDirty(true); save.reset() }
  const save = useMutation({ mutationFn: () => api(`${SETUP}/packages/${id}`, { method: 'PUT', body: v }), onSuccess: () => { setDirty(false); void qc.invalidateQueries({ queryKey: ['proposal-setup'] }) } })
  const drop = useMutation({ mutationFn: () => api(`${SETUP}/packages/${id}`, { method: 'DELETE' }), onSuccess: gone })
  const { change, undo } = useUndo(v.gives, (gives) => set({ ...v, gives }))
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Name of the set" className="min-w-60 flex-1"><Input maxLength={300} value={v.name} onChange={(e) => set({ ...v, name: e.target.value })} className="font-semibold" /></Field>
        <Saved show={save.isSuccess} />
        <Button variant="outline" onClick={() => copy(v)}><Copy className="h-4 w-4" /> Copy to a new set</Button>
        <Button disabled={!dirty || save.isPending} onClick={() => save.mutate()}>Save</Button>
      </div>
      <Problem e={save.error ?? drop.error} />
      <PackTable pack={v} set={set} />
      <Card><h3 className="px-4 pt-4 text-sm font-semibold">Documents from the client</h3><DocsEditor value={v.docs} set={(docs) => set({ ...v, docs })} groups={v.groups} /></Card>
      <Card><h3 className="px-4 pt-4 text-sm font-semibold">Documents we have when the company is formed</h3><p className="px-4 text-xs text-muted-foreground">Later work that needs one of these doesn't ask the client for it.</p><Lines what="Document" add="Add a document" value={v.gives} set={change} />{undo && <div className="px-4 pb-3">{undo}</div>}</Card>
      {sure ? <div className="flex flex-wrap items-center gap-3 text-sm">Delete this set? Proposals already made keep their lines.<Button size="sm" variant="danger" disabled={drop.isPending} onClick={() => drop.mutate()}>Delete</Button><Button size="sm" variant="outline" onClick={() => setSure(false)}>Keep it</Button></div> : <Button size="sm" variant="ghost" className="text-danger" onClick={() => setSure(true)}><Trash2 className="h-4 w-4" /> Delete this set</Button>}
    </div>
  )
}

// ---- the firms ---------------------------------------------------------------------------------------------------------
type What = 'logo' | 'cover' | 'intro' | 'about' | 'qr'
type Details = { address?: string; website?: string; email?: string; phone?: string; gstin?: string; signatory?: string; designation?: string; intro?: string; about?: string; offers?: string[]; terms?: string[]; gst_rate?: number; books_org?: number | null }
type Bank = { account_name?: string; account_no?: string; bank?: string; ifsc?: string; upi?: string; upi_name?: string; own_qr?: boolean }
type Firm = { id: number; name: string; prefix: string; next_no: number; details: Details; bank: Bank; has: Record<What, boolean>; qr: string; updated_at: string }

export function FirmDetailsPage() {
  const { data, error } = useQuery<Firm[]>({ queryKey: ['proposal-firms'], queryFn: () => api(`${SETUP}/firms`) })
  const [id, setId] = useState('')
  const at = data?.find((f) => String(f.id) === id) ?? data?.[0]
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Firm details" text="Printed on every proposal of that firm. Only Super Admins can open this page." />
      <Problem e={error} />
      {data && <Tabs value={String(at?.id)} onChange={setId} items={data.map((f) => ({ value: String(f.id), label: f.name }))} />}
      {at && <FirmForm key={at.id} f={at} />}
    </div>
  )
}

function FirmForm({ f }: { f: Firm }) {
  const qc = useQueryClient()
  const [v, setV] = useState({ name: f.name, prefix: f.prefix, next_no: f.next_no, details: f.details, bank: f.bank })
  const [again, setAgain] = useState(f.bank.account_no ?? '')
  const [dirty, setDirty] = useState(false)
  useKeep(dirty)
  const put = (x: Partial<typeof v>) => { setV({ ...v, ...x }); setDirty(true); save.reset() }
  const det = (k: keyof Details) => ({ value: (v.details[k] as string) ?? '', onChange: (e: { target: { value: string } }) => put({ details: { ...v.details, [k]: e.target.value } }) })
  const bank = (k: keyof Bank) => ({ value: (v.bank[k] as string) ?? '', onChange: (e: { target: { value: string } }) => put({ bank: { ...v.bank, [k]: e.target.value } }) })
  const digits = (s?: string) => (s ?? '').replace(/\s/g, '')
  const twice = digits(v.bank.account_no) === digits(again)
  const save = useMutation({ mutationFn: () => api<Firm>(`${SETUP}/firms/${f.id}`, { method: 'PUT', body: v }), onSuccess: () => { setDirty(false); void qc.invalidateQueries({ queryKey: ['proposal-firms'] }); void qc.invalidateQueries({ queryKey: ['proposal-setup'] }) } })
  const terms = useUndo(v.details.terms ?? [], (t) => put({ details: { ...v.details, terms: t } }))
  const offers = useUndo(v.details.offers ?? [], (o) => put({ details: { ...v.details, offers: o } }))
  return (
    <div className="space-y-4">
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <Card className="space-y-4 p-4">
            <h2 className="text-sm font-semibold">Letterhead</h2>
            <Picture f={f} what="logo" label="Logo" className="h-16 w-44 object-contain" />
            <Field label="Name"><Input maxLength={200} value={v.name} onChange={(e) => put({ name: e.target.value })} /></Field>
            <Field label="Address"><Input maxLength={300} {...det('address')} /></Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Website"><Input {...det('website')} /></Field><Field label="Email"><Input type="email" {...det('email')} /></Field>
              <Field label="Phone"><Input type="tel" {...det('phone')} /></Field><Field label="GSTIN"><Input {...det('gstin')} /></Field>
              <Field label="Signed by"><Input {...det('signatory')} /></Field><Field label="Designation"><Input {...det('designation')} /></Field>
            </div>
          </Card>
          <Card className="grid gap-4 p-4 sm:grid-cols-3"><h2 className="text-sm font-semibold sm:col-span-3">Numbers and GST</h2><Field label="Numbers start with"><Input maxLength={12} value={v.prefix} onChange={(e) => put({ prefix: e.target.value.toUpperCase() })} /></Field><Field label="Next number"><Input type="number" min={1} value={v.next_no || ''} onChange={(e) => put({ next_no: Number(e.target.value) })} /></Field><Field label="GST on the fees, %"><Input type="number" min={0} max={40} step="0.01" value={v.details.gst_rate ?? 18} onChange={(e) => put({ details: { ...v.details, gst_rate: Number(e.target.value) } })} /></Field></Card>
        </div>
        <div className="space-y-4">
          <Card className="space-y-4 p-4">
            <h2 className="text-sm font-semibold">Bank account</h2>
            <Field label="Account name"><Input autoComplete="off" placeholder="As in the bank" {...bank('account_name')} /></Field>
            <div className="grid gap-4 sm:grid-cols-2">
              <Field label="Account number"><Input autoComplete="off" inputMode="numeric" {...bank('account_no')} /></Field>
              <Field label="Type it again" note={!twice && again ? <span className="text-danger">The two numbers are not the same</span> : undefined}><Input autoComplete="off" inputMode="numeric" value={again} onPaste={(e) => e.preventDefault()} onChange={(e) => { setAgain(e.target.value); setDirty(true) }} /></Field>
              <Field label="Bank and branch"><Input autoComplete="off" {...bank('bank')} /></Field><Field label="IFSC"><Input autoComplete="off" maxLength={11} placeholder="11 characters" {...bank('ifsc')} /></Field>
            </div>
          </Card>
          <Card className="space-y-4 p-4">
            <h2 className="text-sm font-semibold">UPI</h2>
            <div className="flex flex-wrap items-start gap-4">
              <div className="min-w-56 flex-1 space-y-4">
                <Field label="UPI ID"><Input autoComplete="off" placeholder="name@bank" {...bank('upi')} /></Field>
                <Field label="Name on UPI"><Input autoComplete="off" {...bank('upi_name')} /></Field>
                <div className="space-y-2 text-sm">
                  {[[false, 'Make the QR code from the UPI ID'], [true, 'Use the QR picture from my bank']].map(([own, text]) => <label key={String(own)} className="flex cursor-pointer items-center gap-2.5"><input type="radio" name={`qr${f.id}`} checked={!!v.bank.own_qr === own} onChange={() => put({ bank: { ...v.bank, own_qr: own as boolean } })} className="h-4 w-4 accent-[var(--color-primary)]" />{text}</label>)}
                </div>
              </div>
              {v.bank.own_qr ? <Picture f={f} what="qr" label="QR picture" className="h-36 w-36 object-contain" /> : f.qr ? <img src={f.qr} alt="QR code of the saved UPI ID" className="h-36 w-36 rounded-lg border border-border bg-white p-1.5" /> : <p className="w-36 text-xs text-muted-foreground">The QR code shows here after you save the UPI ID.</p>}
            </div>
            <p className="text-xs text-muted-foreground">{v.bank.own_qr ? 'The client types the amount after scanning this one.' : 'On a proposal the code also carries the advance and the proposal number.'} Scan it once with your own phone and check the name.</p>
          </Card>
        </div>
      </div>
      <Card className="space-y-4 p-4">
        <h2 className="text-sm font-semibold">First pages of the proposal</h2>
        <div className="flex flex-wrap gap-6">{([['cover', 'Cover'], ['intro', 'Introduction'], ['about', 'What we do']] as const).map(([k, l]) => <Picture key={k} f={f} what={k} label={`${l} picture`} className="h-28 w-40 object-cover" />)}</div>
        <div className="grid gap-4 md:grid-cols-2"><Field label="Introduction" note={`${(v.details.intro ?? '').length} of 1,100 letters`}><Area rows={9} maxLength={1100} {...det('intro')} /></Field><Field label="What we do" note={`${(v.details.about ?? '').length} of 600 letters`}><Area rows={9} maxLength={600} {...det('about')} /></Field></div>
        <div className="grid gap-4 md:grid-cols-2">
          <div><h3 className="mb-1 text-xs font-medium text-muted-foreground">Services in “What we do”, up to 6</h3><div className="rounded-lg border border-border"><Lines what="Service" add="Add a service" value={v.details.offers ?? []} set={offers.change} /></div>{offers.undo}</div>
          <div><h3 className="mb-1 text-xs font-medium text-muted-foreground">Usual terms and conditions</h3><div className="rounded-lg border border-border"><Lines what="Term" add="Add a term" value={v.details.terms ?? []} set={terms.change} /></div>{terms.undo}</div>
        </div>
      </Card>
      <div className="flex flex-wrap items-center justify-end gap-3"><Problem e={save.error} /><Saved show={save.isSuccess} /><Button disabled={!dirty || !twice || save.isPending} onClick={() => save.mutate()}>Save</Button></div>
    </div>
  )
}

function Picture({ f, what, label, className }: { f: Firm; what: What; label: string; className: string }) {
  const qc = useQueryClient()
  const url = `${SETUP}/firms/${f.id}/pictures/${what}`
  const has = f.has[what]
  const { data } = useQuery({ queryKey: ['proposal-picture', f.id, what, f.updated_at], enabled: has, staleTime: Infinity, queryFn: async () => URL.createObjectURL(await api<Blob>(url)) })
  const done = () => void qc.invalidateQueries({ queryKey: ['proposal-firms'] })
  const add = useMutation({ mutationFn: (file: File) => { const form = new FormData(); form.append('file', file); return api(url, { form }) }, onSuccess: done })
  const drop = useMutation({ mutationFn: () => api(url, { method: 'DELETE' }), onSuccess: done })
  return (
    <div className="space-y-2">
      <p className="text-xs font-medium text-muted-foreground">{label}</p>
      {has && data ? <img src={data} alt={label} className={cn('rounded-md border border-border bg-white', className)} /> : <div className={cn('flex items-center justify-center rounded-md border border-dashed border-border text-xs text-muted-foreground', className)}>No picture</div>}
      <div className="flex items-center gap-1">
        <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-border bg-card px-2.5 text-xs font-medium focus-within:outline-2 focus-within:outline-primary hover:bg-muted"><Upload className="h-3.5 w-3.5" /> {add.isPending ? 'Adding…' : has ? 'Change' : 'Choose a picture'}<input type="file" accept="image/png,image/jpeg" className="sr-only" aria-label={`Choose the ${label}`} onChange={(e) => { const x = e.target.files?.[0]; e.target.value = ''; if (x) add.mutate(x) }} /></label>
        {has && what !== 'logo' && <Button size="icon" variant="ghost" aria-label={`Remove the ${label}`} title="Remove" onClick={() => drop.mutate()}><Trash2 className="h-4 w-4" /></Button>}
      </div>
      <Problem e={add.error ?? drop.error} />
    </div>
  )
}

