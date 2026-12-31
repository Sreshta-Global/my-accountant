import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, CircleHelp, Eye, FileText, FolderOpen, Info, Lock, MessagesSquare, MoreHorizontal, Paperclip, Pin, Plus, Reply, Search, Send, UserPlus, X } from 'lucide-react'
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { useSearchParams } from 'react-router-dom'
import { AddPeople, Avatar, ClientFilePicker, Confirm, FileCard, KindTag, NewChat, Rename, SaveFile, type Pick } from '@/components/ChatParts'
import { MessagesGuide } from '@/components/MessagesGuide'
import { Ticks } from '@/components/Ticks'
import { WaBar, WaClient, WaClosed } from '@/components/WhatsApp'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dayName, size, time, when, type ChatDetail, type ChatFileT, type ChatRow, type Hit, type Msg, type MsgPage, type PersonT } from '@/lib/messages'
import { shrink } from '@/lib/uploads'
import { cn } from '@/lib/utils'

type Draft = { text: string; files: File[]; docs: Pick[]; reply: Msg | null }
const EMPTY: Draft = { text: '', files: [], docs: [], reply: null }

export function MessagesPage() {
  const [sp, setSp] = useSearchParams()
  const chat = Number(sp.get('chat')) || null
  const at = Number(sp.get('at')) || null
  const q = sp.get('q')
  const [making, setMaking] = useState(false)
  const drafts = useRef(new Map<number, Draft>())
  const { data: chats, error } = useQuery<ChatRow[]>({ queryKey: ['chats'], queryFn: () => api('/api/messages/chats'), refetchInterval: 8000 })
  const open = (id: number, msg?: number) => setSp(msg ? { chat: String(id), at: String(msg) } : { chat: String(id) })
  const search = (v: string | null, group?: number) => setSp(v === null ? {} : { q: v, ...(group ? { in: String(group) } : {}) })
  const guide = () => setSp({ guide: '1' })
  const showing = sp.get('guide') ? 'guide' : q !== null ? 'search' : chat ? 'chat' : 'list'
  return (
    <div className="relative -m-4 flex h-[calc(100dvh-3.5rem)] bg-card md:-m-6">
      <ChatList chats={chats} error={error} at={q === null ? chat : null} onOpen={open} onNew={() => setMaking(true)} onSearch={() => search('')} onGuide={guide} className={showing === 'list' ? 'flex' : 'hidden lg:flex'} />
      {showing === 'guide' && <MessagesGuide onClose={() => setSp({})} />}
      {showing === 'search' && <SearchPane q={q!} group={Number(sp.get('in')) || null} chats={chats ?? []} onQ={(v) => search(v, Number(sp.get('in')) || undefined)} onGroup={(g) => search(q!, g ?? undefined)} onOpen={open} onClose={() => search(null)} />}
      {showing === 'chat' && <Conversation key={`${chat}:${at ?? ''}`} id={chat!} at={at} drafts={drafts.current} onBack={() => setSp({})} onLatest={() => open(chat!)} onGo={(m) => open(chat!, m)} onSearch={() => search('', chat!)} />}
      {showing === 'list' && (
        <div className="hidden flex-1 place-items-center p-8 text-center lg:grid">
          <div className="max-w-sm">
            <MessagesSquare className="mx-auto mb-3 h-9 w-9 text-primary" />
            <p className="font-semibold">{chats?.length ? 'Choose a conversation' : 'Start your first conversation'}</p>
            <p className="mb-4 mt-1 text-sm text-muted-foreground">Write to one person, a staff group or a client. A client sees only a group made with them, or their own WhatsApp chat.</p>
            <div className="flex justify-center gap-2"><Button onClick={() => setMaking(true)}><Plus className="h-4 w-4" /> New</Button><Button variant="outline" onClick={guide}><CircleHelp className="h-4 w-4" /> How to use Messages</Button></div>
          </div>
        </div>
      )}
      {making && <NewChat onClose={() => setMaking(false)} onMade={(id) => { setMaking(false); open(id) }} />}
    </div>
  )
}

const FILTERS = [['all', 'All'], ['client', 'Clients'], ['whatsapp', 'WhatsApp'], ['staff', 'Staff'], ['new', 'Unread']] as const

