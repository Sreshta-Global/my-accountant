import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Clock, Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Modal } from '@/components/ClientFiles'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { when, type ChatDetail } from '@/lib/messages'
import { cn } from '@/lib/utils'

export function WaIcon({ className }: { className?: string }) {
  return <svg aria-hidden viewBox="0 0 24 24" className={className} fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round"><path d="M3 21l1.7-5A8.6 8.6 0 1 1 8 19.3z" /><path d="M9 9.2c0 3 2.8 5.8 5.8 5.8l1.2-1.6-2-1-1 .8c-.9-.4-1.7-1.2-2.1-2.1l.8-1-1-2z" /></svg>
}

const first = (chat: ChatDetail) => (chat.name.startsWith('+') ? 'this person' : chat.name.split(' ')[0])
const err = (e: unknown) => (e ? <p role="alert" className="text-sm text-danger">{(e as Error).message}</p> : null)

/** Where what is written goes, and for how long one may write freely. */
export function WaBar({ chat }: { chat: ChatDetail }) {
  const wa = chat.wa!
  const [now, setNow] = useState(Date.now)
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 30_000); return () => clearInterval(t) }, [])
  const min = wa.until ? Math.max(0, Math.floor((+new Date(wa.until) - now) / 60_000)) : 0
  const cls = 'flex flex-wrap items-center gap-x-4 gap-y-0.5 px-4 py-2 text-[13px] font-medium md:px-5'
  if (!chat.client_id) return <p className={cn(cls, 'bg-saffron-soft text-[#5e3a00]')}>Only firm admins see this until you choose the client.</p>
  if (!wa.until) return <p className={cn(cls, 'bg-saffron-soft text-[#5e3a00]')}>{wa.last_in ? `Last message from ${first(chat)}: ${when(wa.last_in)}. WhatsApp allows a free reply only for 24 hours.` : `${first(chat)[0].toUpperCase()}${first(chat).slice(1)} has not written to your office number yet. WhatsApp allows only a ready message first.`}</p>
  return <p className={cn(cls, 'bg-wa text-white')}><span className="grow">Goes to {first(chat)}'s WhatsApp from your office number.</span><span className="flex items-center gap-1.5 font-normal"><Clock className="h-3.5 w-3.5" /> Free reply open for {min >= 60 ? `${Math.floor(min / 60)} h ` : ''}{min % 60} min</span></p>
}

/** A number nobody has said the client of, or one put under the wrong client. */
export function WaClient({ chat, modal, onDone, onGone, onClose }: { chat: ChatDetail; modal?: boolean; onDone: () => void; onGone: () => void; onClose?: () => void }) {
  const { me } = useAuth()
  const [id, setId] = useState<number | ''>(chat.wa!.options.length === 1 ? chat.wa!.options[0].id : '')
  const go = useMutation({ mutationFn: () => api(`/api/messages/chats/${chat.id}/client`, { body: { client_id: id } }), onSuccess: onDone })
  const no = useMutation({ mutationFn: () => api(`/api/messages/chats/${chat.id}/not-client`, { method: 'POST' }), onSuccess: onGone })
  const several = chat.wa!.options.map((o) => o.id)
  const clients = (me?.clients ?? []).filter((c) => c.id !== chat.client_id).sort((a, b) => Number(several.includes(b.id)) - Number(several.includes(a.id)))
  const body = (
    <div className="space-y-3 text-sm">
      {modal ? <p>The staff of the client you choose will see this whole chat. The number moves to that client's contacts, so new bills go to their folder. Files already in {chat.client}'s folder stay there.</p>
        : several.length > 1 ? <p><b className="font-semibold">This number is saved for {several.length} clients.</b> Choose which one this chat is for. Files they send still wait for you to say whose they are.</p>
          : <p><b className="font-semibold">Whose number is this?</b> It is saved with that client's contacts, their staff see the chat, and files this person sends go to the client's folder.</p>}
      <div className="flex flex-wrap gap-2">
        <Select aria-label="Client" className="w-full sm:w-72" value={id} onChange={(e) => setId(e.target.value ? Number(e.target.value) : '')}>
          <option value="">Choose a client</option>
          {clients.map((c) => <option key={c.id} value={c.id}>{c.name}{several.includes(c.id) ? ' (number saved here)' : ''}</option>)}
        </Select>
        <Button className="bg-wa" disabled={!id || go.isPending} onClick={() => go.mutate()}>{modal ? 'Change client' : 'Save'}</Button>
        {modal ? <Button variant="outline" onClick={onClose}>Cancel</Button> : <Button variant="outline" disabled={no.isPending} onClick={() => window.confirm('Not a client? This chat is hidden, and what this number writes from now on is not kept here. It stays on the office phone.') && no.mutate()}>Not a client</Button>}
      </div>
      {err(go.error ?? no.error)}
    </div>
  )
  return modal ? <Modal title={`Change the client of ${chat.name}`} onClose={onClose!}><div className="p-5">{body}</div></Modal> : <div className="border-t border-border px-4 py-4 md:px-5">{body}</div>
}

