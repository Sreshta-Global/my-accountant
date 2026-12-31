import { useMutation, useQuery } from '@tanstack/react-query'
import { Check, Download, Eye, FileSpreadsheet, FileText, FolderInput, Image as ImageIcon, Lock, Search, Users } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import { Modal } from '@/components/ClientFiles'
import { Button } from '@/components/ui/button'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { WaIcon } from '@/components/WhatsApp'
import { initials, size, when, type ChatDetail, type ChatFileT, type Kind, type PersonT } from '@/lib/messages'
import { cn } from '@/lib/utils'

export function Avatar({ name, kind = 'direct', small, client }: { name: string; kind?: Kind; small?: boolean; /** a client's person */ client?: boolean | 'wa' }) {
  return (
    <span aria-hidden className={cn('grid shrink-0 place-items-center font-semibold', client === 'wa' || kind === 'whatsapp' ? 'bg-leaf-soft text-wa' : client || kind === 'shared' ? 'bg-[#ece6f9] text-violet' : 'bg-primary/10 text-primary', small ? 'h-8 w-8 text-xs' : 'h-9.5 w-9.5 text-[13px]', kind === 'direct' ? 'rounded-full' : 'rounded-lg')}>
      {kind === 'direct' ? initials(name) : kind === 'whatsapp' ? <WaIcon className="h-4.5 w-4.5" /> : kind === 'shared' ? <Eye className="h-4.5 w-4.5" /> : kind === 'client' ? <Lock className="h-4.5 w-4.5" /> : <Users className="h-4.5 w-4.5" />}
    </span>
  )
}

export function KindTag({ kind, client }: { kind: Kind; client: string | null }) {
  if (kind === 'whatsapp') return <span className={cn('inline-block max-w-full truncate rounded px-1.5 text-xs font-medium leading-5', client ? 'bg-leaf-soft text-wa' : 'bg-saffron-soft text-[#7a4b00]')}>{client ? `WhatsApp, ${client}` : 'WhatsApp, not linked to a client yet'}</span>
  return <span className={cn('inline-block max-w-full truncate rounded px-1.5 text-xs font-medium leading-5', kind === 'shared' ? 'bg-[#ece6f9] text-violet' : 'bg-primary/10 text-primary')}>{kind === 'shared' ? `${client} can see` : kind === 'client' ? `Internal, ${client}` : kind === 'staff' ? 'Staff group' : 'One to one'}</span>
}

const errText = (e: unknown) => (e ? <p role="alert" className="text-sm text-danger">{(e as Error).message}</p> : null)

function FileIcon({ name }: { name: string }) {
  const x = name.split('.').pop()!.toLowerCase()
  const sheet = /^(xlsx?|csv)$/.test(x), photo = /^(png|jpe?g|heic)$/.test(x)
  const I = sheet ? FileSpreadsheet : photo ? ImageIcon : FileText
  return <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-md', sheet ? 'bg-success/15 text-[oklch(0.42_0.12_150)]' : photo ? 'bg-primary/10 text-primary' : 'bg-danger/10 text-danger')}><I className="h-4.5 w-4.5" /></span>
}

const PLACES: Record<string, string> = { master: 'Master Documents', folder: "the client's folder", bills: 'Bills', sales: 'Sales' }

export function FileCard({ f, onSave, mark }: { f: ChatFileT; onSave?: () => void; mark?: (s: string) => ReactNode }) {
  const [err, setErr] = useState('')
  return (
    <div className="w-full max-w-md">
      <div className="flex items-center gap-3 rounded-lg border border-border bg-card px-3 py-2">
        <FileIcon name={f.filename} />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium" title={f.filename}>{mark ? mark(f.filename) : f.filename}</div>
          <div className="text-xs text-muted-foreground">{size(f.size)}{f.saved_to.length > 0 && `, saved to ${f.saved_to.map((x) => PLACES[x]).join(' and ')}`}</div>
        </div>
        {onSave && <Button size="sm" variant="ghost" className="text-primary" onClick={onSave} aria-label={`Save ${f.filename} to the client`} title="Save to the client"><FolderInput className="h-4 w-4" /> <span className="hidden sm:inline">Save to…</span></Button>}
        <Button size="icon" variant="ghost" aria-label={`Download ${f.filename}`} title="Download" onClick={() => { setErr(''); download(`/api/messages/files/${f.id}`, f.filename).catch((e) => setErr(e.message)) }}><Download className="h-4 w-4" /></Button>
      </div>
      {err && <p role="alert" className="mt-1 text-xs text-danger">{err}</p>}
    </div>
  )
}