function ChatList({ chats, error, at, onOpen, onNew, onSearch, onGuide, className }: { chats?: ChatRow[]; error: unknown; at: number | null; onOpen: (id: number) => void; onNew: () => void; onSearch: () => void; onGuide: () => void; className: string }) {
  const [f, setF] = useState<(typeof FILTERS)[number][0]>('all')
  const shown = chats?.filter((c) => (f === 'all' ? true : f === 'new' ? c.unread > 0 : f === 'whatsapp' ? c.kind === 'whatsapp' : f === 'client' ? !!c.client_id : !c.client_id && c.kind !== 'whatsapp'))
  return (
    <section aria-label="Conversations" className={cn('w-full shrink-0 flex-col border-r border-border lg:w-80', className)}>
      <div className="space-y-3 p-4 pb-3">
        <div className="flex items-center justify-between"><h1 className="text-xl font-semibold">Messages</h1><Button size="sm" className="h-9 px-3 text-sm" onClick={onNew}><Plus className="h-4 w-4" /> New</Button></div>
        <button onClick={onSearch} className="flex h-9 w-full cursor-pointer items-center gap-2 rounded-md border border-border px-3 text-sm text-muted-foreground hover:bg-muted"><Search className="h-4 w-4" /> Search messages and files</button>
        <div role="group" aria-label="Show" className="flex gap-1">
          {FILTERS.map(([id, l]) => <button key={id} aria-pressed={f === id} onClick={() => setF(id)} className={cn('cursor-pointer rounded-full px-2 py-1 text-[13px] font-medium', f === id ? 'bg-primary/10 text-primary' : 'text-muted-foreground hover:bg-muted')}>{l}</button>)}
        </div>
      </div>
      {!!error && <p role="alert" className="px-4 text-sm text-danger">{(error as Error).message}</p>}
      <ul className="min-h-0 flex-1 overflow-y-auto">
        {shown?.map((c) => (
          <li key={c.id}>
            <button onClick={() => onOpen(c.id)} aria-current={at === c.id ? 'true' : undefined} className={cn('flex w-full cursor-pointer gap-3 px-4 py-2.5 text-left', at === c.id ? 'bg-primary/7' : 'hover:bg-muted')}>
              <Avatar name={c.name} kind={c.kind} />
              <span className="min-w-0 flex-1">
                <span className="flex items-baseline gap-2"><span className={cn('truncate text-sm', c.unread ? 'font-bold' : 'font-semibold')}>{c.name}</span>{c.last && <span className="ml-auto shrink-0 text-xs text-muted-foreground">{when(c.last.at)}</span>}</span>
                <span className="flex items-center gap-2">
                  <Ticks tick={c.last?.tick} />
                  <span className={cn('truncate text-[13px]', c.unread ? 'text-foreground' : 'text-muted-foreground')}>{c.last ? `${c.last.mine ? 'You: ' : c.kind === 'direct' || (c.kind === 'whatsapp' && c.last.from_client) ? '' : `${c.last.by.split(' ')[0]}${c.last.from_client ? ' (client)' : ''}: `}${c.last.text}` : 'No messages yet'}</span>
                  {c.unread > 0 && <span aria-label={`${c.unread} unread`} className="ml-auto min-w-5 shrink-0 rounded-full bg-primary px-1.5 text-center text-xs font-semibold leading-5 text-primary-foreground">{c.unread > 99 ? '99+' : c.unread}</span>}
                </span>
                <KindTag kind={c.kind} client={c.client} />
              </span>
            </button>
          </li>
        ))}
        {shown?.length === 0 && <li className="px-4 py-6 text-center text-sm text-muted-foreground">{chats?.length ? 'Nothing here.' : 'No conversations yet.'}</li>}
      </ul>
      <button onClick={onGuide} className="flex cursor-pointer items-center gap-2 border-t border-border px-4 py-3 text-left text-sm font-medium text-primary hover:bg-muted"><CircleHelp className="h-4 w-4" /> How to use Messages</button>
    </section>
  )
}

