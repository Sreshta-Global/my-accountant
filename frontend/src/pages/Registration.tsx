import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Copy, Download, ExternalLink, FileText, Loader2, PenLine } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Documents, FileIcon, UploadButton, kb, useReg } from '@/components/RegDocs'
import { RegForm } from '@/components/RegForm'
import { SendMenu } from '@/components/RegSend'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { TONE, type Choices, type Details, type Otp, type Reg, type RegItem } from '@/lib/registration'
import { cn } from '@/lib/utils'
import { DeleteReg, PortalLink, Problem } from '@/pages/Registrations'

type Tab = 'details' | 'documents' | 'papers' | 'register'
type Edit = { d: Details; by: string; rev: number; known?: string[] }
const START: Record<Reg['stage'], Tab> = { details: 'details', documents: 'documents', ready: 'register', applied: 'register', query: 'register', done: 'register', closed: 'details' }
const Side = ({ title, children }: { title: string; children: ReactNode }) => <Card><CardContent className="space-y-3 text-sm"><h2 className="font-semibold">{title}</h2>{children}</CardContent></Card>
const Split = ({ children }: { children: ReactNode }) => <div className="grid items-start gap-5 lg:grid-cols-[minmax(0,1fr)_21rem]">{children}</div>

export function RegistrationCasePage() {
  const { id = '' } = useParams()
  return <Case key={id} id={id} />
}