/** A list of people to tick, with a box to find a name. */
export function PeoplePicker({ people, picked, onPick, one, none }: { people: PersonT[]; picked: number[]; onPick: (ids: number[]) => void; one?: boolean; /** said when there is nobody */ none?: string }) {
  const [q, setQ] = useState('')
  const words = q.toLowerCase().split(/\s+/)
  const shown = people.filter((p) => words.every((w) => `${p.name} ${p.designation ?? ''}`.toLowerCase().includes(w)))
  return (
    <div>
      {people.length > 6 && <Input aria-label="Find a person" placeholder="Find by name or designation" className="mb-1" value={q} onChange={(e) => setQ(e.target.value)} />}
      <ul className="max-h-64 divide-y divide-border overflow-y-auto">
        {shown.map((p) => {
          const on = picked.includes(p.id)
          return (
            <li key={p.id}>
              <label className="flex cursor-pointer items-center gap-3 px-1 py-2 text-sm hover:bg-muted">
                <input type={one ? 'radio' : 'checkbox'} name="person" className="h-4 w-4 accent-[var(--color-primary)]" checked={on} onChange={() => onPick(one ? [p.id] : on ? picked.filter((x) => x !== p.id) : [...picked, p.id])} />
                <span className="font-medium">{p.name}</span>
                <span className="text-muted-foreground">{[p.designation, p.partner && 'reporting partner', p.waiting && 'has not signed in yet'].filter(Boolean).join(', ')}</span>
                {p.client && <span className="ml-auto rounded bg-[#ece6f9] px-1.5 text-xs font-medium leading-5 text-violet">Client</span>}
              </label>
            </li>
          )
        })}
      </ul>
      {shown.length === 0 && <p className="py-3 text-sm text-muted-foreground">{people.length ? 'Nobody by that name.' : none ?? 'Nobody else to choose. A firm admin adds staff and their access under Admin.'}</p>}
    </div>
  )
}

const HOW: { id: Kind; title: string; text: string }[] = [
  { id: 'direct', title: 'One person', text: 'A private chat between two of you.' },
  { id: 'staff', title: 'Staff group', text: 'For a team or a subject.' },
  { id: 'client', title: 'About a client', text: 'Internal. The client cannot see it.' },
  { id: 'shared', title: 'With a client', text: 'The client’s people and your staff.' },
  { id: 'whatsapp', title: 'On WhatsApp', text: 'One person at a client, on their WhatsApp.' },
]