function Conversation({ id, at, drafts, onBack, onLatest, onGo, onSearch }: { id: number; at: number | null; drafts: Map<number, Draft>; onBack: () => void; onLatest: () => void; onGo: (msg: number) => void; onSearch: () => void }) {
  const qc = useQueryClient()
  const { me } = useAuth()
  const [start, setStart] = useState<number | null>(at ? Math.max(1, at) : null)
  const [info, setInfo] = useState(false)
  const [modal, setModal] = useState<ReactNode>(null)
  const [draft, setDraft] = useState<Draft>(() => drafts.get(id) ?? EMPTY)
  useEffect(() => { drafts.set(id, draft) }, [drafts, id, draft])
  const { data: chat, error } = useQuery<ChatDetail>({ queryKey: ['chat', id], queryFn: () => api(`/api/messages/chats/${id}`), refetchInterval: 15_000, retry: false })
  const { data: page } = useQuery<MsgPage>({ queryKey: ['chat-messages', id, start], queryFn: () => api(`/api/messages/chats/${id}/messages${start ? `?start=${start}` : ''}`), refetchInterval: 4000, placeholderData: keepPreviousData, retry: false })
  const again = useCallback(() => Promise.all([['chat', id], ['chat-messages', id], ['chats'], ['chat-unread']].map((k) => qc.invalidateQueries({ queryKey: k }))), [qc, id])

  // Read once it is on screen.
  const last = page?.messages.at(-1)?.id
  const readTo = me ? page?.read[me.user.id] : undefined
  useEffect(() => {
    if (!last || readTo === undefined || last <= readTo || page?.newer) return
    const mark = () => { if (!document.hidden) void api(`/api/messages/chats/${id}/read`, { body: { last_id: last } }).then(() => { void qc.invalidateQueries({ queryKey: ['chats'] }); void qc.invalidateQueries({ queryKey: ['chat-unread'] }) }).catch(() => {}) }
    mark()
    document.addEventListener('visibilitychange', mark)
    return () => document.removeEventListener('visibilitychange', mark)
  }, [id, last, readTo, page?.newer, qc])

  // Stays at the bottom while new ones come in, unless the reader has scrolled up; older ones load without a jump.
  const box = useRef<HTMLDivElement>(null)
  const low = useRef(true)
  const grown = useRef<{ first: number; height: number } | null>(null)
  const landed = useRef(false)
  const first = page?.messages[0]?.id
  const ready = !!chat // the box is drawn only once both have come
  useLayoutEffect(() => {
    const el = box.current
    if (!el || !page) return
    const target = at && !landed.current ? el.querySelector(`[data-m="${at}"]`) : null
    if (target) { target.scrollIntoView({ block: 'center' }); landed.current = true; low.current = false }
    else if (grown.current && first !== grown.current.first) { el.scrollTop += el.scrollHeight - grown.current.height; grown.current = null }
    else if (low.current) el.scrollTop = el.scrollHeight
  }, [page, first, at, ready])
  const older = () => { if (box.current && page?.older && first) { grown.current = { first, height: box.current.scrollHeight }; setStart(page.older) } }
  const jump = (m: number) => {
    const el = box.current?.querySelector(`[data-m="${m}"]`)
    if (el) { el.scrollIntoView({ block: 'center', behavior: 'smooth' }); el.animate([{ backgroundColor: 'color-mix(in srgb, var(--color-warning) 35%, transparent)' }, { backgroundColor: 'transparent' }], 1800) }
    else onGo(m)
    setInfo(false)
  }

  if (error) return <div className="flex-1 p-6"><p role="alert" className="mb-3 text-sm">{(error as Error).message}</p><Button variant="outline" onClick={onBack}>Back to Messages</Button></div>
  if (!chat || !page) return <div className="flex-1 p-6 text-sm text-muted-foreground">Loading…</div>
  const shared = chat.kind === 'shared'
  const wa = chat.kind === 'whatsapp' ? chat.wa! : null
  const others = chat.members.filter((m) => m.id !== me?.user.id)
  const close = () => setModal(null)
  const del = (m: Msg) => setModal(<Confirm title="Delete this message?" text="Everyone in the chat will see “Message deleted” in its place. What it said stays readable to the reporting partner and to firm admins in the group. This cannot be undone." action="Delete" onClose={close} run={async () => { await api(`/api/messages/chats/${id}/messages/${m.id}`, { method: 'DELETE' }); await again() }} />)
  const save = (f: ChatFileT, fromClient: boolean) => setModal(<SaveFile f={f} fromClient={fromClient} chat={chat} onClose={close} onDone={() => void again()} />)
  const lastMine = [...page.messages].reverse().find((m) => !m.note)
  const by = !wa && lastMine?.mine && !lastMine.deleted ? others.filter((o) => (page.read[o.id] ?? 0) >= lastMine.id) : []

  return (
    <>
      <section aria-label={chat.name} className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-border px-3 py-2.5 md:px-5">
          <Button size="icon" variant="ghost" aria-label="Back" className="lg:hidden" onClick={onBack}><ArrowLeft className="h-4 w-4" /></Button>
          <Avatar name={chat.name} kind={chat.kind} />
          <div className="min-w-0 flex-1">
            <h2 className="truncate font-semibold">{chat.name}</h2>
            <p className="truncate text-[13px] text-muted-foreground">{wa ? `${chat.client ?? 'Not linked to a client yet'}, WhatsApp${chat.name === wa.number ? '' : ` ${wa.number}`}` : chat.kind === 'direct' ? others[0]?.designation ?? 'One to one' : chat.kind === 'shared' ? `${chat.client}, ${chat.members.filter((m) => !m.client).length} from your firm, ${chat.members.filter((m) => m.client).length} from the client` : [chat.client, `${chat.members.length} people`].filter(Boolean).join(', ')}</p>
          </div>
          <Button size="icon" variant="ghost" aria-label="Search in this chat" title="Search in this chat" onClick={onSearch}><Search className="h-4 w-4" /></Button>
          <Button size="icon" variant="ghost" className="xl:hidden" aria-label="People and files" title="People and files" aria-expanded={info} onClick={() => setInfo(!info)}><Info className="h-4 w-4" /></Button>
        </header>
        {wa ? <WaBar chat={chat} /> : <p className={cn('flex items-center gap-2 px-4 py-2 text-[13px] font-medium md:px-5', shared ? 'bg-violet text-white' : 'bg-primary/7 text-primary')}>{shared ? <Eye className="h-4 w-4 shrink-0" /> : <Lock className="h-3.5 w-3.5 shrink-0" />} {shared ? 'The client can see everything written here.' : chat.kind === 'direct' ? 'Only the two of you can see this.' : chat.kind === 'client' ? 'Only your firm can see this. The client cannot.' : 'Only the people in this group can see this.'}</p>}
        <div ref={box} onScroll={(e) => { const t = e.currentTarget; low.current = !page.newer && t.scrollHeight - t.scrollTop - t.clientHeight < 80 }} className="min-h-0 flex-1 overflow-y-auto px-3 py-4 md:px-5">
          {page.older && <div className="mb-3 text-center"><Button size="sm" variant="outline" onClick={older}>Show older messages</Button></div>}
          <ol className="space-y-4">
            {page.messages.map((m, i) => (
              <li key={m.id} data-m={m.id} className={cn('rounded-md', m.id === at && 'bg-warning/15')}>
                {(i === 0 || dayName(page.messages[i - 1].at) !== dayName(m.at)) && <p className="mb-3 text-center text-xs text-muted-foreground">{dayName(m.at)}</p>}
                <Message m={m} chat={chat} group={id} canWrite={chat.joined} onReply={() => { setDraft({ ...draft, reply: m }); document.getElementById('chat-box')?.focus() }} onDelete={() => del(m)} onJump={jump} onSave={chat.client_id ? (f) => save(f, m.user.client === true) : undefined} again={again} />
              </li>
            ))}
          </ol>
          {by.length > 0 && by.length < others.length && !page.newer && <p className="mt-1 pl-12.5 text-xs text-muted-foreground" title={by.map((b) => b.name).join(', ')}>Read by {by.map((b) => b.name.split(' ')[0]).slice(0, 3).join(', ')}{by.length > 3 && ` and ${by.length - 3} more`}</p>}
          {page.newer && <div className="sticky bottom-0 pt-3 text-center"><Button size="sm" onClick={onLatest}>Go to the latest messages</Button></div>}
        </div>
        {wa && !chat.client_id ? <WaClient chat={chat} onDone={() => void again()} onGone={() => { onBack(); void qc.invalidateQueries({ queryKey: ['chats'] }) }} />
          : wa && !wa.until ? <WaClosed chat={chat} onSent={() => { low.current = true; void again() }} />
          : chat.joined ? <Composer chat={chat} draft={draft} setDraft={setDraft} onPickFiles={() => setModal(<ClientFilePicker chat={chat} have={draft.docs} onClose={close} onPick={(docs) => setDraft((d) => ({ ...d, docs }))} />)}
          onSent={() => { low.current = true; if (page.newer) onLatest(); void again() }} />
          : <JoinBar id={id} again={again} />}
      </section>
      <aside aria-label="People and files" className={cn('w-72 shrink-0 overflow-y-auto border-l border-border p-4 xl:block', info ? 'absolute bottom-0 right-0 top-14 z-20 bg-card shadow-xl xl:static xl:shadow-none' : 'hidden')}>
        <InfoPane chat={chat} meId={me?.user.id} onJump={jump}
          onClient={() => setModal(<WaClient modal chat={chat} onDone={() => { close(); void again() }} onGone={close} onClose={close} />)}
          onAdd={() => setModal(<AddPeople chat={chat} onClose={close} onDone={() => void again()} />)}
          onRename={() => setModal(<Rename chat={chat} onClose={close} onDone={() => void again()} />)}
          onRemove={(p) => { const self = p.id === me?.user.id; setModal(<Confirm title={self ? 'Leave this group?' : `Remove ${p.name}?`} text={self ? 'You will not see this group any more. Someone in it can add you again.' : `${p.name} will not see this group any more. Their messages stay.`} action={self ? 'Leave' : 'Remove'} onClose={close} run={async () => { await api(`/api/messages/chats/${id}/members/${p.id}`, { method: 'DELETE' }); if (self) { onBack(); void qc.invalidateQueries({ queryKey: ['chats'] }) } else await again() }} />) }} />
      </aside>
      {modal}
    </>
  )
}

