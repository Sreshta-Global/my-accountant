import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FileText, Inbox, Pencil, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Modal, type Run } from '@/components/ClientFiles'
import { DocFrame } from '@/components/DocView'
import { plural, sizeText } from '@/components/PortalHome'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { from, phone } from '@/lib/sender'
import type { ClientT } from '@/lib/types'
import { cn, fmtDate, fmtDateTime } from '@/lib/utils'

type HeldT = { id: number; filename: string; size: number }
type MailT = {
  id: number; via: 'email' | 'whatsapp'; sender: string; sender_name: string | null; subject: string | null; text: string | null; reason: 'unknown' | 'several' | 'unsure' | 'team' | null
  options: number[]; client_id: number | null; client: string | null; folder_id: number | null; added: number; same: number
  problems: { filename: string; why: string }[]; files: HeldT[]; created_at: string
}
export type MailsT = { connected: boolean; waiting: MailT[]; recent: MailT[] }

const WHY: Record<string, string> = {
  unknown: 'This sender is not saved for any client yet.',
  several: 'This person writes for more than one of your clients.',
  unsure: 'Take care: the address may be faked. Check with the client before you accept these files.',
  team: 'Sent on by your own team.',
}

/** Emails and WhatsApp files nobody could be matched to for certain. A person says whose they are. */
export function WaitingMail({ rows, clients, run }: { rows: MailT[]; clients: ClientT[]; run: Run }) {
  const [note, setNote] = useState('')
  if (!rows.length) return note ? <p role="status" className="text-sm font-medium text-success">{note}</p> : null
  return (
    <Card className="border-warning/60">
      <CardHeader><CardTitle className="flex items-center gap-2"><Inbox className="h-4 w-4" /> Whose bills are these? {plural(rows.length, 'message')} waiting</CardTitle></CardHeader>
      <CardContent className="divide-y divide-border p-0">
        {rows.map((m) => <Waiting key={m.id} m={m} clients={clients} run={run} onDone={setNote} />)}
        {note && <p role="status" className="px-4 py-3 text-sm font-medium text-success">{note}</p>}
      </CardContent>
    </Card>
  )
}