export function NewChat({ onClose, onMade }: { onClose: () => void; onMade: (id: number) => void }) {
  const { me } = useAuth()
  const [kind, setKind] = useState<Kind>('direct')
  const [client, setClient] = useState<number | ''>('')
  const [name, setName] = useState('')
  const [ids, setIds] = useState<number[]>([])
  const wa = kind === 'whatsapp'
  const about = kind === 'client' || kind === 'shared' || wa
  const cid = about ? client : ''
  const ready = !wa && (!about || client !== '')
  const shared = kind === 'shared'
  const { data: people = [], error } = useQuery<PersonT[]>({ queryKey: ['chat-people', cid, shared], queryFn: () => api(`/api/messages/people${cid ? `?client_id=${cid}&with_client=${shared}` : ''}`), enabled: ready })
  const staff = people.filter((p) => !p.client && p.id !== me?.user.id)
  const theirs = people.filter((p) => p.client)
  const make = useMutation({
    mutationFn: () => wa ? api('/api/messages/whatsapp', { body: { contact_id: ids[0] } }) : api('/api/messages/chats', { body: { user_ids: ids, direct: kind === 'direct', name, client_id: cid || null, with_client: shared } }),
    onSuccess: (r) => onMade(r.id),
  })
  return (
    <Modal title="New conversation" onClose={onClose}>
      <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); make.mutate() }}>
        <div role="radiogroup" aria-label="Kind of conversation" className="grid grid-cols-2 gap-2">
          {HOW.map((h) => (
            <button key={h.id} type="button" role="radio" aria-checked={kind === h.id} onClick={() => { setKind(h.id); setIds([]) }}
              className={cn('cursor-pointer rounded-lg border p-3 text-left', kind !== h.id ? 'border-border hover:bg-muted' : h.id === 'whatsapp' ? 'border-wa bg-leaf-soft/50 ring-1 ring-wa' : h.id === 'shared' ? 'border-violet bg-tint ring-1 ring-violet' : 'border-primary bg-primary/5 ring-1 ring-primary')}>
              <span className="block text-sm font-semibold">{h.title}</span><span className="text-xs text-muted-foreground">{h.text}</span>
            </button>
          ))}
        </div>
        {shared && <p className="flex items-center gap-2 rounded-md bg-violet px-3 py-2 text-sm font-medium text-white"><Eye className="h-4 w-4 shrink-0" /> The client will see everything written in this group.</p>}
        {about && (
          <div><Label>Client</Label>
            <Select aria-label="Client" value={client} onChange={(e) => { setClient(e.target.value ? Number(e.target.value) : ''); setIds([]) }}>
              <option value="">Choose a client</option>
              {me?.clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          </div>
        )}
        {wa && cid && <WaPeople client={cid} picked={ids} onPick={setIds} />}
        {kind !== 'direct' && !wa && <div><Label>Group name</Label><Input aria-label="Group name" maxLength={80} value={name} placeholder={about ? 'For example: GST and accounts' : 'For example: GST team'} onChange={(e) => setName(e.target.value)} /></div>}
        {ready && shared && <div><Label>People from the client</Label><PeoplePicker people={theirs} picked={ids} onPick={setIds} none="Nobody at this client has a login yet. A firm admin adds one under Client login." /></div>}
        {ready && <div><Label>{kind === 'direct' ? 'Who?' : shared ? 'People from your firm' : kind === 'client' ? 'People with access to this client' : 'People'}</Label><PeoplePicker people={staff} picked={ids} onPick={setIds} one={kind === 'direct'} /></div>}
        {errText(error ?? make.error)}
        <div className="flex justify-end gap-2">
          <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
          <Button disabled={!ids.length || (shared && !ids.some((i) => i < 0)) || (kind !== 'direct' && !wa && !name.trim()) || make.isPending}>{wa ? 'Open chat' : kind === 'direct' ? 'Start chat' : `Create group${ids.length ? ` with ${ids.length + 1} people` : ''}`}</Button>
        </div>
      </form>
    </Modal>
  )
}

/** The client's saved contacts with a mobile number. */
function WaPeople({ client, picked, onPick }: { client: number; picked: number[]; onPick: (ids: number[]) => void }) {
  const { data } = useQuery<{ connected: boolean; people: { id: number; name: string; number: string }[] }>({ queryKey: ['wa-people', client], queryFn: () => api(`/api/messages/whatsapp/people?client_id=${client}`) })
  if (!data) return null
  if (!data.connected) return <p className="rounded-md bg-warning/15 px-3 py-2 text-sm">The office WhatsApp number is not connected yet. A firm admin does that under Connect.</p>
  return <div><Label>Who?</Label><PeoplePicker people={data.people.map((p) => ({ id: p.id, name: p.name, designation: p.number }))} picked={picked} onPick={onPick} one none="No mobile number is saved for this client. Add the person under Client login > Contacts." /></div>
}