function JoinBar({ id, again }: { id: number; again: () => Promise<unknown> }) {
  const go = useMutation({ mutationFn: () => api(`/api/messages/chats/${id}/join`, { method: 'POST' }), onSuccess: again })
  return <div className="flex flex-wrap items-center gap-3 border-t border-border px-4 py-3 text-sm md:px-5"><span className="flex-1 text-muted-foreground">You can read this as the client's reporting partner. Join to write; the group will be told.</span><Button disabled={go.isPending} onClick={() => go.mutate()}>Join group</Button>{go.error && <span role="alert" className="text-danger">{go.error.message}</span>}</div>
}

const LINK = /(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]])/g
function Body({ text, names }: { text: string; names: string[] }) {
  const parts = useMemo(() => {
    const at = names.length ? new RegExp(`(@(?:${names.map((n) => n.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).sort((a, b) => b.length - a.length).join('|')}))`, 'g') : null
    return text.split(LINK).flatMap((p, i) => (i % 2 ? [<a key={i} href={p} target="_blank" rel="noopener noreferrer" className="break-all text-primary underline">{p}</a>]
      : at ? p.split(at).map((x, j) => (j % 2 ? <span key={`${i}.${j}`} className="rounded bg-primary/10 px-1 font-medium text-primary">{x}</span> : x)) : [p]))
  }, [text, names])
  return <p className="max-w-2xl whitespace-pre-wrap text-sm leading-relaxed [overflow-wrap:anywhere]">{parts}</p>
}

