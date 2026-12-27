import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, ChevronUp, Copy, Download, ImagePlus, Share2, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { ClientFiles, Inbox, type InboxT, type Run } from '@/components/ClientFiles'
import { Contacts, RecentMail, WaitingMail, type MailsT } from '@/components/Mail'
import { ACCEPT, AuthImage, Expiry, PortalView, RequestStatus, monthName, plural, sizeText, type PBanner, type PDoc, type PHome, type PRequest } from '@/components/PortalHome'
import { ShareDoc } from '@/components/ShareDoc'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { ClientT } from '@/lib/types'
import { shrink } from '@/lib/uploads'
import { cn, fmtDate, fmtDateTime } from '@/lib/utils'

type LoginT = { id: number; name: string; email: string; level: 'admin' | 'staff'; state: 'active' | 'invited' | 'off'; mfa_enabled: boolean; last_login_at: string | null }
type Overview = { categories: string[]; requests: PRequest[]; folder: PDoc[]; users: LoginT[] }
type BannerT = PBanner & { client_ids: number[]; is_active: boolean; starts_on: string | null; ends_on: string | null }
type TabT = 'inbox' | 'files' | 'requests' | 'folder' | 'contacts' | 'logins' | 'banners' | 'view'
type P = { c: ClientT; d: Overview; edit: boolean }

const base = (c: ClientT) => `/api/clients/${c.id}/portal`
const get = (d: PDoc) => download(`/api/portal-docs/${d.id}/file`, d.filename)

/** Runs a change, then reads everything on the page again. */
function useAct() {
  const qc = useQueryClient()
  return useMutation({ mutationFn: (f: () => Promise<unknown>) => f(), onSettled: () => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('cp-') }) })
}
const Err = ({ e }: { e: unknown }) => (e ? <p role="alert" className="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{(e as Error).message}</p> : null)

export function ClientPortalPage() {
  const { me, client, setClientOrg } = useAuth()
  const [tab, setTab] = useState<TabT>('inbox')
  const [at, setAt] = useState<number | null>(null)
  const [err, setErr] = useState<Error | null>(null)
  const qc = useQueryClient()
  const inbox = useQuery<InboxT[]>({ queryKey: ['cp-inbox'], queryFn: () => api('/api/portal-inbox'), refetchInterval: 60000 })
  const mails = useQuery<MailsT>({ queryKey: ['cp-mails'], queryFn: () => api('/api/mail-items'), refetchInterval: 60000 })
  const isAdmin = !!me && me.user.role !== 'member'
  const { data, error } = useQuery<Overview>({ queryKey: ['cp-overview', client?.id], queryFn: () => api(base(client!)), enabled: !!client, retry: false })
  if (!client) return <p className="text-sm text-muted-foreground">Add a client first.</p>
  const edit = isAdmin || client.permissions.some((p) => p.endsWith(':prepare'))
  const run: Run = async (f) => {
    setErr(null)
    try {
      return await f()
    } catch (e) {
      setErr(e as Error)
    } finally {
      void qc.invalidateQueries({ predicate: (q) => /^cp-(?!blob)/.test(String(q.queryKey[0])) })
    }
  }
  const openFolder = (c: number, f: number | null) => { if (c !== client.id) setClientOrg(c); setAt(f ?? 0); setTab('files') }
  const items: { value: TabT; label: string; count?: number }[] = [
    { value: 'inbox', label: 'New files, all clients', count: inbox.data?.reduce((n, r) => n + r.files, mails.data?.waiting.length ?? 0) },
    { value: 'files', label: 'Client folders' },
    { value: 'requests', label: 'Document requests', count: data?.requests.filter((r) => r.status !== 'accepted').length },
    { value: 'folder', label: 'Master Documents', count: data?.folder.length },
    { value: 'contacts', label: 'Contacts' },
    { value: 'logins', label: 'Logins', count: data?.users.length },
    ...(isAdmin ? [{ value: 'banners' as const, label: 'Banners' }] : []),
    { value: 'view', label: 'View as client' },
  ]
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Client login: {client.name}</h1>
        <p className="text-sm text-muted-foreground">Files clients send you, what you ask them for, and what they see when they sign in. They never see your working screens or any other client.</p>
      </div>
      <Tabs value={tab} onChange={(t) => { setTab(t); setErr(null) }} items={items} />
      <Err e={error ?? inbox.error ?? err} />
      {tab === 'inbox' && <WaitingMail rows={mails.data?.waiting ?? []} clients={me?.clients ?? []} run={run} />}
      {tab === 'inbox' && inbox.data && <Inbox rows={inbox.data} onOpen={(r) => openFolder(r.client_id, r.folder_id)} />}
      {tab === 'inbox' && <RecentMail rows={mails.data?.recent ?? []} onOpen={openFolder} />}
      {tab === 'contacts' && <Contacts key={client.id} c={client} edit={edit} run={run} />}
      {tab === 'files' && <ClientFiles key={client.id} c={client} requests={data?.requests ?? []} edit={edit} at={at} onAt={setAt} run={run} onError={setErr} />}
      {data && tab === 'requests' && <Requests key={client.id} c={client} d={data} edit={edit} onFolder={(f) => openFolder(client.id, f)} />}
      {data && tab === 'folder' && <FolderTab key={client.id} c={client} d={data} edit={edit} />}
      {data && tab === 'logins' && <Logins key={client.id} c={client} d={data} edit={isAdmin} />}
      {tab === 'banners' && isAdmin && <Banners clients={me.clients} />}
      {data && tab === 'view' && <ViewAs key={client.id} c={client} />}
    </div>
  )
}