export function AddPeople({ chat, onClose, onDone }: { chat: ChatDetail; onClose: () => void; onDone: () => void }) {
  const [ids, setIds] = useState<number[]>([])
  const [old, setOld] = useState(false)
  const { data: people = [] } = useQuery<PersonT[]>({ queryKey: ['chat-people', chat.client_id ?? '', chat.kind === 'shared'], queryFn: () => api(`/api/messages/people${chat.client_id ? `?client_id=${chat.client_id}&with_client=${chat.kind === 'shared'}` : ''}`) })
  const add = useMutation({ mutationFn: () => api(`/api/messages/chats/${chat.id}/members`, { body: { user_ids: ids, show_old: old } }), onSuccess: () => { onDone(); onClose() } })
  return (
    <Modal title={`Add people to ${chat.name}`} onClose={onClose}>
      <div className="space-y-4 p-5">
        <PeoplePicker people={people.filter((p) => !chat.members.some((m) => m.id === p.id))} picked={ids} onPick={setIds} />
        <label className="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4 accent-[var(--color-primary)]" checked={old} onChange={(e) => setOld(e.target.checked)} /> Show them the old messages and files too</label>
        {errText(add.error)}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button disabled={!ids.length || add.isPending} onClick={() => add.mutate()}>Add{ids.length ? ` ${ids.length}` : ''}</Button></div>
      </div>
    </Modal>
  )
}

export function Rename({ chat, onClose, onDone }: { chat: ChatDetail; onClose: () => void; onDone: () => void }) {
  const [name, setName] = useState(chat.name)
  const go = useMutation({ mutationFn: () => api(`/api/messages/chats/${chat.id}`, { method: 'PATCH', body: { name } }), onSuccess: () => { onDone(); onClose() } })
  return (
    <Modal title="Rename group" onClose={onClose}>
      <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <Input aria-label="Group name" autoFocus maxLength={80} value={name} onChange={(e) => setName(e.target.value)} />
        {errText(go.error)}
        <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button disabled={!name.trim() || go.isPending}>Save</Button></div>
      </form>
    </Modal>
  )
}

export function Confirm({ title, text, action, onClose, run }: { title: string; text: string; action: string; onClose: () => void; run: () => Promise<unknown> }) {
  const go = useMutation({ mutationFn: run, onSuccess: onClose })
  return (
    <Modal title={title} onClose={onClose}>
      <div className="space-y-4 p-5 text-sm"><p>{text}</p>{errText(go.error)}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button variant="danger" disabled={go.isPending} onClick={() => go.mutate()}>{action}</Button></div>
      </div>
    </Modal>
  )
}