function Message({ m, chat, group, canWrite, onReply, onDelete, onJump, onSave, again }: { m: Msg; chat: ChatDetail; group: number; canWrite: boolean; onReply: () => void; onDelete: () => void; onJump: (id: number) => void; onSave?: (f: ChatFileT) => void; again: () => Promise<unknown> }) {
  const [menu, setMenu] = useState(false)
  const holder = useRef<HTMLDivElement>(null)
  const [text, setText] = useState<string | null>(null)
  const names = useMemo(() => chat.members.filter((p) => m.mentions.includes(p.id)).map((p) => p.name), [chat.members, m.mentions])
  const pin = useMutation({ mutationFn: () => api(`/api/messages/chats/${group}/messages/${m.id}/pin`, { body: { on: !m.pinned } }), onSuccess: again })
  const resend = useMutation({ mutationFn: () => api(`/api/messages/chats/${group}/messages/${m.id}/again`, { method: 'POST' }), onSuccess: again })
  const wa = chat.kind === 'whatsapp'
  const edit = useMutation({ mutationFn: () => api(`/api/messages/chats/${group}/messages/${m.id}`, { method: 'PATCH', body: { body: text } }), onSuccess: async () => { await again(); setText(null) } })
  useEffect(() => {
    if (!menu) return
    holder.current?.querySelector('[role=menu]')?.scrollIntoView({ block: 'nearest' }) // not under the box one writes in
    const off = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !holder.current?.contains(e.target as Node)) setMenu(false) }
    document.addEventListener('pointerdown', off)
    document.addEventListener('keydown', off)
    return () => { document.removeEventListener('pointerdown', off); document.removeEventListener('keydown', off) }
  }, [menu])
  if (m.note) return <p className="text-center text-xs text-muted-foreground">{m.body}</p>
  const item = (l: string, fn: () => void, bad?: boolean) => <button role="menuitem" onClick={() => { setMenu(false); fn() }} className={cn('block w-full cursor-pointer px-3 py-1.5 text-left text-sm hover:bg-muted', bad && 'text-danger')}>{l}</button>
  return (
    <div className="group flex gap-3">
      <Avatar name={m.user.name} client={m.user.client && (wa ? 'wa' : true)} />
      <div className="min-w-0 flex-1">
        <div className="flex items-baseline gap-2">
          <span className="truncate text-sm font-semibold">{m.mine ? 'You' : m.user.name}</span>
          <span className="shrink-0 text-xs text-muted-foreground">{m.user.client ? (wa ? '' : `${chat.client}, client, `) : !m.mine && m.user.designation ? `${m.user.designation}, ` : ''}{time(m.at)}{m.edited && !m.deleted && ', corrected'}{m.tick && <> <Ticks tick={m.tick} /></>}</span>
          {m.pinned && <Pin aria-label="Pinned" className="h-3 w-3 shrink-0 self-center text-primary" />}
        </div>
        {m.reply && <button onClick={() => onJump(m.reply!.id)} className="my-1 block max-w-[min(36rem,100%)] cursor-pointer truncate border-l-3 border-primary/30 pl-2.5 text-left text-[13px] text-muted-foreground hover:text-foreground">{m.reply.by}: {m.reply.text}</button>}
        {m.deleted ? <p className="text-sm italic text-muted-foreground">Message deleted</p> : text !== null ? (
          <form className="mt-1 max-w-2xl space-y-2" onSubmit={(e) => { e.preventDefault(); edit.mutate() }}>
            <textarea aria-label="Correct the message" autoFocus rows={3} className="w-full rounded-md border border-border p-2 text-sm outline-none focus:border-primary" value={text} onChange={(e) => setText(e.target.value)} />
            {edit.error && <p role="alert" className="text-sm text-danger">{edit.error.message}</p>}
            <div className="flex gap-2"><Button size="sm" disabled={!text.trim() || edit.isPending}>Save</Button><Button size="sm" type="button" variant="outline" onClick={() => setText(null)}>Cancel</Button></div>
          </form>
        ) : m.body && <Body text={m.body} names={names} />}
        {m.was !== null && <p className="mt-0.5 max-w-2xl text-xs text-muted-foreground [overflow-wrap:anywhere]">{m.deleted ? 'It said' : 'Before'}: {m.was || 'a file only'}</p>}
        {m.files.length > 0 && <div className="mt-1.5 space-y-1.5">{m.files.map((f) => <FileCard key={f.id} f={f} onSave={onSave && f.saved_to.length < (m.user.client ? 4 : 3) ? () => onSave(f) : undefined} />)}</div>}
        {m.wa_note && <p className={cn('mt-0.5 text-xs [overflow-wrap:anywhere]', m.tick === 'failed' ? 'text-danger' : 'text-muted-foreground')}>{m.tick === 'failed' && 'Not sent. '}{m.wa_note}{m.tick === 'failed' && m.mine && <> <button className="cursor-pointer font-medium underline" disabled={resend.isPending} onClick={() => resend.mutate()}>Send again</button></>}</p>}
        {resend.error && <p role="alert" className="text-xs text-danger">{resend.error.message}</p>}
        {pin.error && <p role="alert" className="text-xs text-danger">{pin.error.message}</p>}
      </div>
      {canWrite && !m.deleted && (
        <div ref={holder} className="relative flex h-8 shrink-0 gap-0.5">
          <Button size="icon" variant="ghost" aria-label="Reply" title="Reply" className="hidden text-muted-foreground opacity-0 focus-visible:opacity-100 group-hover:opacity-100 sm:inline-flex" onClick={onReply}><Reply className="h-4 w-4" /></Button>
          <Button size="icon" variant="ghost" aria-label="More" aria-haspopup="menu" aria-expanded={menu} className="text-muted-foreground opacity-60 hover:opacity-100" onClick={() => setMenu(!menu)}><MoreHorizontal className="h-4 w-4" /></Button>
          {menu && <div role="menu" className="absolute right-0 top-8 z-10 w-40 rounded-md border border-border bg-card py-1 shadow-lg">{item('Reply', onReply)}{item(m.pinned ? 'Unpin' : 'Pin', () => pin.mutate())}{m.can_edit && item('Correct', () => setText(m.body))}{m.mine && !wa && item('Delete', onDelete, true)}</div>}
        </div>
      )}
    </div>
  )
}