function Case({ id }: { id: string }) {
  const [q, setQ] = useSearchParams()
  const nav = useNavigate()
  const [drop, setDrop] = useState(false)
  const [edit, setEdit] = useState<Edit | null>(null) // typed and not saved yet; kept while other tabs are looked at
  const { data: r, error } = useQuery<Reg>({
    queryKey: ['registration', Number(id)], queryFn: () => api(`/api/registrations/${id}`),
    refetchInterval: (x) => { const d = x.state.data; return d?.otp ? 3_000 : d?.tracker_files.some((f) => f.state === 'sorting') || d?.items.some((i) => i.files.some((f) => f.state === 'reading')) ? 2_500 : 20_000 },
  })
  const { client, setClientOrg } = useAuth()
  // the client chosen on top follows the registration
  useEffect(() => { if (r && client && r.client_id !== client.id) setClientOrg(r.client_id) /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [r?.client_id])
  useEffect(() => {
    if (!edit) return
    const stay = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stay)
    return () => window.removeEventListener('beforeunload', stay)
  }, [edit])
  if (!r) return error ? <Card className="mx-auto max-w-lg"><CardContent className="space-y-3 p-6 text-sm"><Problem e={error} /><Link className="text-primary underline" to="/gst/registration">See all registrations</Link></CardContent></Card> : <p className="text-sm text-muted-foreground">Opening…</p>
  const tab = (['details', 'documents', 'papers', 'register'] as const).find((t) => t === q.get('tab')) ?? START[r.stage]
  const go = (t: Tab) => setQ({ tab: t }, { replace: true })
  const papers = r.items.filter((i) => i.paper && !i.off)
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to="/gst/registration" className="text-xs text-muted-foreground hover:underline">Registration</Link>
          <h1 className="text-xl font-semibold">{r.title}</h1>
          <p className="text-sm text-muted-foreground"><b className="font-medium text-foreground">{r.client}</b>. {[[r.type, r.about].filter(Boolean).join(', '), r.needed_by && `Needed by ${dmy(r.needed_by)}`].filter(Boolean).join('. ')}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="text-right"><Badge tone={TONE[r.stage]}>{r.now}</Badge><p className="mt-1 text-xs text-muted-foreground">{r.next}</p></div>
          <Handler r={r} />
          {r.tracker_url && <a href={r.tracker_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 text-sm text-primary hover:underline">Work Tracker <ExternalLink className="h-3.5 w-3.5" /></a>}
        </div>
      </div>
      <Tabs value={tab} onChange={go} items={[{ value: 'details', label: 'Details' }, { value: 'documents', label: 'Documents' }, { value: 'papers', label: 'Papers to sign', count: papers.length || undefined }, { value: 'register', label: 'Register' }]} />
      {r.closed && <Card className="p-4 text-sm">This registration was stopped: {r.closed_note} <Reopen r={r} /></Card>}
      {tab === 'details' && <DetailsTab r={r} edit={edit} setEdit={setEdit} next={() => go('documents')} />}
      {tab === 'documents' && <Documents r={r} toPapers={() => go('papers')} />}
      {tab === 'papers' && <Papers r={r} items={papers} />}
      {tab === 'register' && <Register r={r} go={go} />}
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        {!r.closed && r.can_edit && !r.gstin && <Stop r={r} />}
        {r.can_delete && <button type="button" className="cursor-pointer text-sm text-muted-foreground hover:text-danger" onClick={() => setDrop(true)}>Delete this registration</button>}
      </div>
      {drop && <DeleteReg r={r} close={() => setDrop(false)} done={() => { setEdit(null); nav('/gst/registration', { replace: true }) }} />}
    </div>
  )
}

function Handler({ r }: { r: Reg }) {
  const done = useReg(r)
  const { data } = useQuery<{ id: number; name: string }[]>({ queryKey: ['reg-people', r.id], queryFn: () => api(`/api/registrations/${r.id}/people`), enabled: r.can_edit })
  const go = useMutation({ mutationFn: (user_id: number | null) => api(`/api/registrations/${r.id}/handler`, { method: 'PUT', body: { user_id } }), onSuccess: done })
  if (!r.can_edit || !data) return r.handler ? <span className="text-sm">Handled by {r.handler}</span> : null
  return <label className="block text-xs text-muted-foreground"><span className="block">Handled by</span><Select className="mt-0.5 w-44 text-foreground" disabled={go.isPending} value={r.handler_id ?? ''} onChange={(e) => go.mutate(Number(e.target.value) || null)}><option value="">{r.handler_id ? 'Nobody' : r.handler ?? 'Nobody yet'}</option>{data.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}</Select></label>
}

function Stop({ r }: { r: Reg }) {
  const done = useReg(r)
  const [note, setNote] = useState<string | null>(null)
  const go = useMutation({ mutationFn: () => api(`/api/registrations/${r.id}/close`, { body: { note } }), onSuccess: async () => { await done(); setNote(null) } })
  if (note === null) return <button type="button" className="cursor-pointer text-sm text-muted-foreground hover:text-danger" onClick={() => setNote('')}>Stop this registration</button>
  return (
    <form className="flex flex-wrap items-end gap-2" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
      <div className="w-80 max-w-full"><Label>Why is it stopped?</Label><Input autoFocus aria-label="Why is it stopped" required minLength={3} maxLength={300} value={note} onChange={(e) => setNote(e.target.value)} /></div>
      <Button variant="danger" disabled={go.isPending}>Stop it</Button><Button type="button" variant="ghost" onClick={() => setNote(null)}>Cancel</Button><Problem e={go.error} />
    </form>
  )
}
function Reopen({ r }: { r: Reg }) {
  const done = useReg(r)
  const go = useMutation({ mutationFn: () => api(`/api/registrations/${r.id}/reopen`, { method: 'POST' }), onSuccess: done })
  return <><button type="button" className="cursor-pointer text-primary hover:underline" onClick={() => go.mutate()}>Open it again</button><Problem e={go.error} /></>
}

// ---- Details --------------------------------------------------------------------------------------------------------
function DetailsTab({ r, edit, setEdit, next }: { r: Reg; edit: Edit | null; setEdit: (e: Edit | null) => void; next: () => void }) {
  const qc = useQueryClient()
  const { data: choices } = useQuery<Choices>({ queryKey: ['reg-choices'], queryFn: () => api('/api/registrations/choices'), staleTime: Infinity })
  const known = edit || r.arn ? null : r.filled // empty answers that Work Tracker has; kept when a person saves
  const d = edit?.d ?? known?.details ?? r.details
  const unsaved = !!edit || !!known
  const by = edit?.by ?? r.needed_by ?? ''
  const off = !r.can_edit || !!r.arn
  const put = (x: Partial<Edit>) => setEdit({ d, by, rev: edit?.rev ?? r.rev, known: edit ? edit.known : known?.what, ...x })
  const save = useMutation({
    mutationFn: (confirm: boolean) => api(`/api/registrations/${r.id}/details`, { method: 'PUT', body: { details: d, needed_by: by || null, rev: edit?.rev ?? r.rev, confirm } }),
    onSuccess: async (_, confirm) => { await qc.invalidateQueries({ queryKey: ['registration', r.id] }); setEdit(null); if (confirm) { next(); window.scrollTo(0, 0) } },
  })
  const gaps = known?.gaps ?? r.gaps
  const moved = !!edit && edit.rev !== r.rev
  return (
    <Split>
      <div className="min-w-0 space-y-4">
        {r.answered_at && !r.confirmed && <p className="rounded-lg bg-primary/8 px-4 py-3 text-sm">The client has answered. Check each answer with the papers, then save.</p>}
        {(known || edit?.known) && <p className="rounded-lg bg-primary/8 px-4 py-3 text-sm"><b className="font-medium">Filled in from Work Tracker:</b> {(known?.what ?? edit?.known ?? []).join(', ')}. Check them, then save.</p>}
        {!r.confirmed && r.tracker_files.length > 0 && <p className="rounded-lg bg-primary/8 px-4 py-3 text-sm"><b className="font-medium">{r.tracker_files.length} {r.tracker_files.length === 1 ? 'file' : 'files'} from Work Tracker:</b> they show under their documents once you press Save and see the checklist.</p>}
        {choices && <RegForm d={d} set={(x) => put({ d: x })} choices={choices} off={off} />}
        {!off && (
          <div className="sticky bottom-0 z-10 flex flex-wrap items-center justify-end gap-3 border-t border-border bg-background/95 py-3">
            {moved && <p role="alert" className="mr-auto max-w-md text-sm text-danger">These answers were changed by the client or someone else meanwhile. Copy what you typed, then <button type="button" className="cursor-pointer underline" onClick={() => setEdit(null)}>show the new answers</button>.</p>}
            <Problem e={save.error} />
            {unsaved && !r.confirmed && <Button variant="outline" disabled={save.isPending} onClick={() => save.mutate(false)}>Save for later</Button>}
            <Button disabled={save.isPending || (r.confirmed && !unsaved)} onClick={() => save.mutate(true)}>{save.isPending && <Loader2 className="h-4 w-4 animate-spin" />}{r.confirmed ? 'Save the changes' : 'Save and see the checklist'}</Button>
          </div>
        )}
      </div>
      <div className="space-y-4 lg:sticky lg:top-4">
        {!r.confirmed && r.can_edit && (
          <Side title="Let the client answer">
            <p className="text-muted-foreground">{r.open_to_client ? r.answered_at ? 'They have answered. You confirm the answers here.' : 'The questions are open in the client login. What they save shows here.' : 'The same questions open in the client login. You confirm the answers.'}</p>
            {unsaved ? <p className="text-xs text-muted-foreground">{edit ? 'Save what you typed first.' : 'Save what was filled in first.'}</p> : <SendMenu r={r} what="questions" label={r.open_to_client ? 'Remind them' : 'Send the questions'} outline />}
          </Side>
        )}
        <Side title="Needed by"><Input type="date" aria-label="Needed by" disabled={off} value={by} onChange={(e) => put({ by: e.target.value })} /></Side>
        {gaps.length > 0 && !edit && <Side title={`${gaps.length} still open`}><ul className="max-h-80 list-disc space-y-1 overflow-y-auto pl-4 text-muted-foreground">{gaps.map((g) => <li key={g}>{g}</li>)}</ul></Side>}
        {r.arn && <Side title="Filed"><p className="text-muted-foreground">The application is filed, so these answers stay as they were.</p></Side>}
      </div>
    </Split>
  )
}

// ---- Papers to sign -------------------------------------------------------------------------------------------------
function Papers({ r, items }: { r: Reg; items: RegItem[] }) {
  const nav = useNavigate()
  const [id, setId] = useState(items[0]?.id)
  const i = items.find((x) => x.id === id) ?? items[0]
  const draft = useMutation({ mutationFn: (iid: number) => api<{ id: number }>(`/api/registrations/items/${iid}/draft`, { method: 'POST' }), onSuccess: (x) => nav(`/drafting/notices/draft/${x.id}`) })
  if (!r.confirmed) return <Card className="p-6 text-sm text-muted-foreground">Fill in Details first. The letters are made from those answers.</Card>
  if (!i) return <Card className="p-6 text-sm text-muted-foreground">Nothing has to be signed for this registration. The premises are not used by consent, and the person who signs needs no authorisation.</Card>
  const plain = (x: RegItem) => x.name.replace(/,? signed.*$/, '')
  const own = i.paper === 'noc' || i.paper === 'undertaking'
  const said = (x: RegItem) => (x.status === 'ok' ? 'Signed and checked' : x.status === 'again' ? 'Asked again' : x.files.length ? 'Signed copy to check' : x.sent_at ? 'Sent for signature' : x.letter ? 'Ready to send' : x.draft ? 'Being written' : 'Not written yet')
  return (
    <Split>
      <Card className="min-w-0">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-5 py-3">
          <h2 className="font-semibold">{plain(i)}</h2>
          {i.letter && <div className="flex gap-2">{(['docx', 'pdf'] as const).map((k) => <Button key={k} size="sm" variant="outline" onClick={() => void download(`/api/registrations/items/${i.id}/letter.${k}`, `${plain(i)}, ${r.client}.${k}`)}><Download className="h-3.5 w-3.5" /> {k === 'pdf' ? 'PDF' : 'Word'}</Button>)}</div>}
        </div>
        {i.letter ? (
          <>
            {i.letter.lost.length > 0 && <p className="border-b border-border bg-warning/10 px-5 py-3 text-sm">Fill these in Details first: {i.letter.lost.join(', ')}</p>}
            {/* made and cleaned on the server from the firm's wording and escaped answers */}
            <div className="letter px-6 py-6 text-[14.5px] leading-relaxed sm:px-10 [&_h3]:mb-3 [&_h3]:text-center [&_h3]:font-semibold [&_li]:mb-1 [&_ol]:mb-3 [&_ol]:list-decimal [&_ol]:pl-6 [&_p]:mb-3 [&_table]:my-3 [&_table]:w-full [&_td]:border [&_td]:border-border [&_td]:p-2 [&_ul]:list-disc [&_ul]:pl-6" dangerouslySetInnerHTML={{ __html: i.letter.html }} />
          </>
        ) : (
          <div className="space-y-3 px-6 py-10 text-center text-sm">
            <p className="text-muted-foreground">{i.draft ? 'It is being written in Drafting. It shows here once it is approved there.' : 'Written in Drafting, with your own AI login. Names and numbers are hidden from the AI and put back after.'}</p>
            {r.can_edit && <Button className="mx-auto" disabled={draft.isPending} onClick={() => draft.mutate(i.id)}><PenLine className="h-4 w-4" /> {i.draft ? 'Open the draft' : 'Draft with AI'}</Button>}
            <Problem e={draft.error} />
          </div>
        )}
      </Card>
      <div className="space-y-4">
        {items.length > 1 && <Card className="divide-y divide-border">{items.map((x) => <button key={x.id} type="button" aria-pressed={x.id === i.id} onClick={() => setId(x.id)} className={cn('block w-full cursor-pointer px-4 py-3 text-left text-sm first:rounded-t-lg last:rounded-b-lg hover:bg-muted', x.id === i.id && 'bg-primary/8')}><span className="block font-medium">{plain(x)}</span><span className="text-xs text-muted-foreground">{said(x)}</span></button>)}</Card>}
        <Side title="Signed copy">
          <p className="text-muted-foreground">{own ? (i.paper === 'noc' ? "Follows the GST Department's format. Filled from Details." : 'Your firm’s wording. Filled from Details.') : i.letter ? 'Written and approved in Drafting.' : 'Send it once the letter is approved.'}</p>
          {r.can_edit && i.letter && i.letter.lost.length === 0 && i.status !== 'ok' && <SendMenu r={r} what="letter" item={i} label={i.sent_at ? 'Send again' : 'Send for signature'} outline={!!i.files.length} />}
          {i.sent_at && !i.files.length && <p className="text-xs text-muted-foreground">Sent on {dmy(i.sent_at)}. Not received yet.</p>}
          {i.files.map((f) => <p key={f.id} className="flex items-center gap-2 break-all"><FileIcon />{f.filename}</p>)}
          {i.status === 'ok' && <p><Badge tone="high">Checked</Badge> {i.checked_by}</p>}
          {r.can_edit && i.status !== 'ok' && <UploadButton r={r} i={i} label="Upload the signed copy" />}
          {i.files.length > 0 && i.status !== 'ok' && <Link className="block text-primary hover:underline" to="?tab=documents" replace>Open and check it in Documents</Link>}
        </Side>
        {!own && i.letter && i.draft_id && <Side title="Drafting"><Link className="text-primary hover:underline" to={`/drafting/notices/draft/${i.draft_id}`}>Open the draft</Link></Side>}
      </div>
    </Split>
  )
}

// ---- Register -------------------------------------------------------------------------------------------------------
function CopyButton({ text, label }: { text: string; label: string }) {
  const [ok, setOk] = useState(false)
  const t = useRef(0)
  useEffect(() => () => clearTimeout(t.current), [])
  return <button type="button" aria-label={`Copy ${label}`} disabled={!text} onClick={() => void navigator.clipboard.writeText(text).then(() => { setOk(true); clearTimeout(t.current); t.current = window.setTimeout(() => setOk(false), 1600) })} className="inline-flex cursor-pointer items-center gap-1.5 whitespace-nowrap rounded px-1.5 py-1 text-xs font-medium text-primary hover:bg-primary/10 focus-visible:outline-2 focus-visible:outline-primary disabled:invisible">{ok ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}{ok ? 'Copied' : 'Copy'}</button>
}

function Register({ r, go }: { r: Reg; go: (t: Tab) => void }) {
  const waiting = r.items.filter((i) => !i.off && i.must && i.status !== 'ok')
  if (r.stage === 'details' || r.stage === 'documents') {
    return (
      <Card><CardContent className="space-y-3 p-6 text-sm">
        <h2 className="font-semibold">Not ready to register yet</h2>
        {r.stage === 'details' ? <p className="text-muted-foreground">Details are not confirmed yet.</p> : waiting.length > 0 && <><p className="text-muted-foreground">These are still to be checked by you:</p><ul className="list-disc space-y-1 pl-5">{waiting.map((i) => <li key={i.id}>{i.name}</li>)}</ul></>}
        {r.stage === 'documents' && r.gaps.length > 0 && <><p className="text-muted-foreground">These answers are still open in Details:</p><ul className="list-disc space-y-1 pl-5">{r.gaps.map((g) => <li key={g}>{g}</li>)}</ul></>}
        <Button variant="outline" onClick={() => go(r.stage === 'details' || !waiting.length ? 'details' : 'documents')}>{r.stage === 'details' || !waiting.length ? 'Open Details' : 'Open Documents'}</Button>
      </CardContent></Card>
    )
  }
  return (
    <Split>
      <div className="min-w-0 space-y-4">
        {r.arn && <After r={r} />}
        {!r.arn && <Card className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm"><p className="max-w-xl">Open the portal, choose New Registration, and copy each answer. The application is signed with {r.signs_by}. The app never signs in to the portal.</p><PortalLink /></Card>}
        <Card className="overflow-hidden">
          {r.sheet.map((p, k) => (
            <section key={k} aria-label={p.title}>
              <h3 className="border-y border-border bg-muted px-5 py-2 text-[13px] font-semibold first:border-t-0">{p.title}</h3>
              {p.note && <p className="px-5 pt-2 text-xs text-muted-foreground">{p.note}</p>}
              <dl className="divide-y divide-border">{p.rows.map((x, j) => <div key={j} className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)_5rem] items-center gap-3 px-5 py-1.5 text-sm"><dt className="text-muted-foreground">{x.label}</dt><dd className="break-words">{x.value || <span className="text-muted-foreground">Not given</span>}</dd><dd className="text-right"><CopyButton text={x.value} label={x.label} /></dd></div>)}</dl>
            </section>
          ))}
        </Card>
      </div>
      <div className="space-y-4">
        {!r.gstin && r.can_edit && <OtpCard r={r} />}
        <Uploads r={r} />
        {!r.arn && r.can_edit && <FromPortal r={r} />}
      </div>
    </Split>
  )
}

function OtpCard({ r }: { r: Reg }) {
  const qc = useQueryClient()
  const [now, setNow] = useState(() => Date.now())
  const o = r.otp
  useEffect(() => { if (!o) return; const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [o])
  const fresh = () => qc.invalidateQueries({ queryKey: ['registration', r.id] })
  const ask = useMutation({ mutationFn: (wanted: Otp['wanted']) => api(`/api/registrations/${r.id}/otp`, { body: { wanted } }), onSuccess: () => { setNow(Date.now()); return fresh() } })
  const used = useMutation({ mutationFn: () => api(`/api/registrations/${r.id}/otp`, { method: 'DELETE' }), onSuccess: fresh })
  const left = o ? Math.max(0, Math.round((new Date(o.until).getTime() - now) / 1000)) : 0
  const code = (label: string, v: string | null) => <div><p className="text-xs text-muted-foreground">{label}</p><div className="mt-1 flex min-h-10 items-center justify-between gap-1 rounded-md border border-border px-3">{v ? <><b className="text-base tracking-[0.15em]">{v}</b><CopyButton text={v} label={label} /></> : <span className="text-muted-foreground">Waiting</span>}</div></div>
  return (
    <Side title="OTP from the client">
      {o && left > 0 ? (
        <>
          <div role="status" className="space-y-3">{o.wanted !== 'email' && code('Mobile OTP', o.mobile)}{o.wanted !== 'mobile' && code('Email OTP', o.email)}</div>
          <p className="text-xs text-muted-foreground">The client types it in their login. It goes away in {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')} and is not kept.</p>
          <div className="flex gap-2"><Button size="sm" variant="outline" onClick={() => used.mutate()}>Used, remove it</Button><Button size="sm" variant="ghost" onClick={() => ask.mutate(o.wanted)}>Ask again</Button></div>
        </>
      ) : (
        <>
          <p className="text-muted-foreground">When the portal has sent it, ask the client here. They type it in their login.</p>
          <div className="flex flex-wrap gap-2"><Button size="sm" disabled={ask.isPending || !r.login} onClick={() => ask.mutate('both')}>Ask for both</Button><Button size="sm" variant="outline" disabled={ask.isPending || !r.login} onClick={() => ask.mutate('mobile')}>Mobile only</Button><Button size="sm" variant="outline" disabled={ask.isPending || !r.login} onClick={() => ask.mutate('email')}>Email only</Button></div>
          {!r.login && <p className="text-xs text-muted-foreground">Nobody from this client has an admin login yet. Ask them on the phone.</p>}
        </>
      )}
      <Problem e={ask.error ?? used.error} />
    </Side>
  )
}

function Uploads({ r }: { r: Reg }) {
  const { data, error } = useQuery<{ item_id: number; name: string; size: number | null; problem: string | null }[]>({ queryKey: ['reg-uploads', r.id], queryFn: () => api(`/api/registrations/${r.id}/uploads`), staleTime: 60_000 })
  const zip = useMutation({ mutationFn: () => download(`/api/registrations/${r.id}/uploads.zip`, `For the GST portal, ${r.client}.zip`) })
  return (
    <Side title="Files to upload">
      <p className="text-muted-foreground">Named and sized for the portal.</p>
      {!data && !error && <p className="flex items-center gap-2 text-muted-foreground"><Loader2 className="h-4 w-4 animate-spin" /> Preparing</p>}
      <ul className="space-y-2.5">{data?.map((f) => <li key={f.item_id} className="flex items-start gap-2"><FileText className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" /><div className="min-w-0 flex-1"><p className="break-words font-medium">{f.name}</p>{f.problem ? <p className="text-xs text-danger">{f.problem}</p> : <p className="text-xs text-muted-foreground">{kb(f.size ?? 0)}</p>}</div>{f.size !== null && <button type="button" aria-label={`Download ${f.name}`} className="cursor-pointer rounded p-1 text-primary hover:bg-muted" onClick={() => void download(`/api/registrations/items/${f.item_id}/upload`, f.name)}><Download className="h-4 w-4" /></button>}</li>)}</ul>
      {data && !data.length && <p className="text-muted-foreground">No file has to be uploaded.</p>}
      {!!data?.some((f) => f.size) && <Button variant="outline" size="sm" disabled={zip.isPending} onClick={() => zip.mutate()}><Download className="h-3.5 w-3.5" /> Download all</Button>}
      <Problem e={error ?? zip.error} />
    </Side>
  )
}

function usePortal(r: Reg) {
  const done = useReg(r)
  return useMutation({ mutationFn: (body: Record<string, string | null>) => api<{ note: string | null }>(`/api/registrations/${r.id}/portal`, { method: 'PUT', body }), onSuccess: done })
}

function FromPortal({ r }: { r: Reg }) {
  const go = usePortal(r)
  const [trn, setTrn] = useState(r.trn ?? '')
  const [arn, setArn] = useState('')
  return (
    <Side title="From the portal">
      <p className="text-muted-foreground">Save these as you get them.</p>
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); go.mutate({ trn: trn || null }) }}><div className="flex-1"><Label>TRN</Label><Input aria-label="TRN" placeholder="15 digits" maxLength={20} value={trn} onChange={(e) => setTrn(e.target.value)} /></div><Button variant="outline" disabled={go.isPending || trn === (r.trn ?? '')}>Save</Button></form>
      {r.trn_until && <p className="text-xs text-muted-foreground">Finish by {dmy(r.trn_until)}. The TRN ends after 15 days.</p>}
      <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); go.mutate({ arn }) }}><div className="flex-1"><Label>ARN</Label><Input aria-label="ARN" placeholder="After filing" maxLength={20} value={arn} onChange={(e) => setArn(e.target.value.toUpperCase())} /></div><Button variant="outline" disabled={go.isPending || !arn}>Save</Button></form>
      <Problem e={go.error} />
    </Side>
  )
}