type ReadyT = { values: Record<string, string>; messages: { id: number; title: string; hint: string | null; body: string; ask: string[] }[]; waiting: number }

/** After 24 hours only a ready message goes. */
export function WaClosed({ chat, onSent }: { chat: ChatDetail; onSent: () => void }) {
  const [open, setOpen] = useState(false)
  return (
    <div className="px-3 pb-3 md:px-5 md:pb-4">
      <div className="flex flex-wrap items-center gap-3 rounded-lg border border-border px-4 py-3">
        <div className="min-w-52 flex-1"><b className="text-sm font-semibold">Send a ready message {chat.wa!.last_in ? 'to start again' : 'to start'}</b><p className="text-[13px] text-muted-foreground">Once {first(chat)} replies, you can write freely for 24 hours.</p></div>
        <Button className="bg-wa" onClick={() => setOpen(true)}>Choose a message</Button>
      </div>
      {open && <SendReady chat={chat} onClose={() => setOpen(false)} onSent={() => { setOpen(false); onSent() }} />}
    </div>
  )
}

const BLANK = /\[([^[\]\n]{1,60})\]/g
/** The words with what is filled in standing out, and the empty blanks as they are. */
function Filled({ body, values }: { body: string; values: Record<string, string> }) {
  return <>{body.split(BLANK).map((x, i) => (i % 2 ? (values[x.trim().toLowerCase()]?.trim() ? <b key={i} className="font-semibold">{values[x.trim().toLowerCase()].trim()}</b> : <span key={i} className="rounded bg-black/8 px-1 text-black/60">{x}</span>) : x))}</>
}

const Bubble = ({ children }: { children: React.ReactNode }) => <div className="rounded-lg bg-[#efe7dc] p-3.5"><div className="whitespace-pre-wrap rounded-lg bg-white px-3 py-2.5 text-sm leading-relaxed text-[#1c2333] [overflow-wrap:anywhere]">{children}</div></div>

function SendReady({ chat, onClose, onSent }: { chat: ChatDetail; onClose: () => void; onSent: () => void }) {
  const { me } = useAuth()
  const { data, error } = useQuery<ReadyT>({ queryKey: ['wa-ready', chat.id], queryFn: () => api(`/api/messages/chats/${chat.id}/ready`), refetchInterval: 30_000 })
  const [id, setId] = useState<number | null>(null)
  const [given, setGiven] = useState<Record<string, string>>({})
  const t = data?.messages.find((m) => m.id === id) ?? data?.messages[0]
  const values = { ...given, ...data?.values }
  const send = useMutation({ mutationFn: () => api(`/api/messages/chats/${chat.id}/ready`, { body: { template_id: t!.id, values: Object.fromEntries(t!.ask.map((a) => [a, values[a.toLowerCase()]])) } }), onSuccess: onSent })
  const full = !!t && t.ask.every((a) => values[a.toLowerCase()]?.trim())
  return (
    <Modal title={`Send a ready message to ${first(chat)}`} onClose={onClose}>
      <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); if (full) send.mutate() }}>
        {err(error)}
        {data && !t && <p className="text-sm">{data.waiting ? 'WhatsApp is still checking your ready messages. This usually takes from a few minutes to a day.' : 'No ready message is approved yet.'} {me?.user.role === 'firm_admin' ? <a className="font-medium text-primary underline" href="/connect?tab=whatsapp">Open Connect, WhatsApp</a> : 'A firm admin sends them for approval under Connect.'}</p>}
        {t && (
          <>
            <div role="radiogroup" aria-label="Ready message" className="grid gap-2 sm:grid-cols-2">
              {data!.messages.map((m) => <button key={m.id} type="button" role="radio" aria-checked={m.id === t.id} onClick={() => setId(m.id)} className={cn('cursor-pointer rounded-lg border p-3 text-left', m.id === t.id ? 'border-wa bg-leaf-soft/50 ring-1 ring-wa' : 'border-border hover:bg-muted')}><span className="block text-sm font-semibold">{m.title}</span>{m.hint && <span className="text-xs text-muted-foreground">{m.hint}</span>}</button>)}
            </div>
            {t.ask.map((a) => <div key={`${t.id}${a}`}><Label>{a}</Label><Input aria-label={a} maxLength={300} value={values[a.toLowerCase()] ?? ''} onChange={(e) => setGiven({ ...given, [a.toLowerCase()]: e.target.value })} /></div>)}
            <div><Label>{chat.name.startsWith('+') ? 'They' : first(chat)} will read</Label><Bubble><Filled body={t.body} values={values} /></Bubble></div>
          </>
        )}
        {err(send.error)}
        <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>{t ? 'Cancel' : 'Close'}</Button>{t && <Button className="bg-wa" disabled={!full || send.isPending}>Send on WhatsApp</Button>}</div>
      </form>
    </Modal>
  )
}