const USUAL = ['Purchase bills', 'Sales bills', 'Expense vouchers', 'Bank statement']

function Requests({ c, d, edit, onFolder }: P & { onFolder: (f: number) => void }) {
  const act = useAct()
  const thisMonth = new Date().toLocaleDateString('en-CA').slice(0, 7)
  const [f, setF] = useState({ titles: [] as string[], other: '', note: '', period: thisMonth, due_on: '', admin_only: false })
  const titles = [...f.titles, ...f.other.split(',').map((x) => x.trim()).filter(Boolean)]
  const [asked, setAsked] = useState('')
  const [back, setBack] = useState<{ id: number; text: string } | null>(null)
  const months = [...new Set(d.requests.map((r) => r.period ?? ''))].sort().reverse()
  const real = months.filter(Boolean)
  const [from, setFrom] = useState('')
  const [to, setTo] = useState('')
  const [msg, setMsg] = useState('')
  const src = from || real[0] || ''
  const patch = (r: PRequest, body: object) => act.mutate(() => api(`/api/portal-requests/${r.id}`, { method: 'PATCH', body }), { onSuccess: () => setBack(null) })
  return (
    <div className="space-y-4">
      {edit && (
        <Card>
          <CardHeader><CardTitle>Ask for documents</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <fieldset className="flex flex-wrap items-center gap-2 text-sm"><legend className="mb-1.5 text-xs font-medium text-muted-foreground">Tick what you need. Each gets its own folder.</legend>
              {USUAL.map((t) => <label key={t} className={cn('flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2', f.titles.includes(t) ? 'border-primary bg-primary/5' : 'border-border')}><input type="checkbox" checked={f.titles.includes(t)} onChange={(e) => setF({ ...f, titles: e.target.checked ? [...f.titles, t] : f.titles.filter((x) => x !== t) })} /> {t}</label>)}
              <Input aria-label="Other documents" className="min-w-60 flex-1" placeholder="Anything else, with commas between" value={f.other} onChange={(e) => setF({ ...f, other: e.target.value })} />
            </fieldset>
            <div className="grid gap-3 md:grid-cols-6">
              <div><Label>For month</Label><Input aria-label="For month" type="month" value={f.period} onChange={(e) => setF({ ...f, period: e.target.value })} /></div>
              <div><Label>Needed by</Label><Input aria-label="Needed by" type="date" value={f.due_on} onChange={(e) => setF({ ...f, due_on: e.target.value })} /></div>
              <div className="md:col-span-2"><Label>Who sees it</Label><Select aria-label="Who sees it" value={f.admin_only ? 'a' : 'b'} onChange={(e) => setF({ ...f, admin_only: e.target.value === 'a' })}><option value="b">Client admin and client staff</option><option value="a">Client admin only (e.g. salaries)</option></Select></div>
              <div className="md:col-span-2"><Label hint="the client reads this">Note</Label><Input aria-label="Note" value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></div>
            </div>
            <div className="flex items-center gap-3">
              <Button disabled={!titles.length || act.isPending} onClick={() => act.mutate(async () => { const r = await api(`${base(c)}/requests/set`, { body: { titles, note: f.note, admin_only: f.admin_only, period: f.period || null, due_on: f.due_on || null } }); setAsked(r.added === titles.length ? 'Asked.' : `${plural(r.added, 'item')} asked. The rest was already asked for this month.`); setF({ ...f, titles: [], other: '', note: '' }) })}>{titles.length > 1 ? `Ask the client for ${titles.length} items` : 'Ask the client'}</Button>
              {asked && <span className="text-sm text-muted-foreground">{asked}</span>}
            </div>
            {real.length > 0 && (
              <div className="flex flex-wrap items-center gap-2 border-t border-border pt-3 text-sm">
                Repeat the list of
                <Select aria-label="Copy from month" className="w-auto" value={src} onChange={(e) => setFrom(e.target.value)}>{real.map((m) => <option key={m} value={m}>{monthName(m)}</option>)}</Select>
                for <Input aria-label="Copy to month" type="month" className="w-44" value={to} onChange={(e) => setTo(e.target.value)} />
                <Button size="sm" variant="outline" disabled={!to || to === src || act.isPending} onClick={() => act.mutate(async () => { const r = await api(`${base(c)}/requests/copy`, { body: { from_period: src, to_period: to } }); setMsg(`${r.added} added for ${monthName(to)}.`) })}>Repeat</Button>
                {msg && <span className="text-xs text-muted-foreground">{msg}</span>}
              </div>
            )}
          </CardContent>
        </Card>
      )}
      <Err e={act.error} />
      {d.requests.length === 0 && <p className="text-sm text-muted-foreground">Nothing has been asked from this client yet.</p>}
      {months.map((m) => (
        <Card key={m}>
          <CardHeader><CardTitle>{m ? monthName(m) : 'No month'}</CardTitle></CardHeader>
          <CardContent className="divide-y divide-border p-0">
            {d.requests.filter((r) => (r.period ?? '') === m).map((r) => (
              <div key={r.id} className="space-y-2 px-4 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-3">
                  <div className="min-w-48 flex-1">
                    <div className="font-medium">{r.title}</div>
                    <div className="text-xs text-muted-foreground">{[r.due_on && `needed by ${fmtDate(r.due_on)}`, r.admin_only && 'client admin only', r.note].filter(Boolean).join(' · ')}</div>
                    {r.reply && <div className="text-xs">You wrote: {r.reply}</div>}
                  </div>
                  {r.status === 'received' ? <Badge tone="info">Received, to check</Badge> : <RequestStatus r={r} />}
                  {edit && r.status === 'received' && <Button size="sm" variant="success" disabled={act.isPending} onClick={() => patch(r, { status: 'accepted' })}>Accept</Button>}
                  {edit && r.status !== 'open' && <Button size="sm" variant="outline" onClick={() => setBack({ id: r.id, text: '' })}>Ask again</Button>}
                  {edit && r.file_count === 0 && <Button size="icon" variant="ghost" aria-label={`Delete ${r.title}`} onClick={() => window.confirm(`Delete the request "${r.title}"?`) && act.mutate(() => api(`/api/portal-requests/${r.id}`, { method: 'DELETE' }))}><Trash2 className="h-4 w-4" /></Button>}
                </div>
                {back?.id === r.id && (
                  <div className="flex gap-2">
                    <Input autoFocus aria-label="What is missing" placeholder="Tell the client what is missing" value={back.text} onChange={(e) => setBack({ ...back, text: e.target.value })} />
                    <Button disabled={!back.text.trim() || act.isPending} onClick={() => patch(r, { status: 'open', reply: back.text })}>Send back</Button>
                    <Button variant="outline" onClick={() => setBack(null)}>Cancel</Button>
                  </div>
                )}
                {r.folder_id ? r.file_count > 0 && <Button size="sm" variant="outline" onClick={() => onFolder(r.folder_id!)}>Open the folder ({plural(r.file_count, 'file')})</Button> : r.files.map((x) => <button key={x.id} disabled={x.cleared} onClick={() => get(x)} className="mr-4 inline-flex cursor-pointer items-center gap-1.5 text-xs text-primary hover:underline"><Download className="h-3.5 w-3.5" /> {x.filename} ({sizeText(x.size)}, {fmtDateTime(x.created_at)})</button>)}
              </div>
            ))}
          </CardContent>
        </Card>
      ))}
    </div>
  )
}