/** Where a file from a client's group goes: Master Documents, their own folders if they sent it, or Bills or Sales to be read. */
export function SaveFile({ f, chat, fromClient, onClose, onDone }: { f: ChatFileT; fromClient: boolean; chat: ChatDetail; onClose: () => void; onDone: () => void }) {
  const { me } = useAuth()
  const orgs = me?.clients.find((c) => c.id === chat.client_id)?.orgs ?? []
  const [to, setTo] = useState([...(fromClient ? ['folder'] : []), 'master', 'bills', 'sales'].find((x) => !f.saved_to.includes(x)) ?? 'master')
  const [title, setTitle] = useState(f.filename.replace(/\.\w+$/, ''))
  const [category, setCategory] = useState('Other')
  const [open, setOpen] = useState(false)
  const [org, setOrg] = useState<number | ''>(orgs.length === 1 ? orgs[0].id : '')
  const { data: portal } = useQuery<{ categories: string[] }>({ queryKey: ['client-portal', chat.client_id, 'categories'], queryFn: () => api(`/api/clients/${chat.client_id}/portal`) })
  const go = useMutation({ mutationFn: () => api(`/api/messages/files/${f.id}/save`, { body: { to, title, category, admin_only: !open, org_id: org || null } }), onSuccess: onDone })
  if (go.isSuccess) return (
    <Modal title="Saved" onClose={onClose}>
      <div className="space-y-4 p-5 text-sm">
        <p className="flex items-center gap-2"><Check className="h-4 w-4 text-success" /> {f.filename} is now in {PLACES[to]}{to === 'folder' ? '' : ` of ${chat.client}`}.</p>
        <div className="flex justify-end gap-2">{(to === 'bills' || to === 'sales') && <a className="inline-flex h-9 items-center rounded-md border border-border px-4 text-sm font-medium hover:bg-muted" href={`/${to}/${go.data.batch_id}`}>Open it there</a>}<Button onClick={onClose}>Done</Button></div>
      </div>
    </Modal>
  )
  return (
    <Modal title={`Save ${f.filename}`} onClose={onClose}>
      <form className="space-y-4 p-5" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <div role="radiogroup" aria-label="Where to" className={cn('grid gap-2', fromClient ? 'grid-cols-2' : 'grid-cols-3')}>
          {Object.entries(PLACES).filter(([id]) => fromClient || id !== 'folder').map(([id, l]) => (
            <button key={id} type="button" role="radio" aria-checked={to === id} disabled={f.saved_to.includes(id)} onClick={() => setTo(id)}
              className={cn('cursor-pointer rounded-lg border p-2.5 text-sm font-medium disabled:opacity-50', to === id ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-border hover:bg-muted')}>{l[0].toUpperCase() + l.slice(1)}{f.saved_to.includes(id) && <span className="block text-xs font-normal">Saved</span>}</button>
          ))}
        </div>
        {to === 'master' ? (
          <>
            <div><Label>Name</Label><Input aria-label="Name" maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} /></div>
            <div><Label>Type</Label><Select aria-label="Type" value={category} onChange={(e) => setCategory(e.target.value)}>{(portal?.categories ?? ['Other']).map((c) => <option key={c}>{c}</option>)}</Select></div>
            <p className="rounded-md bg-warning/15 px-3 py-2 text-sm">The client's admin will see this file in their Master Documents.</p>
            <label className="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" className="h-4 w-4 accent-[var(--color-primary)]" checked={open} onChange={(e) => setOpen(e.target.checked)} /> The client's staff can see it too</label>
          </>
        ) : to === 'folder' ? <p className="text-sm text-muted-foreground">It goes into this month's folder, under “Sent in Messages”, with the other files the client sent. The client's admin sees it there.</p> : (
          <>
            <p className="text-sm text-muted-foreground">It goes in as a new batch and is read like any uploaded {to === 'bills' ? 'bill' : 'invoice'}. The client is not told.</p>
            {orgs.length > 1 && <div><Label>Books</Label><Select aria-label="Books" value={org} onChange={(e) => setOrg(Number(e.target.value))}><option value="">Choose</option>{orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select></div>}
          </>
        )}
        {errText(go.error)}
        <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={onClose}>Cancel</Button><Button disabled={go.isPending}>Save</Button></div>
      </form>
    </Modal>
  )
}

export type Pick = { id: number; filename: string; size: number }
export function ClientFilePicker({ chat, have, onClose, onPick }: { chat: ChatDetail; have: Pick[]; onClose: () => void; onPick: (p: Pick[]) => void }) {
  const [q, setQ] = useState('')
  const [picked, setPicked] = useState<Pick[]>(have)
  const { data = [], isLoading, error } = useQuery<(Pick & { where: string; at: string })[]>({ queryKey: ['chat-client-files', chat.id, q], queryFn: () => api(`/api/messages/chats/${chat.id}/client-files?q=${encodeURIComponent(q)}`), placeholderData: (p) => p })
  return (
    <Modal title={`Files of ${chat.client}`} onClose={onClose}>
      <div className="space-y-3 p-5">
        <div className="relative"><Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" /><Input autoFocus aria-label="Find a file" placeholder="Find by file name" className="pl-9" value={q} onChange={(e) => setQ(e.target.value)} /></div>
        {errText(error)}
        <ul className="max-h-80 divide-y divide-border overflow-y-auto">
          {data.map((d) => {
            const on = picked.some((p) => p.id === d.id)
            return (
              <li key={d.id}><label className="flex cursor-pointer items-center gap-3 py-2 text-sm hover:bg-muted">
                <input type="checkbox" className="h-4 w-4 accent-[var(--color-primary)]" checked={on} onChange={() => setPicked(on ? picked.filter((p) => p.id !== d.id) : [...picked, d])} />
                <span className="min-w-0 flex-1"><span className="block truncate font-medium">{d.filename}</span><span className="block truncate text-xs text-muted-foreground">{d.where}, {size(d.size)}, {when(d.at)}</span></span>
              </label></li>
            )
          })}
        </ul>
        {!isLoading && !data.length && <p className="py-3 text-sm text-muted-foreground">{q ? 'No file by that name.' : 'This client has no files here yet.'}</p>}
        <div className="flex justify-end gap-2"><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={() => { onPick(picked); onClose() }}>Add {picked.length || ''} to the message</Button></div>
      </div>
    </Modal>
  )
}