function Composer({ chat, draft, setDraft, onPickFiles, onSent }: { chat: ChatDetail; draft: Draft; setDraft: React.Dispatch<React.SetStateAction<Draft>>; onPickFiles: () => void; onSent: () => void }) {
  const { me } = useAuth()
  const shared = chat.kind === 'shared'
  const wa = chat.kind === 'whatsapp'
  const box = useRef<HTMLTextAreaElement>(null)
  const pick = useRef<HTMLInputElement>(null)
  const [who, setWho] = useState<{ from: number; q: string; i: number } | null>(null)
  const [over, setOver] = useState(false)
  const people = who ? chat.members.filter((p) => p.id !== me?.user.id && p.name.toLowerCase().includes(who.q.toLowerCase())).slice(0, 6) : []
  const add = (fs: Iterable<File>) => { const a = [...fs]; if (a.length) setDraft((d) => ({ ...d, files: [...d.files, ...a] })) }
  const send = useMutation({
    mutationFn: async () => {
      const f = new FormData()
      f.append('body', draft.text)
      if (draft.reply) f.append('reply_to', String(draft.reply.id))
      if (!wa) for (const p of chat.members) if (draft.text.includes(`@${p.name}`)) f.append('mentions', String(p.id))
      for (const d of draft.docs) f.append('doc_ids', String(d.id))
      for (const x of draft.files) f.append('files', await shrink(x))
      return api(`/api/messages/chats/${chat.id}/messages`, { form: f })
    },
    onSuccess: () => { setDraft(EMPTY); onSent(); box.current?.focus() },
  })
  const ready = (draft.text.trim() || draft.files.length || draft.docs.length) && !send.isPending
  useLayoutEffect(() => { const t = box.current; if (t) { t.style.height = 'auto'; t.style.height = `${Math.min(t.scrollHeight, 180)}px` } }, [draft.text])
  const look = (t: HTMLTextAreaElement) => { if (wa) return; const m = /(?:^|\s)@([\p{L}\d.]*)$/u.exec(t.value.slice(0, t.selectionStart)); setWho(m ? { from: t.selectionStart - m[1].length - 1, q: m[1], i: 0 } : null) }
  const name = (p: PersonT) => {
    const t = box.current!, end = t.selectionStart, head = draft.text.slice(0, who!.from) + `@${p.name} `
    setDraft({ ...draft, text: head + draft.text.slice(end) })
    setWho(null)
    requestAnimationFrame(() => { t.focus(); t.setSelectionRange(head.length, head.length) })
  }
  const key = (e: React.KeyboardEvent) => {
    if (e.nativeEvent.isComposing) return
    if (who && people.length) {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setWho({ ...who, i: (who.i + (e.key === 'ArrowDown' ? 1 : people.length - 1)) % people.length }); return }
      if (e.key === 'Enter' || e.key === 'Tab') { e.preventDefault(); name(people[Math.min(who.i, people.length - 1)]); return }
      if (e.key === 'Escape') { setWho(null); return }
    }
    if (e.key === 'Enter' && !e.shiftKey && matchMedia('(pointer: fine)').matches) { e.preventDefault(); if (ready) send.mutate() }
  }
  const chip = (k: string, l: string, n: number, off: () => void) => <span key={k} className="inline-flex max-w-64 items-center gap-1.5 rounded-md bg-muted py-1 pl-2 pr-1 text-xs"><FileText className="h-3.5 w-3.5 shrink-0" /><span className="truncate">{l}</span><span className="shrink-0 text-muted-foreground">{size(n)}</span><button type="button" aria-label={`Remove ${l}`} onClick={off} className="cursor-pointer rounded p-0.5 hover:bg-border"><X className="h-3.5 w-3.5" /></button></span>
  return (
    <form className="relative px-3 pb-3 md:px-5 md:pb-4" onSubmit={(e) => { e.preventDefault(); if (ready) send.mutate() }}
      onDragOver={(e) => { e.preventDefault(); setOver(true) }} onDragLeave={() => setOver(false)} onDrop={(e) => { e.preventDefault(); setOver(false); add(e.dataTransfer.files) }}>
      {who && people.length > 0 && (
        <ul role="listbox" aria-label="People" className="absolute bottom-full left-5 z-10 mb-1 w-64 rounded-md border border-border bg-card py-1 shadow-lg">
          {people.map((p, i) => <li key={p.id} role="option" aria-selected={i === who.i}><button type="button" onMouseDown={(e) => { e.preventDefault(); name(p) }} className={cn('w-full cursor-pointer px-3 py-1.5 text-left text-sm', i === who.i && 'bg-muted')}>{p.name} <span className="text-muted-foreground">{p.designation}</span></button></li>)}
        </ul>
      )}
      {send.error && <p role="alert" className="mb-2 text-sm text-danger">{send.error.message}</p>}
      <div className={cn('rounded-lg border border-border focus-within:border-primary', shared && 'border-2 border-violet focus-within:border-violet', wa && 'border-2 border-wa focus-within:border-wa', over && 'border-primary bg-primary/5')}>
        {draft.reply && <div className="flex items-center gap-2 border-b border-border px-3 py-1.5 text-[13px] text-muted-foreground"><Reply className="h-3.5 w-3.5 shrink-0" /><span className="min-w-0 flex-1 truncate">{draft.reply.mine ? 'You' : draft.reply.user.name}: {draft.reply.body || 'File'}</span><button type="button" aria-label="Don't reply to this message" className="cursor-pointer" onClick={() => setDraft({ ...draft, reply: null })}><X className="h-4 w-4" /></button></div>}
        {(draft.files.length > 0 || draft.docs.length > 0) && (
          <div className="flex flex-wrap gap-1.5 px-3 pt-2">
            {draft.files.map((f, i) => chip(`f${i}`, f.name, f.size, () => setDraft({ ...draft, files: draft.files.filter((_, j) => j !== i) })))}
            {draft.docs.map((d) => chip(`d${d.id}`, d.filename, d.size, () => setDraft({ ...draft, docs: draft.docs.filter((x) => x.id !== d.id) })))}
          </div>
        )}
        <div className="flex items-end gap-1 p-1.5">
          <input ref={pick} type="file" multiple hidden accept=".pdf,.png,.jpg,.jpeg,.heic,.xlsx,.xls,.docx,.doc,.csv,.txt" onChange={(e) => { add(e.target.files ?? []); e.target.value = '' }} />
          <Button type="button" size="icon" variant="ghost" aria-label="Add a file" title="Add a file from this computer" onClick={() => pick.current?.click()}><Paperclip className="h-4 w-4" /></Button>
          {chat.client_id && <Button type="button" size="icon" variant="ghost" aria-label="Add from the client's files" title="Add from the client's files" onClick={onPickFiles}><FolderOpen className="h-4 w-4" /></Button>}
          <textarea ref={box} id="chat-box" rows={1} aria-label="Message" placeholder={chat.kind === 'direct' ? `Write to ${chat.name}` : wa ? `Write to ${chat.name.split(' ')[0]}'s WhatsApp` : shared ? 'Write to the client and your team' : 'Write, @ for a person'} className="min-h-8 flex-1 resize-none bg-transparent px-1.5 py-1.5 text-sm outline-none" value={draft.text}
            onChange={(e) => { setDraft({ ...draft, text: e.target.value }); look(e.target) }} onClick={(e) => look(e.currentTarget)} onBlur={() => setWho(null)} onKeyDown={key}
            onPaste={(e) => { if (e.clipboardData.files.length) { e.preventDefault(); add(e.clipboardData.files) } }} />
          <Button className={cn('h-8 px-3', shared && 'bg-violet', wa && 'bg-wa')} disabled={!ready}><Send className="h-4 w-4" /> {send.isPending ? 'Sending' : 'Send'}</Button>
        </div>
      </div>
    </form>
  )
}