// ---- the firm's ready messages (firm admins) ----
type ReadyRow = { id: number; title: string; hint: string | null; body: string; status: 'draft' | 'pending' | 'approved' | 'rejected'; reason: string | null }
const STATE: Record<ReadyRow['status'], [string, 'high' | 'medium' | 'low' | 'neutral']> = { draft: ['Not sent for approval', 'neutral'], pending: ['WhatsApp is checking', 'medium'], approved: ['Approved', 'high'], rejected: ['Not approved', 'low'] }

export function ReadyMessages() {
  const qc = useQueryClient()
  const { data: wa } = useQuery<{ connected: boolean }>({ queryKey: ['whatsapp'], queryFn: () => api('/api/admin/whatsapp') })
  const { data, error } = useQuery<ReadyRow[]>({ queryKey: ['ready-messages'], queryFn: () => api('/api/admin/whatsapp/ready'), enabled: !!wa?.connected, refetchInterval: 60_000 })
  const [edit, setEdit] = useState<ReadyRow | 'new' | null>(null)
  const done = () => qc.invalidateQueries({ queryKey: ['ready-messages'] })
  const ask = useMutation({ mutationFn: (id: number) => api(`/api/admin/whatsapp/ready/${id}/approve`, { method: 'POST' }), onSettled: done })
  const drop = useMutation({ mutationFn: (id: number) => api(`/api/admin/whatsapp/ready/${id}`, { method: 'DELETE' }), onSuccess: done })
  if (!wa?.connected) return null
  return (
    <Card className="mt-4">
      <CardHeader><CardTitle>Ready messages</CardTitle><Button size="sm" variant="outline" className="ml-auto" onClick={() => setEdit('new')}><Plus className="h-4 w-4" /> Add</Button></CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p>When a client has not written for 24 hours, WhatsApp lets you send only messages it has approved. Read each one, change the words if you like, then press <b className="font-semibold">Send for approval</b>. It is needed once for each.</p>
        {err(error ?? ask.error ?? drop.error)}
        <ul className="divide-y divide-border rounded-lg border border-border">
          {data?.map((t) => (
            <li key={t.id} className="space-y-2 p-4">
              <div className="flex flex-wrap items-center gap-2"><b className="font-semibold">{t.title}</b><Badge tone={STATE[t.status][1]}>{STATE[t.status][0]}</Badge>
                <span className="ml-auto flex gap-1">
                  {(t.status === 'draft' || t.status === 'rejected') && <Button size="sm" className="bg-wa" disabled={ask.isPending} onClick={() => ask.mutate(t.id)}>{ask.isPending && ask.variables === t.id ? 'Sending…' : 'Send for approval'}</Button>}
                  <Button size="icon" variant="ghost" aria-label={`Change ${t.title}`} title="Change" onClick={() => setEdit(t)}><Pencil className="h-4 w-4" /></Button>
                  <Button size="icon" variant="ghost" aria-label={`Delete ${t.title}`} title="Delete" onClick={() => window.confirm(`Delete “${t.title}”? Staff can't choose it any more.`) && drop.mutate(t.id)}><Trash2 className="h-4 w-4" /></Button>
                </span>
              </div>
              <p className="max-w-3xl whitespace-pre-wrap text-muted-foreground"><Filled body={t.body} values={{}} /></p>
              {t.reason && <p className="text-danger">{t.reason}</p>}
            </li>
          ))}
        </ul>
      </CardContent>
      {edit && <EditReady t={edit === 'new' ? null : edit} onClose={() => setEdit(null)} onDone={() => { setEdit(null); void done() }} />}
    </Card>
  )
}

function EditReady({ t, onClose, onDone }: { t: ReadyRow | null; onClose: () => void; onDone: () => void }) {
  const [f, setF] = useState({ title: t?.title ?? '', hint: t?.hint ?? '', body: t?.body ?? 'Dear [Name], \n\nFrom [Staff], [Firm]. Thank you.' })
  const save = useMutation({ mutationFn: () => api(`/api/admin/whatsapp/ready${t ? `/${t.id}` : ''}`, { method: t ? 'PUT' : 'POST', body: f }), onSuccess: onDone })
  return (
    <Modal title={t ? `Change ${t.title}` : 'New ready message'} onClose={onClose}>
      <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <div><Label>Title</Label><Input aria-label="Title" autoFocus maxLength={60} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></div>
        <div><Label hint="shown to staff">When to use it</Label><Input aria-label="When to use it" maxLength={120} value={f.hint} onChange={(e) => setF({ ...f, hint: e.target.value })} /></div>
        <div><Label>Message</Label><textarea aria-label="Message" rows={6} maxLength={900} className="w-full rounded-md border border-border p-3 text-sm outline-none focus:border-primary" value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} />
          <p className="mt-1 text-xs text-muted-foreground">[Name], [Company], [Staff] and [Firm] fill themselves. Put anything else staff should type in square brackets too, like [For which period?].</p></div>
        {t && t.status !== 'draft' && f.body.trim() !== t.body && <p className="rounded-md bg-warning/15 px-3 py-2 text-sm">Changed words need WhatsApp's approval again. Until then staff can't send this message.</p>}
        {err(save.error)}
        <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button disabled={f.title.trim().length < 2 || save.isPending}>Save</Button></div>
      </form>
    </Modal>
  )
}