const today = () => { const d = new Date(); return new Date(d.getTime() - d.getTimezoneOffset() * 60_000).toISOString().slice(0, 10) }

/** After filing: the answer of the officer, the GSTIN, and the bank account within 30 days. */
function After({ r }: { r: Reg }) {
  const go = usePortal(r)
  const done = useReg(r)
  const [q, setQ] = useState<{ on: string; note: string } | null>(null)
  const [gstin, setGstin] = useState('')
  const [on, setOn] = useState(today)
  const [bank, setBank] = useState(today)
  const [saved, setSaved] = useState(false)
  const file = useRef<HTMLInputElement>(null)
  const cert = useMutation({ mutationFn: (fs: File[]) => { const form = new FormData(); fs.forEach((f) => form.append('files', f)); return api(`/api/registrations/${r.id}/certificate`, { form }) }, onSuccess: () => { setSaved(true); return done() } })
  const line = (label: string, v: ReactNode) => <div className="flex flex-wrap items-center justify-between gap-2 py-2"><dt className="text-muted-foreground">{label}</dt><dd className="font-medium">{v}</dd></div>
  return (
    <Card><CardContent className="space-y-4 p-5 text-sm">
      <h2 className="text-base font-semibold">{r.gstin ? 'Registered' : r.stage === 'query' ? 'The GST officer has a query' : 'Applied, waiting for the GST officer'}</h2>
      <dl className="divide-y divide-border">
        {line('ARN', <>{r.arn} <CopyButton text={r.arn ?? ''} label="ARN" />{r.arn_on && <span className="font-normal text-muted-foreground"> {dmy(r.arn_on)}</span>}</>)}
        {r.query_on && line('Query received', dmy(r.query_on))}
        {r.reply_by && line('Reply by', <Badge tone="low">{dmy(r.reply_by)}</Badge>)}
        {r.replied_on && line('Reply sent', dmy(r.replied_on))}
        {r.gstin && line('GSTIN', <>{r.gstin} <CopyButton text={r.gstin} label="GSTIN" />{r.gstin_on && <span className="font-normal text-muted-foreground"> {dmy(r.gstin_on)}</span>}</>)}
        {r.bank_by && line('Add the bank account on the portal by', <Badge tone="medium">{dmy(r.bank_by)}</Badge>)}
        {r.bank_added_on && line('Bank account added', dmy(r.bank_added_on))}
      </dl>
      {r.query_on && r.query_note && <div className="rounded-md bg-muted p-3"><p className="text-xs text-muted-foreground">What they ask</p><p className="whitespace-pre-wrap">{r.query_note}</p></div>}
      {r.can_edit && !r.gstin && (
        <>
          {r.reply_by && <><p className="text-xs text-muted-foreground">Counted as 7 working days, without weekends. Check for public holidays.</p><Button disabled={go.isPending} onClick={() => go.mutate({ replied_on: today() })}>Reply is filed on the portal</Button></>}
          {!r.reply_by && (q ? (
            <form className="space-y-3 rounded-md border border-border p-4" onSubmit={(e) => { e.preventDefault(); go.mutate({ query_on: q.on, query_note: q.note || null }, { onSuccess: () => setQ(null) }) }}>
              <div className="w-44"><Label>Date of the query</Label><Input type="date" aria-label="Date of the query" required max={today()} value={q.on} onChange={(e) => setQ({ ...q, on: e.target.value })} /></div>
              <div><Label>What they ask</Label><textarea aria-label="What they ask" rows={3} maxLength={4000} value={q.note} onChange={(e) => setQ({ ...q, note: e.target.value })} className="w-full rounded-md border border-border px-3 py-2 outline-none focus:border-primary" /></div>
              <div className="flex gap-2"><Button disabled={go.isPending}>Save the query</Button><Button type="button" variant="ghost" onClick={() => setQ(null)}>Cancel</Button></div>
            </form>
          ) : <Button variant="outline" onClick={() => setQ({ on: today(), note: '' })}>A query has come (REG-03)</Button>)}
          <form className="flex flex-wrap items-end gap-2 border-t border-border pt-4" onSubmit={(e) => { e.preventDefault(); go.mutate({ gstin, gstin_on: on }) }}>
            <div className="w-56"><Label>GSTIN, when it comes</Label><Input aria-label="GSTIN" maxLength={20} value={gstin} onChange={(e) => setGstin(e.target.value.toUpperCase())} /></div>
            <div className="w-40"><Label>Date</Label><Input type="date" aria-label="Date of the GSTIN" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></div>
            <Button disabled={!gstin || go.isPending}>Save the GSTIN</Button>
          </form>
        </>
      )}
      {r.can_edit && r.gstin && (
        <div className="flex flex-wrap items-end gap-4 border-t border-border pt-4">
          <div><p className="mb-1.5 text-muted-foreground">Registration certificate, for the client's Master Documents</p><input ref={file} type="file" hidden accept="application/pdf,image/*" onChange={(e) => { if (e.target.files?.length) cert.mutate([...e.target.files]); e.target.value = '' }} /><Button variant="outline" disabled={cert.isPending} onClick={() => file.current?.click()}>{saved ? 'Saved. Add another' : 'Add the certificate'}</Button></div>
          {r.bank_by && <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); go.mutate({ bank_added_on: bank }) }}><div className="w-40"><Label>Bank account added on</Label><Input type="date" aria-label="Bank account added on" required max={today()} value={bank} onChange={(e) => setBank(e.target.value)} /></div><Button variant="outline" disabled={go.isPending}>Save</Button></form>}
        </div>
      )}
      {go.data?.note && <p role="status" className="text-muted-foreground">{go.data.note}</p>}
      <Problem e={go.error ?? cert.error} />
    </CardContent></Card>
  )
}