function InfoPane({ chat, meId, onJump, onClient, onAdd, onRename, onRemove }: { chat: ChatDetail; meId?: number; onJump: (id: number) => void; onClient: () => void; onAdd: () => void; onRename: () => void; onRemove: (p: PersonT) => void }) {
  const [all, setAll] = useState(false)
  const files = all ? chat.files : chat.files.slice(0, 8)
  const wa = chat.kind === 'whatsapp'
  const group = chat.kind !== 'direct' && !wa
  const shared = chat.kind === 'shared' || wa
  return (
    <div className="space-y-5 text-sm">
      <div>
        <div className="mb-2 flex items-center justify-between"><h3 className="font-semibold">{wa ? 'On WhatsApp' : shared ? 'From the client' : 'People'}</h3>{chat.manages && <Button size="sm" variant="ghost" className="text-primary" onClick={onAdd}><UserPlus className="h-3.5 w-3.5" /> Add</Button>}</div>
        <ul className="space-y-2.5">
          {chat.members.map((p, i) => (
            <li key={p.id} className="group flex flex-wrap items-center gap-2.5">
              {shared && !p.client && (i === 0 || chat.members[i - 1].client) && <h3 className="w-full border-t border-border pt-4 font-semibold">{wa ? 'Staff who see this chat' : 'From your firm'}</h3>}
              <Avatar name={p.name} client={p.client && (wa ? 'wa' : true)} small />
              <div className="min-w-0 flex-1"><div className="truncate font-medium">{p.name}{p.id === meId && ' (you)'}</div><div className="truncate text-xs text-muted-foreground">{p.off ? (p.client ? 'No login now' : 'No access now') : [p.designation, p.partner && 'reporting partner', p.waiting && 'has not signed in yet'].filter(Boolean).join(', ') || 'Staff'}</div></div>
              {group && chat.manages && p.id !== meId && <Button size="icon" variant="ghost" aria-label={`Remove ${p.name}`} title="Remove" className="text-muted-foreground" onClick={() => onRemove(p)}><X className="h-3.5 w-3.5" /></Button>}
            </li>
          ))}
        </ul>
        {wa && chat.client_id && <Button size="sm" variant="outline" className="mt-3" onClick={onClient}>Change client</Button>}
        {group && <div className="mt-3 flex gap-2">{chat.manages && <Button size="sm" variant="outline" onClick={onRename}>Rename</Button>}{chat.joined && <Button size="sm" variant="outline" onClick={() => { const p = chat.members.find((x) => x.id === meId); if (p) onRemove(p) }}>Leave group</Button>}</div>}
      </div>
      {chat.pins.length > 0 && <div className="border-t border-border pt-4"><h3 className="mb-2 font-semibold">Pinned</h3><ul className="space-y-2">{chat.pins.map((p) => <li key={p.id}><button className="flex w-full cursor-pointer gap-2 text-left hover:text-primary" onClick={() => onJump(p.id)}><Pin className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="min-w-0"><span className="line-clamp-2 [overflow-wrap:anywhere]">{p.text}</span><span className="text-xs text-muted-foreground">{p.by}, {when(p.at)}</span></span></button></li>)}</ul></div>}
      <div className="border-t border-border pt-4">
        <h3 className="mb-2 font-semibold">Files</h3>
        {files.length === 0 && <p className="text-muted-foreground">Files sent here will be listed here.</p>}
        <ul className="space-y-2">{files.map((f) => <li key={f.id}><button className="flex w-full cursor-pointer gap-2 text-left hover:text-primary" onClick={() => onJump(f.message_id)}><FileText className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" /><span className="min-w-0"><span className="block truncate" title={f.filename}>{f.filename}</span><span className="text-xs text-muted-foreground">{f.by}, {when(f.at)}</span></span></button></li>)}</ul>
        {chat.files.length > files.length && <Button size="sm" variant="ghost" className="mt-1 text-primary" onClick={() => setAll(true)}>Show all {chat.files.length}</Button>}
      </div>
    </div>
  )
}

const SINCE: [string, string][] = [['', 'Any time'], ['7', 'Last 7 days'], ['30', 'Last 30 days'], ['90', 'Last 3 months'], ['365', 'Last 12 months']]

function SearchPane({ q, group, chats, onQ, onGroup, onOpen, onClose }: { q: string; group: number | null; chats: ChatRow[]; onQ: (q: string) => void; onGroup: (g: number | null) => void; onOpen: (id: number, msg: number) => void; onClose: () => void }) {
  const { me } = useAuth()
  const [text, setText] = useState(q)
  const [f, setF] = useState({ client: '', person: '', days: '', only: '' })
  const { data: people = [] } = useQuery<PersonT[]>({ queryKey: ['chat-people', ''], queryFn: () => api('/api/messages/people') })
  useEffect(() => { const t = setTimeout(() => { if (text !== q) onQ(text) }, 300); return () => clearTimeout(t) }, [text]) // eslint-disable-line
  const p = new URLSearchParams({ q })
  if (group) p.set('group_id', String(group))
  if (f.client) p.set('client_id', f.client)
  if (f.person) p.set('user_id', f.person)
  if (f.only) p.set('only', f.only)
  if (f.days) p.set('since', new Date(new Date().setHours(0, 0, 0, 0) - Number(f.days) * 864e5).toISOString())
  const asked = !!q.trim() || !!f.client || !!f.person
  const { data, error, isFetching } = useQuery<{ hits: Hit[]; more: boolean }>({ queryKey: ['chat-search', p.toString()], queryFn: () => api(`/api/messages/search?${p}`), enabled: asked, placeholderData: keepPreviousData })
  const words = q.trim().split(/\s+/).filter(Boolean)
  const mark = (s: string): ReactNode => {
    if (!words.length) return s
    const re = new RegExp(`(${words.map((w) => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'gi')
    return s.split(re).map((x, i) => (i % 2 ? <mark key={i} className="rounded-sm bg-warning/40 px-0.5 text-inherit">{x}</mark> : x))
  }
  const sel = (l: string, k: keyof typeof f, opts: [string, string][]) => <Select aria-label={l} className="h-8 w-auto max-w-44 text-[13px]" value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })}>{opts.map(([v, t]) => <option key={v} value={v}>{t}</option>)}</Select>
  const here = chats.find((c) => c.id === group)
  return (
    <section aria-label="Search" className="flex min-w-0 flex-1 flex-col">
      <div className="space-y-3 border-b border-border p-4 md:px-6">
        <div className="flex items-center gap-2">
          <div className="relative flex-1"><Search className="absolute left-3 top-3 h-4 w-4 text-muted-foreground" /><Input autoFocus aria-label="Search messages and files" placeholder="Words in a message, or a file's name" className="h-10 pl-9 text-base" value={text} onChange={(e) => setText(e.target.value)} /></div>
          <Button variant="ghost" size="icon" aria-label="Close search" onClick={onClose}><X className="h-4 w-4" /></Button>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {sel('Show', 'only', [['', 'Messages and files'], ['files', 'Files only']])}
          {!group && sel('Client', 'client', [['', 'Any client'], ...(me?.clients ?? []).map((c): [string, string] => [String(c.id), c.name])])}
          {sel('Person', 'person', [['', 'Any person'], ...people.map((x): [string, string] => [String(x.id), x.name])])}
          {sel('When', 'days', SINCE)}
          {group && <span className="inline-flex items-center gap-1 rounded-md bg-primary/10 py-1 pl-2.5 pr-1 text-[13px] text-primary">Only in {here?.name ?? 'this chat'} <button aria-label="Search all conversations" className="cursor-pointer p-0.5" onClick={() => onGroup(null)}><X className="h-3.5 w-3.5" /></button></span>}
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto px-4 md:px-6" aria-live="polite">
        {!!error && <p role="alert" className="py-4 text-sm text-danger">{(error as Error).message}</p>}
        {!asked && <p className="py-6 text-sm text-muted-foreground">Type a word, or choose a client or a person. You will find only what is in your own conversations.</p>}
        {asked && data?.hits.length === 0 && !isFetching && <p className="py-6 text-sm text-muted-foreground">Nothing found. Try fewer words, or a different time.</p>}
        {asked && <ul className="divide-y divide-border">
          {data?.hits.map((h) => (
            <li key={h.id} className="py-3.5">
              <button className="block w-full cursor-pointer text-left" onClick={() => onOpen(h.group_id, h.id)}>
                <span className="flex flex-wrap items-center gap-x-2 text-sm"><span className="font-semibold">{h.group}</span><KindTag kind={h.kind} client={h.client} /><span className="ml-auto text-xs text-muted-foreground">{dayName(h.at)}, {time(h.at)}</span></span>
                {h.text && <span className="mt-1 line-clamp-3 text-sm [overflow-wrap:anywhere]">{mark(h.text)}</span>}
                <span className="mt-0.5 block text-xs text-muted-foreground">{[h.by.name, h.by.designation].filter(Boolean).join(', ')}</span>
              </button>
              {h.files.length > 0 && <div className="mt-2 space-y-1.5">{h.files.map((x) => <FileCard key={x.id} f={x} mark={mark} />)}</div>}
            </li>
          ))}
        </ul>}
        {data?.more && asked && <p className="py-3 text-sm text-muted-foreground">Only the latest 50 are shown. Add a word to narrow it.</p>}
      </div>
    </section>
  )
}