function Waiting({ m, clients, run, onDone }: { m: MailT; clients: ClientT[]; run: Run; onDone: (s: string) => void }) {
  const [to, setTo] = useState(0)
  const [remember, setRemember] = useState(true)
  const [busy, setBusy] = useState(false)
  const [view, setView] = useState<HeldT | null>(null)
  const can = clients.filter((c) => c.permissions.some((p) => p.endsWith(':prepare')))
  const [likely, rest] = [can.filter((c) => m.options.includes(c.id)), can.filter((c) => !m.options.includes(c.id))]
  const go = async (f: () => Promise<string>) => { setBusy(true); const s = await run(f); setBusy(false); if (s) onDone(s) }
  const file = () => void go(async () => {
    const r = await api(`/api/mail-items/${m.id}/file`, { body: { client_id: to, remember: m.reason === 'unknown' && remember } })
    return `${plural(r.files, 'file')}${r.emails > 1 ? ` from ${r.emails} messages` : ''} put in the folder of ${can.find((c) => c.id === to)?.name}.`
  })
  return (
    <div className="space-y-2.5 px-4 py-3.5 text-sm">
      <div className="flex flex-wrap items-baseline gap-x-3"><b className="break-all font-medium">{m.sender_name ? `${m.sender_name} (${from(m)})` : from(m)}</b><Badge>{m.via === 'whatsapp' ? 'WhatsApp' : 'Email'}</Badge><span className="flex-1" /><span className="text-xs text-muted-foreground">{fmtDateTime(m.created_at)}</span></div>
      <div className="text-muted-foreground">{m.via === 'email' && <span className="text-foreground">{m.subject || 'No subject'}</span>}{m.text && <span className="line-clamp-2">{m.text}</span>}</div>
      <div className="flex flex-wrap gap-2">
        {m.files.map((f) => <button key={f.id} onClick={() => setView(f)} className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-border px-2.5 py-1 text-left hover:border-primary hover:text-primary"><FileText className="h-3.5 w-3.5 shrink-0" /><span className="break-all">{f.filename}</span><span className="whitespace-nowrap text-xs text-muted-foreground">{sizeText(f.size)}</span></button>)}
      </div>
      <Problems m={m} />
      <p className={cn(m.reason === 'unsure' && 'font-medium text-danger')}>{WHY[m.reason ?? 'unknown']}</p>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <Select aria-label={`Client for ${from(m)}`} className="w-auto max-w-full" value={to} onChange={(e) => setTo(Number(e.target.value))}>
          <option value={0}>Choose the client</option>
          {likely.length > 0 ? <><optgroup label="Writes for">{likely.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup><optgroup label="Others">{rest.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</optgroup></> : rest.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </Select>
        {m.reason === 'unknown' && <label className="flex cursor-pointer items-center gap-2"><input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} /> Always for this client from now on</label>}
        <Button disabled={!to || busy} onClick={file}>Put in the client's folder</Button>
        <Button variant="outline" disabled={busy} onClick={() => window.confirm(`Not for any client? The ${plural(m.files.length, 'file')} here will be removed. The message itself stays in your ${m.via === 'whatsapp' ? 'WhatsApp' : 'mailbox'}.`) && void go(async () => { await api(`/api/mail-items/${m.id}/drop`, { method: 'POST' }); return 'Removed.' })}>Not needed</Button>
      </div>
      {view && <Look url={`/api/mail-items/${m.id}/files/${view.id}`} f={view} onClose={() => setView(null)} />}
    </div>
  )
}

const KIND: Record<string, string> = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg' }

function Look({ url, f, onClose }: { url: string; f: HeldT; onClose: () => void }) {
  const kind = KIND[f.filename.split('.').pop()?.toLowerCase() ?? ''] ?? ''
  const { data, error } = useQuery<Blob>({ queryKey: ['cp-blob', url], queryFn: () => api(url), staleTime: Infinity, gcTime: 60000, retry: false })
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    if (!data) return
    const u = URL.createObjectURL(new Blob([data], { type: kind || 'application/octet-stream' }))
    setSrc(u)
    return () => URL.revokeObjectURL(u)
  }, [data, kind])
  return (
    <Modal wide title={f.filename} onClose={onClose}>
      {error ? <p role="alert" className="p-5 text-sm text-danger">{error.message}</p>
        : <DocFrame tall url={src} kind={kind} text="" title={f.filename} empty={<div className="space-y-3 p-8 text-center text-sm text-muted-foreground"><p>This kind of file can't be shown here.</p><Button variant="outline" onClick={() => void download(url, f.filename)}>Download</Button></div>} />}
    </Modal>
  )
}

const Problems = ({ m }: { m: MailT }) => m.problems.length === 0 ? null : (
  <ul className="text-xs text-warning">{m.problems.map((p, i) => <li key={i} className="break-words">Not taken: {p.why.includes(p.filename) ? p.why : `${p.filename} (${p.why})`}</li>)}</ul>
)

/** The latest emails and what became of each. */
export function RecentMail({ rows, onOpen }: { rows: MailT[]; onOpen: (client: number, folder: number) => void }) {
  if (!rows.length) return null
  return (
    <details className="rounded-lg border border-border bg-card">
      <summary className="cursor-pointer px-4 py-3 text-sm font-medium">Latest bills by email and WhatsApp{rows.some((m) => m.problems.length) && <span className="ml-2 font-normal text-warning">some files could not be taken</span>}</summary>
      <div className="divide-y divide-border border-t border-border">
        {rows.map((m) => (
          <div key={m.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-sm">
            <div className="min-w-48 flex-1"><b className="font-medium">{m.client ?? from(m)}</b> <span className="break-all text-muted-foreground">{[m.client && from(m), m.subject].filter(Boolean).join(' · ')}</span><Problems m={m} /></div>
            <span className="text-xs text-muted-foreground">{fmtDateTime(m.created_at)}</span>
            {m.added > 0 && m.folder_id && m.client_id ? <Button size="sm" variant="outline" onClick={() => onOpen(m.client_id!, m.folder_id!)}>{plural(m.added, 'file')}, open</Button> : <Badge>{m.same ? 'Had these already' : 'No files'}</Badge>}
          </div>
        ))}
      </div>
    </details>
  )
}

type ContactT = { id: number; name: string; email: string | null; mobile: string | null }

/** Who sends bills for this client, and from where. */
export function Contacts({ c, edit, run }: { c: ClientT; edit: boolean; run: Run }) {
  const url = `/api/clients/${c.id}/contacts`
  const { data } = useQuery<{ contacts: ContactT[]; logins: { name: string; email: string }[]; mailbox: string | null }>({ queryKey: ['cp-contacts', c.id], queryFn: () => api(url) })
  const blank = { id: 0, name: '', email: '', mobile: '' }
  const [f, setF] = useState(blank)
  const [busy, setBusy] = useState(false)
  const save = async () => {
    setBusy(true)
    const ok = await run(() => api(f.id ? `/api/contacts/${f.id}` : url, { method: f.id ? 'PUT' : 'POST', body: { name: f.name, email: f.email.trim() || null, mobile: f.mobile.trim() || null } }))
    setBusy(false)
    if (ok) setF(blank)
  }
  const row = 'flex flex-wrap items-center gap-x-4 gap-y-1 px-4 py-2.5 text-sm'
  return (
    <div className="space-y-4">
      <p className="text-sm text-muted-foreground">
        {data?.mailbox ? <>When a person listed here emails bills to <b className="text-foreground">{data.mailbox}</b>, the files go to {c.name}'s folder for the month. Bills sent on WhatsApp are matched by the mobile number.</> : `Save who sends bills for ${c.name}. Once your bills mailbox is connected, what they email goes to this client's folder for the month.`}
      </p>
      {edit && (
        <Card>
          <CardHeader><CardTitle>{f.id ? 'Change this person' : 'Add a person'}</CardTitle></CardHeader>
          <CardContent>
            <form className="grid items-end gap-3 md:grid-cols-[1fr_1.3fr_1fr_auto]" onSubmit={(e) => { e.preventDefault(); void save() }}>
              <div><Label>Name</Label><Input aria-label="Name" maxLength={120} value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></div>
              <div><Label>Email they send from</Label><Input aria-label="Email they send from" type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></div>
              <div><Label hint="for WhatsApp">Mobile</Label><Input aria-label="Mobile" type="tel" value={f.mobile} onChange={(e) => setF({ ...f, mobile: e.target.value })} /></div>
              <div className="flex gap-2"><Button disabled={busy || !f.name.trim() || (!f.email.trim() && !f.mobile.trim())}>{f.id ? 'Save' : 'Add'}</Button>{f.id > 0 && <Button type="button" variant="outline" onClick={() => setF(blank)}>Cancel</Button>}</div>
            </form>
            <p className="mt-2 text-xs text-muted-foreground">If someone uses two email addresses, add them twice.</p>
          </CardContent>
        </Card>
      )}
      <Card>
        <CardContent className="divide-y divide-border p-0">
          {data?.contacts.map((k) => (
            <div key={k.id} className={row}>
              <b className="min-w-40 flex-1 font-medium">{k.name}</b>
              <span className="min-w-56 flex-1 break-all">{k.email ?? <span className="text-muted-foreground">No email</span>}</span>
              <span className="w-40 whitespace-nowrap">{k.mobile ? phone(k.mobile) : <span className="text-muted-foreground">No mobile</span>}</span>
              {edit && <span className="flex"><Button size="icon" variant="ghost" aria-label={`Change ${k.name}`} onClick={() => setF({ id: k.id, name: k.name, email: k.email ?? '', mobile: k.mobile ? phone(k.mobile) : '' })}><Pencil className="h-4 w-4" /></Button><Button size="icon" variant="ghost" aria-label={`Remove ${k.name}`} onClick={() => window.confirm(`Remove ${k.name}? Files they sent stay where they are.`) && void run(() => api(`/api/contacts/${k.id}`, { method: 'DELETE' }))}><Trash2 className="h-4 w-4" /></Button></span>}
            </div>
          ))}
          {data?.logins.map((u) => <div key={u.email} className={row}><b className="min-w-40 flex-1 font-medium">{u.name}</b><span className="min-w-56 flex-1 break-all">{u.email}</span><Badge>Has a client login</Badge></div>)}
          {data && !data.contacts.length && !data.logins.length && <p className="p-4 text-sm text-muted-foreground">Nobody saved yet.</p>}
        </CardContent>
      </Card>
    </div>
  )
}

type BoxT = { connected: boolean; address?: string; host?: string; checked_at?: string | null; error?: string | null; since?: string }
const PLACES = {
  site: { label: 'With my website (cPanel)', host: '', hint: "Use the mailbox's own password, the one you set when you made it." },
  zoho: { label: 'Zoho Mail', host: 'imappro.zoho.in', hint: 'Zoho needs an app password. Make one in Zoho Accounts, under Security, App passwords.' },
  google: { label: 'Google (Gmail or Workspace)', host: 'imap.gmail.com', hint: 'Google needs an app password. Make one in your Google Account, under Security, App passwords.' },
  microsoft: { label: 'Microsoft 365 or Outlook', host: '', hint: '' },
  other: { label: 'Somewhere else', host: '', hint: "Ask your email provider for the incoming mail server's name (IMAP, port 993)." },
}

/** The firm's address for bills. Admins connect it here; the app only reads it. */
export function MailboxConnect() {
  const qc = useQueryClient()
  const { data } = useQuery<BoxT>({ queryKey: ['mailbox'], queryFn: () => api('/api/admin/mailbox'), refetchInterval: 30000 })
  const [open, setOpen] = useState(false)
  const [at, setAt] = useState<keyof typeof PLACES>('site')
  const [f, setF] = useState({ address: '', password: '', host: '' })
  const [note, setNote] = useState('')
  const done = () => qc.invalidateQueries({ queryKey: ['mailbox'] })
  const domain = f.address.split('@')[1]?.trim() ?? ''
  const host = f.host || PLACES[at].host || (at === 'site' && domain ? `mail.${domain}` : '')
  const save = useMutation({ mutationFn: () => api('/api/admin/mailbox', { method: 'PUT', body: { address: f.address.trim(), host: host.trim(), password: f.password } }), onSuccess: () => { setF({ address: '', password: '', host: '' }); setOpen(false); setNote('Connected.'); done() } })
  const check = useMutation({ mutationFn: () => api('/api/admin/mailbox/check', { method: 'POST' }), onSuccess: (r) => { setNote(r.error ? '' : r.busy ? 'It is being checked right now.' : r.read ? `${plural(r.read, 'new email')} read.` : 'No new emails.'); done() } })
  const drop = useMutation({ mutationFn: () => api('/api/admin/mailbox', { method: 'DELETE' }), onSuccess: () => { setNote(''); done() } })
  const err = save.error ?? check.error ?? drop.error
  const form = data && (!data.connected || open)
  return (
    <Card>
      <CardHeader><CardTitle>Bills by email</CardTitle>{data?.connected && <Badge tone={data.error ? 'medium' : 'high'}>{data.error ? 'Needs attention' : 'Connected'}</Badge>}</CardHeader>
      <CardContent className="space-y-4 text-sm">
        <p>Clients email their bills to one address of yours. The files go to that client's folder for the month, and show under Client login, New files. The app only reads this mailbox. It never deletes or sends an email.</p>
        {data?.connected && !open && (
          <div className="space-y-1 rounded-lg border border-border px-4 py-3">
            <b className="font-medium">{data.address}</b>
            <p className="text-muted-foreground">Checked every 2 minutes. {data.checked_at && `Last checked ${fmtDateTime(data.checked_at)}. `}Emails from before {fmtDate(data.since!.slice(0, 10))} are not read.</p>
            {data.error && <p role="alert" className="text-danger">{data.error}</p>}
          </div>
        )}
        {form && (
          <form className="max-w-xl space-y-3" onSubmit={(e) => { e.preventDefault(); setNote(''); save.mutate() }}>
            <div><Label>Email address for bills</Label><Input aria-label="Email address for bills" type="email" autoComplete="off" placeholder="bills@yourfirm.com" value={f.address} onChange={(e) => setF({ ...f, address: e.target.value })} /></div>
            <div><Label>Where is this email?</Label><Select aria-label="Where is this email?" value={at} onChange={(e) => { setAt(e.target.value as keyof typeof PLACES); setF({ ...f, host: '' }) }}>{Object.entries(PLACES).map(([k, p]) => <option key={k} value={k}>{p.label}</option>)}</Select></div>
            {at === 'microsoft' ? <p className="rounded-md bg-warning/10 px-3 py-2">Microsoft doesn't let another app read a mailbox with a password. Use a mailbox in one of the other places.</p> : (
              <>
                <div><Label>Password of this mailbox</Label><Input aria-label="Password of this mailbox" type="password" autoComplete="new-password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} /><p className="mt-1 text-xs text-muted-foreground">{PLACES[at].hint}</p></div>
                <div><Label>Incoming mail server</Label><Input aria-label="Incoming mail server" value={host} onChange={(e) => setF({ ...f, host: e.target.value })} /></div>
                <div className="flex gap-2"><Button disabled={save.isPending || !domain || !f.password || !host}>{save.isPending ? 'Signing in…' : 'Connect'}</Button>{open && <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>}</div>
              </>
            )}
          </form>
        )}
        {err && <p role="alert" className="text-danger">{(err as Error).message}</p>}
        {note && <p role="status" className="font-medium text-success">{note}</p>}
        {data?.connected && !open && (
          <div className="flex flex-wrap gap-2">
            <Button disabled={check.isPending} onClick={() => check.mutate()}>{check.isPending ? 'Checking…' : 'Check now'}</Button>
            <Button variant="outline" onClick={() => { setF({ address: data.address!, password: '', host: data.host! }); setAt('other'); setNote(''); setOpen(true) }}>Change password or address</Button>
            <Button variant="danger" disabled={drop.isPending} onClick={() => window.confirm('Stop reading this mailbox? Files already received stay.') && drop.mutate()}>Disconnect</Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

type WaT = { connected: boolean; number?: string; reply?: boolean; seen_at?: string | null; error?: string | null; hook?: string; key?: string }

/** The office WhatsApp number, connected through MSG91. */
export function WhatsAppConnect() {
  const qc = useQueryClient()
  const { data } = useQuery<WaT>({ queryKey: ['whatsapp'], queryFn: () => api('/api/admin/whatsapp'), refetchInterval: 15000 })
  const [f, setF] = useState({ number: '', authkey: '' })
  const [key, setKey] = useState('')
  const [open, setOpen] = useState(false)
  const done = () => qc.invalidateQueries({ queryKey: ['whatsapp'] })
  const save = useMutation({ mutationFn: () => api<WaT>('/api/admin/whatsapp', { method: 'PUT', body: { number: f.number, authkey: f.authkey.trim() } }), onSuccess: (r) => { setKey(r.key ?? ''); setF({ number: '', authkey: '' }); setOpen(false); done() } })
  const reply = useMutation({ mutationFn: (v: boolean) => api('/api/admin/whatsapp', { method: 'PATCH', body: { reply: v } }), onSuccess: done })
  const drop = useMutation({ mutationFn: () => api('/api/admin/whatsapp', { method: 'DELETE' }), onSuccess: () => { setKey(''); done() } })
  const err = save.error ?? reply.error ?? drop.error
  const state = !data?.connected ? null : data.error ? 'Needs attention' : data.seen_at ? 'Connected' : 'Waiting for the first message'
  return (
    <Card>
      <CardHeader><CardTitle>WhatsApp</CardTitle>{state && <Badge tone={state === 'Connected' ? 'high' : 'medium'}>{state}</Badge>}</CardHeader>
      <CardContent className="space-y-4 text-sm">
        <p>Clients send photos and documents to your office WhatsApp number. The files go to that client's folder for the month. What they write shows in Messages, and your staff reply from there.</p>
        {data?.connected && !open && (
          <div className="space-y-1 rounded-lg border border-border px-4 py-3">
            <b className="font-medium">{phone(data.number!)}</b>
            <p className="text-muted-foreground">{data.seen_at ? `Last heard from WhatsApp ${fmtDateTime(data.seen_at)}.` : 'Nothing has come from WhatsApp yet.'}</p>
            {data.error && <p role="alert" className="text-danger">{data.error}</p>}
            <label className="flex cursor-pointer items-center gap-2 pt-1"><input type="checkbox" checked={data.reply} disabled={reply.isPending} onChange={(e) => reply.mutate(e.target.checked)} /> Reply to the client with the number of files received</label>
          </div>
        )}
        {key && data?.connected && (
          <div className="space-y-3 rounded-md border border-warning/50 bg-warning/10 p-4">
            <p className="font-medium">Paste these in MSG91 now. The key is shown only once.</p>
            <CopyRow label="Webhook address" value={data.hook!} />
            <CopyRow label="Header name" value="X-Webhook-Key" />
            <CopyRow label="Header value (the key)" value={key} secret />
          </div>
        )}
        {data && (!data.connected || open) && (
          <form className="max-w-xl space-y-3" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
            <div><Label>Office WhatsApp number</Label><Input aria-label="Office WhatsApp number" type="tel" value={f.number} onChange={(e) => setF({ ...f, number: e.target.value })} /></div>
            <div><Label>MSG91 auth key</Label><Input aria-label="MSG91 auth key" type="password" autoComplete="new-password" value={f.authkey} onChange={(e) => setF({ ...f, authkey: e.target.value })} /><p className="mt-1 text-xs text-muted-foreground">Copy it from your MSG91 account. Don't send it to anyone.</p></div>
            <div className="flex gap-2"><Button disabled={save.isPending || !f.number.trim() || f.authkey.trim().length < 10}>Connect</Button>{open && <Button type="button" variant="outline" onClick={() => setOpen(false)}>Cancel</Button>}</div>
          </form>
        )}
        {err && <p role="alert" className="text-danger">{(err as Error).message}</p>}
        {data?.connected && !open && (
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={() => window.confirm('Connect again? You will get a new key to paste in MSG91. The present one stops working.') && (setKey(''), setF({ number: phone(data.number!), authkey: '' }), setOpen(true))}>Connect again</Button>
            <Button variant="danger" disabled={drop.isPending} onClick={() => window.confirm('Stop WhatsApp here? Bills will not come in and staff cannot reply from Messages. What was already received stays.') && drop.mutate()}>Disconnect</Button>
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function CopyRow({ label, value, secret }: { label: string; value: string; secret?: boolean }) {
  const [done, setDone] = useState(false)
  return (
    <div><Label>{label}</Label><div className="flex max-w-xl gap-2"><Input readOnly aria-label={label} type={secret ? 'password' : 'text'} value={value} /><Button type="button" variant="outline" onClick={() => void navigator.clipboard.writeText(value).then(() => setDone(true))}>{done ? 'Copied' : 'Copy'}</Button></div></div>
  )
}