function FolderTab({ c, d, edit }: P) {
  const act = useAct()
  const pick = useRef<HTMLInputElement>(null)
  const [open, setOpen] = useState<number | null>(null)
  const shared = d.folder.find((x) => x.id === open)
  const [file, setFile] = useState<File | null>(null)
  const [f, setF] = useState({ title: '', category: d.categories[0], expires_on: '', admin_only: true })
  const add = () => act.mutate(() => {
    const form = new FormData()
    form.append('file', file!)
    form.append('title', f.title)
    form.append('category', f.category)
    form.append('admin_only', String(f.admin_only))
    if (f.expires_on) form.append('expires_on', f.expires_on)
    return api(`${base(c)}/docs`, { form })
  }, { onSuccess: () => { setFile(null); setF({ ...f, title: '', expires_on: '' }); if (pick.current) pick.current.value = '' } })
  return (
    <div className="space-y-4">
      {edit && (
        <Card>
          <CardHeader><CardTitle>Add to Master Documents</CardTitle></CardHeader>
          <CardContent className="grid gap-3 md:grid-cols-6">
            <div className="md:col-span-2"><Label hint="PDF, photo, Excel or Word">File</Label><input ref={pick} aria-label="File" type="file" accept={ACCEPT} className="block w-full text-sm" onChange={(e) => { const x = e.target.files?.[0] ?? null; setFile(x); if (x && !f.title) setF({ ...f, title: x.name.replace(/\.\w+$/, '') }) }} /></div>
            <div className="md:col-span-2"><Label>Name the client sees</Label><Input aria-label="Name the client sees" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></div>
            <div className="md:col-span-2"><Label>Type</Label><Select aria-label="Type" value={f.category} onChange={(e) => setF({ ...f, category: e.target.value })}>{d.categories.map((x) => <option key={x}>{x}</option>)}</Select></div>
            <div className="md:col-span-2"><Label hint="if it expires">Valid till</Label><Input aria-label="Valid till" type="date" value={f.expires_on} onChange={(e) => setF({ ...f, expires_on: e.target.value })} /></div>
            <div className="md:col-span-2"><Label>Who sees it</Label><Select aria-label="Who sees it" value={f.admin_only ? 'a' : 'b'} onChange={(e) => setF({ ...f, admin_only: e.target.value === 'a' })}><option value="a">Client admin only</option><option value="b">Client admin and client staff</option></Select></div>
            <div className="flex items-end md:col-span-2"><Button className="w-full" disabled={!file || act.isPending} onClick={add}>{act.isPending ? 'Saving…' : 'Add document'}</Button></div>
          </CardContent>
        </Card>
      )}
      <Err e={act.error} />
      <Card>
        <CardContent className="divide-y divide-border p-0">
          {d.folder.length === 0 && <p className="p-4 text-sm text-muted-foreground">Nothing here yet. Start with the certificate of incorporation, PAN and GST certificate.</p>}
          {d.folder.map((x) => (
            <div key={x.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5 text-sm">
              <div className="min-w-48 flex-1"><div className="font-medium">{x.title}</div><div className="text-xs text-muted-foreground">{x.category} · {x.filename} · {sizeText(x.size)}{x.shared_until && ` · shared till ${fmtDate(x.shared_until)}`}</div></div>
              <Expiry on={x.expires_on} />
              {edit ? (
                <Select aria-label={`Who sees ${x.title}`} className="w-auto" value={x.admin_only ? 'a' : 'b'} onChange={(e) => act.mutate(() => api(`/api/portal-docs/${x.id}`, { method: 'PATCH', body: { admin_only: e.target.value === 'a' } }))}><option value="a">Client admin only</option><option value="b">Admin and staff</option></Select>
              ) : <Badge>{x.admin_only ? 'Client admin only' : 'Admin and staff'}</Badge>}
              {edit && <Button size="icon" variant="ghost" aria-label={`Share ${x.title}`} onClick={() => setOpen(x.id)}><Share2 className="h-4 w-4" /></Button>}
              <Button size="icon" variant="ghost" aria-label={`Download ${x.title}`} onClick={() => get(x)}><Download className="h-4 w-4" /></Button>
              {edit && <Button size="icon" variant="ghost" aria-label={`Delete ${x.title}`} onClick={() => window.confirm(`Delete "${x.title}" from Master Documents? This can't be undone.`) && act.mutate(() => api(`/api/portal-docs/${x.id}`, { method: 'DELETE' }))}><Trash2 className="h-4 w-4" /></Button>}
            </div>
          ))}
        </CardContent>
      </Card>
      {shared && (
        <ShareDoc d={shared} company={c.name} onDownload={() => get(shared)} onClose={() => setOpen(null)} act={{
          link: (x) => act.mutateAsync(() => api(`/api/portal-docs/${x.id}/share`, { method: 'POST' })) as Promise<{ key: string; until: string }>,
          stop: (x) => act.mutateAsync(() => api(`/api/portal-docs/${x.id}/share`, { method: 'DELETE' })),
          file: (x) => api<Blob>(`/api/portal-docs/${x.id}/file`),
        }} />
      )}
    </div>
  )
}

function Logins({ c, d, edit }: P) {
  const act = useAct()
  const [f, setF] = useState({ name: '', email: '', level: 'admin' })
  const [link, setLink] = useState<{ who: string; url: string } | null>(null)
  const [note, setNote] = useState('')
  const [copied, setCopied] = useState(false)
  const show = (who: string, key: string | null) => {
    setCopied(false)
    setLink(key ? { who, url: `${window.location.origin}/welcome#${key}` } : null)
    setNote(key ? '' : `${who} already has a login. This company is added to it, and no new link is needed.`)
  }
  const one = (u: LoginT) => `${base(c)}/users/${u.id}`
  return (
    <div className="space-y-4">
      {edit ? (
        <Card>
          <CardHeader><CardTitle>Give a login</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div className="grid gap-3 md:grid-cols-6">
              <div className="md:col-span-2"><Label>Name</Label><Input aria-label="Name" value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
              <div className="md:col-span-2"><Label>Email</Label><Input aria-label="Email" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
              <div><Label>Access</Label><Select aria-label="Access" value={f.level} onChange={(e) => setF({ ...f, level: e.target.value })}><option value="admin">Client admin</option><option value="staff">Client staff</option></Select></div>
              <div className="flex items-end"><Button className="w-full" disabled={!f.name.trim() || !f.email.includes('@') || act.isPending} onClick={() => act.mutate(async () => { const r = await api(`${base(c)}/users`, { body: f }); show(f.name, r.invite_key); setF({ name: '', email: '', level: f.level }) })}>Create login</Button></div>
            </div>
            <p className="text-xs text-muted-foreground">Client admin sees all Master Documents and must use an authenticator app. Client staff see only what you mark for them.</p>
          </CardContent>
        </Card>
      ) : <p className="text-sm text-muted-foreground">Only a firm admin can give or change logins.</p>}
      <Err e={act.error} />
      {note && <p className="text-sm">{note}</p>}
      {link && (
        <div className="space-y-2 rounded-lg border border-primary/30 bg-primary/5 p-4 text-sm">
          <p><b>Send this link to {link.who} yourself.</b> It works once, for 7 days, and is shown only now. They choose their own password. After that they sign in at <b>{window.location.origin}/client</b>.</p>
          <div className="flex gap-2"><Input aria-label="Login link" readOnly value={link.url} onFocus={(e) => e.target.select()} /><Button variant="outline" onClick={() => navigator.clipboard.writeText(link.url).then(() => setCopied(true))}><Copy className="h-3.5 w-3.5" /> {copied ? 'Copied' : 'Copy'}</Button></div>
        </div>
      )}
      <Card>
        <CardContent className="divide-y divide-border p-0">
          {d.users.length === 0 && <p className="p-4 text-sm text-muted-foreground">No one at this client can sign in yet.</p>}
          {d.users.map((u) => (
            <div key={u.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5 text-sm">
              <div className="min-w-48 flex-1"><div className="font-medium">{u.name}</div><div className="text-xs text-muted-foreground">{u.email} · {u.last_login_at ? `last signed in ${fmtDateTime(u.last_login_at)}` : 'never signed in'}{u.mfa_enabled ? ' · authenticator on' : ''}</div></div>
              <Badge tone={u.state === 'active' ? 'high' : u.state === 'invited' ? 'medium' : 'neutral'}>{{ active: 'Active', invited: 'Link not used yet', off: 'Switched off' }[u.state]}</Badge>
              {edit ? (
                <>
                  <Select aria-label={`Access of ${u.name}`} className="w-auto" value={u.level} onChange={(e) => act.mutate(() => api(one(u), { method: 'PATCH', body: { level: e.target.value } }))}><option value="admin">Client admin</option><option value="staff">Client staff</option></Select>
                  <Button size="sm" variant="outline" onClick={() => window.confirm(`Reset ${u.name}'s login? Their password and authenticator stop working and you get a new link to send.`) && act.mutate(async () => { const r = await api(`${one(u)}/reset`, { method: 'POST' }); show(u.name, r.invite_key) })}>New link</Button>
                  <Button size="sm" variant="outline" title="For every company this person sees" onClick={() => act.mutate(() => api(one(u), { method: 'PATCH', body: { is_active: u.state === 'off' } }))}>{u.state === 'off' ? 'Switch on' : 'Switch off'}</Button>
                  <Button size="icon" variant="ghost" aria-label={`Remove ${u.name}`} onClick={() => window.confirm(`Remove ${u.name} from ${c.name}?`) && act.mutate(() => api(one(u), { method: 'DELETE' }))}><Trash2 className="h-4 w-4" /></Button>
                </>
              ) : <Badge>{u.level === 'admin' ? 'Client admin' : 'Client staff'}</Badge>}
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}

function Banners({ clients }: { clients: ClientT[] }) {
  const act = useAct()
  const { data = [] } = useQuery<BannerT[]>({ queryKey: ['cp-banners'], queryFn: () => api('/api/portal-banners') })
  const pick = useRef<HTMLInputElement>(null)
  const blank = { title: '', text: '', link_url: '', starts_on: '', ends_on: '' }
  const [f, setF] = useState(blank)
  const [words, setWords] = useState(false)
  const [pics, setPics] = useState<{ file: File; url: string }[]>([])
  const [some, setSome] = useState(false)
  const [ids, setIds] = useState<number[]>([])
  const held = useRef(pics)
  held.current = pics
  useEffect(() => () => held.current.forEach((x) => URL.revokeObjectURL(x.url)), [])
  const nameOf = (id: number) => clients.find((x) => x.id === id)?.name ?? 'a deleted client'
  const choose = (list: FileList | null) => { if (list?.length) setPics([...pics, ...[...list].map((file) => ({ file, url: URL.createObjectURL(file) }))]) }
  const drop = (x: { url: string }) => { URL.revokeObjectURL(x.url); setPics((all) => all.filter((y) => y.url !== x.url)) }
  const send = (file?: File) => {
    const form = new FormData()
    Object.entries(f).forEach(([k, v]) => v && (words || (k !== 'title' && k !== 'text')) && form.append(k, v))
    if (file) form.append('image', file)
    if (some) ids.forEach((i) => form.append('client_ids', String(i)))
    return api('/api/portal-banners', { form })
  }
  const add = () => act.mutate(async () => {
    if (words) await send()
    // One by one, in the order chosen. A picture that went is taken off the list, so trying again never adds it twice.
    else for (const x of pics) { await send(await shrink(x.file)); drop(x) }
    setF(blank); setSome(false); setIds([])
  })
  const change = (b: BannerT, body: object) => act.mutate(() => api(`/api/portal-banners/${b.id}`, { method: 'PATCH', body }))
  const set = (k: keyof typeof f) => (e: React.ChangeEvent<HTMLInputElement>) => setF({ ...f, [k]: e.target.value })
  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>New banner</CardTitle></CardHeader>
        <CardContent className="space-y-4">
          <div className="flex gap-5 text-sm">
            {[false, true].map((w) => <label key={String(w)} className="flex cursor-pointer items-center gap-2"><input type="radio" name="banner-kind" checked={words === w} onChange={() => setWords(w)} /> {w ? 'Text' : 'Pictures'}</label>)}
          </div>
          {words ? (
            <div className="grid gap-3 md:grid-cols-2">
              <div><Label>Title</Label><Input aria-label="Title" maxLength={120} placeholder="e.g. Advance tax is due on 15 March" value={f.title} onChange={set('title')} /></div>
              <div><Label hint="optional">Text</Label><Input aria-label="Text" maxLength={300} value={f.text} onChange={set('text')} /></div>
            </div>
          ) : (
            <div onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); choose(e.dataTransfer.files) }} className="space-y-3 rounded-lg border border-dashed border-border p-4">
              <input ref={pick} hidden aria-label="Pictures" type="file" multiple accept=".jpg,.jpeg,.png,.webp" onChange={(e) => { choose(e.target.files); e.target.value = '' }} />
              <div className="flex flex-wrap items-center gap-3">
                <Button variant="outline" onClick={() => pick.current?.click()}><ImagePlus className="h-4 w-4" /> {pics.length ? 'Add more pictures' : 'Choose pictures'}</Button>
                <span className="text-sm text-muted-foreground">You can choose several. Best size: 1600 × 270, a long strip, JPG or PNG. It runs at the top of the client's home page.</span>
              </div>
              {pics.length > 0 && (
                <div className="flex flex-wrap gap-3">
                  {pics.map((x) => (
                    <div key={x.url} className="relative h-24 w-56 overflow-hidden rounded-md border border-border bg-muted">
                      <img src={x.url} alt={x.file.name} className="h-full w-full object-contain" />
                      <button type="button" aria-label={`Take out ${x.file.name}`} disabled={act.isPending} className="absolute right-1 top-1 grid h-7 w-7 cursor-pointer place-items-center rounded-full bg-black/60 text-white hover:bg-black" onClick={() => drop(x)}><X className="h-4 w-4" /></button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}
          <div className="flex flex-wrap items-end gap-3">
            <div className="min-w-56 flex-1"><Label hint="optional, opens when clicked">Link</Label><Input aria-label="Link" placeholder="https://" value={f.link_url} onChange={set('link_url')} /></div>
            <div><Label hint="optional">From</Label><Input aria-label="From" type="date" value={f.starts_on} onChange={set('starts_on')} /></div>
            <div><Label hint="optional">Till</Label><Input aria-label="Till" type="date" value={f.ends_on} onChange={set('ends_on')} /></div>
            <div><Label>Shown to</Label><Select aria-label="Shown to" className="w-40" value={some ? 's' : 'a'} onChange={(e) => setSome(e.target.value === 's')}><option value="a">All clients</option><option value="s">Chosen clients</option></Select></div>
            <Button disabled={(words ? !f.title.trim() : !pics.length) || (some && !ids.length) || act.isPending} onClick={add}>{act.isPending ? 'Saving…' : words || pics.length < 2 ? 'Publish banner' : `Publish ${pics.length} banners`}</Button>
          </div>
          {some && (
            <div className="grid max-h-40 gap-1 overflow-y-auto rounded-md border border-border p-3 text-sm sm:grid-cols-2">
              {clients.map((x) => <label key={x.id} className="flex items-center gap-2"><input type="checkbox" checked={ids.includes(x.id)} onChange={(e) => setIds(e.target.checked ? [...ids, x.id] : ids.filter((i) => i !== x.id))} /> {x.name}</label>)}
            </div>
          )}
        </CardContent>
      </Card>
      <Err e={act.error} />
      <Card>
        <CardHeader><CardTitle>Your banners</CardTitle></CardHeader>
        <CardContent className="divide-y divide-border p-0">
          <p className="px-4 py-3 text-sm text-muted-foreground">{data.length ? 'Clients see those that are on, one after another in this order.' : 'No banners yet. Several can run at the same time, one after another.'}</p>
          {data.map((b, k) => (
            <div key={b.id} className={cn('flex flex-wrap items-center gap-3 px-4 py-2.5 text-sm', !b.is_active && 'opacity-60')}>
              <span className="flex flex-col">
                <button aria-label={`Move ${b.title} up`} disabled={!k || act.isPending} className="cursor-pointer rounded p-0.5 hover:bg-muted disabled:opacity-25" onClick={() => change(b, { move: 'up' })}><ChevronUp className="h-4 w-4" /></button>
                <button aria-label={`Move ${b.title} down`} disabled={k === data.length - 1 || act.isPending} className="cursor-pointer rounded p-0.5 hover:bg-muted disabled:opacity-25" onClick={() => change(b, { move: 'down' })}><ChevronDown className="h-4 w-4" /></button>
              </span>
              <div className="grid h-16 w-44 shrink-0 place-items-center overflow-hidden rounded bg-muted text-xs text-muted-foreground">{b.has_image ? <AuthImage path={`/api/portal-banners/${b.id}/image`} alt="" className="h-16 w-44 object-contain" /> : 'Text'}</div>
              <div className="min-w-48 flex-1">
                <div className="font-medium">{b.title}</div>
                <div className="text-xs text-muted-foreground">{[b.client_ids.length ? b.client_ids.map(nameOf).join(', ') : 'All clients', b.starts_on && `from ${fmtDate(b.starts_on)}`, b.ends_on && `till ${fmtDate(b.ends_on)}`].filter(Boolean).join(' · ')}</div>
              </div>
              <Badge tone={b.is_active ? 'high' : 'neutral'}>{b.is_active ? 'On' : 'Off'}</Badge>
              <Button size="sm" variant="outline" onClick={() => change(b, { is_active: !b.is_active })}>{b.is_active ? 'Turn off' : 'Turn on'}</Button>
              <Button size="icon" variant="ghost" aria-label={`Delete ${b.title}`} onClick={() => window.confirm(`Delete the banner "${b.title}"?`) && act.mutate(() => api(`/api/portal-banners/${b.id}`, { method: 'DELETE' }))}><Trash2 className="h-4 w-4" /></Button>
            </div>
          ))}
        </CardContent>
      </Card>
    </div>
  )
}

function ViewAs({ c }: { c: ClientT }) {
  const [level, setLevel] = useState<'admin' | 'staff'>('admin')
  const { me } = useAuth()
  const { data } = useQuery<PHome>({ queryKey: ['cp-view', c.id, level], queryFn: () => api(`${base(c)}/preview?level=${level}`) })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-warning/50 bg-warning/10 px-4 py-2 text-sm">
        This is what they see. Sending files is switched off here.
        <Select aria-label="See it as" className="ml-auto w-auto" value={level} onChange={(e) => setLevel(e.target.value as 'admin' | 'staff')}><option value="admin">As client admin</option><option value="staff">As client staff</option></Select>
      </div>
      {data && me && <PortalView embedded data={data} firm={me.firm} imagePath={(b) => `/api/portal-banners/${b}/image`} onDownload={get} onTaskFile={(f) => void download(`/api/portal-task-files/${f.id}`, f.filename)}
        registration={{ load: async (r) => ({ ...(await api(`/api/registrations/${r}/client-view`)), choices: await api('/api/registrations/choices') }) }}
        folders={{ scope: `preview-${c.id}-${level}`, load: (f) => api(`${base(c)}/folders/${f}/preview?level=${level}`) }} />}
    </div>
  )
}
