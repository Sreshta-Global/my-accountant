import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, CircleHelp, Download, FileText, MessagesSquare, MoreHorizontal, Paperclip, Reply, Send, X } from 'lucide-react'
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { ACCEPT, BTN, FOCUS, H1, sizeText } from '@/components/PortalHome'
import { Ticks } from '@/components/Ticks'
import { api, download } from '@/lib/api'
import { dayName, initials, time, when, type PersonT, type Tick } from '@/lib/messages'
import { shrink } from '@/lib/uploads'
import { cn } from '@/lib/utils'

export type PChat = { id: number; name: string; people: PersonT[]; unread: number; last: { by: string; mine: boolean; text: string; at: string; tick: Tick | null } | null; at: string }
type PMsg = { id: number; note: boolean; user: PersonT; mine: boolean; body: string; reply: { id: number; by: string; text: string } | null; files: { id: number; filename: string; size: number }[]; at: string; edited: boolean; deleted: boolean; tick: Tick | null; can_edit: boolean }
type Page = { messages: PMsg[]; older: number | null; newer: boolean; read_id: number }
type Draft = { text: string; files: File[]; reply: PMsg | null }
const EMPTY: Draft = { text: '', files: [], reply: null }

export const usePortalChats = (company: number) =>
  useQuery<PChat[]>({ queryKey: ['portal-chats', company], queryFn: () => api(`/api/portal/companies/${company}/chats`), refetchInterval: 15_000 })

const Oops = ({ e }: { e: unknown }) => (e ? <p role="alert" className="rounded-xl bg-danger/10 px-4 py-2.5 text-sm text-danger">{(e as Error).message}</p> : null)
const first = (p: PersonT) => p.name

/** Opens on the only conversation, or on the list. On a wide screen the list stays beside the conversation. */
export function PortalMessages({ chats, at, onOpen }: { chats: PChat[]; at: number | null; onOpen: (id: number | null) => void }) {
  const drafts = useRef(new Map<number, Draft>())
  const many = chats.length > 1
  const now = chats.find((c) => c.id === at) ?? (many ? undefined : chats[0])
  return (
    <div className={cn('grid min-h-0 flex-1 grid-cols-[minmax(0,1fr)] grid-rows-[minmax(0,1fr)]', many && '@4xl:grid-cols-[auto_minmax(0,1fr)] @4xl:gap-6')}>
      {many && (
        <section aria-label="Conversations" className={cn('min-h-0 overflow-y-auto @4xl:block @4xl:w-80', now && 'hidden')}>
          <div className="flex items-start justify-between gap-2"><H1>Messages</H1><HowTo /></div>
          <ul>
            {chats.map((c) => (
              <li key={c.id}>
                <button onClick={() => onOpen(c.id)} aria-current={now?.id === c.id ? 'true' : undefined} className={cn('mb-1 flex w-full items-center gap-3 rounded-xl p-3 text-left', FOCUS, now?.id === c.id ? 'bg-tint' : 'hover:bg-tint')}>
                  <span aria-hidden className="grid h-11 w-11 shrink-0 place-items-center rounded-full bg-[#ece6f9] text-violet"><MessagesSquare className="h-5 w-5" /></span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-baseline gap-2"><b className="truncate font-semibold">{c.name}</b>{c.last && <span className="ml-auto shrink-0 text-[13px] text-dim">{when(c.last.at)}</span>}</span>
                    <span className="flex items-center gap-1.5"><Ticks tick={c.last?.tick} /><span className={cn('truncate text-sm', c.unread ? 'font-medium' : 'text-dim')}>{c.last ? `${c.last.mine ? 'You' : c.last.by.split(' ')[0]}: ${c.last.text}` : 'No messages yet'}</span>{c.unread > 0 && <span aria-label={`${c.unread} new`} className="ml-auto min-w-5.5 shrink-0 rounded-full bg-saffron px-1.5 text-center text-[13px] font-bold leading-5.5 text-saffron-ink">{c.unread}</span>}</span>
                  </span>
                  <ChevronRight className="h-4.5 w-4.5 shrink-0 text-dim @4xl:hidden" />
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {now ? <Talk key={now.id} chat={now} drafts={drafts.current} onBack={many ? () => onOpen(null) : undefined} /> : <p className="hidden place-self-center text-dim @4xl:block">Choose a conversation.</p>}
    </div>
  )
}

/** How to use Messages, for the client's people. */
function HowTo({ className }: { className?: string }) {
  const box = useRef<HTMLDialogElement>(null)
  const line = (icon: ReactNode, text: string) => <li className="flex gap-3"><span aria-hidden className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-tint text-violet">{icon}</span><span className="pt-1.5">{text}</span></li>
  const I = 'h-4.5 w-4.5'
  return (
    <>
      <button aria-haspopup="dialog" className={cn('flex min-h-11 shrink-0 items-center gap-1.5 rounded-xl px-2.5 text-sm font-semibold text-violet hover:bg-tint', FOCUS, className)} onClick={() => box.current?.showModal()}><CircleHelp className="h-5 w-5" /> How to use</button>
      <dialog ref={box} aria-label="How to use Messages" className="m-auto max-h-[90dvh] w-[min(32rem,calc(100vw-2rem))] rounded-3xl bg-white p-6 text-[15px] leading-relaxed text-ink backdrop:bg-black/60" onClick={(e) => e.target === e.currentTarget && box.current?.close()}>
        <h2 className="text-[19px] font-bold tracking-tight">How to use Messages</h2>
        <ul className="mt-4 grid gap-3">
          {line(<Send className={I} />, 'Write your question at the bottom and press the round button to send it.')}
          {line(<Paperclip className={I} />, 'Send bills, statements or photos. Up to 10 files in one message.')}
          {line(<Download className={I} />, 'Press a file your accountant sent to download it.')}
          {line(<MoreHorizontal className={I} />, 'Press the three dots beside a message to reply to it. You can correct your own message for 15 minutes, or delete it.')}
          {line(<MessagesSquare className={I} />, 'Press the names at the top to see everyone who can read the conversation.')}
        </ul>
        <h3 className="mt-5 font-semibold">Ticks on your messages</h3>
        <ul className="mt-2 grid gap-1.5">
          {([['sent', 'Sent'], ['delivered', 'Delivered to everyone'], ['read', 'Read by everyone']] as const).map(([t, l]) => <li key={t} className="flex items-center gap-3"><span className="w-9 text-center"><Ticks tick={t} /></span>{l}</li>)}
        </ul>
        <button autoFocus className={cn(BTN, 'mt-6 w-full bg-violet text-white hover:bg-violet-dark')} onClick={() => box.current?.close()}>Close</button>
      </dialog>
    </>
  )
}

/** Before the firm has made a group with this person. */
export function NoMessages({ preview }: { preview: boolean }) {
  return (
    <>
      <H1 sub="Talk to your accountant and send files, all in one place">Messages</H1>
      <div className="rounded-2xl bg-tint p-6 @2xl:p-8">
        <h2 className="text-[19px] font-bold tracking-tight">{preview ? 'Messages are not shown here' : 'No messages yet'}</h2>
        <p className="mt-1 max-w-xl text-dim">{preview ? 'Each person at the client sees the groups they are in, in their own login. Open Messages in your menu to write to the client.' : 'Your accountant starts the conversation. When they write to you, it will show here and you can reply.'}</p>
      </div>
    </>
  )
}

function Talk({ chat, drafts, onBack }: { chat: PChat; drafts: Map<number, Draft>; onBack?: () => void }) {
  const qc = useQueryClient()
  const { id } = chat
  const [start, setStart] = useState<number | null>(null)
  const [draft, setDraft] = useState<Draft>(() => drafts.get(id) ?? EMPTY)
  const [people, setPeople] = useState(false)
  useEffect(() => { drafts.set(id, draft) }, [drafts, id, draft])
  const { data: page, error } = useQuery<Page>({ queryKey: ['portal-chat', id, start], queryFn: () => api(`/api/portal/chats/${id}/messages${start ? `?start=${start}` : ''}`), refetchInterval: 4000, placeholderData: keepPreviousData, retry: false })
  const again = () => Promise.all([qc.invalidateQueries({ queryKey: ['portal-chat', id] }), qc.invalidateQueries({ queryKey: ['portal-chats'] })])

  const last = page?.messages.at(-1)?.id
  const readTo = page?.read_id
  useEffect(() => {
    if (!last || readTo === undefined || last <= readTo || page?.newer) return
    const mark = () => { if (!document.hidden) void api(`/api/portal/chats/${id}/read`, { body: { last_id: last } }).then(() => qc.invalidateQueries({ queryKey: ['portal-chats'] })).catch(() => {}) }
    mark()
    document.addEventListener('visibilitychange', mark)
    return () => document.removeEventListener('visibilitychange', mark)
  }, [id, last, readTo, page?.newer, qc])

  // Stays at the bottom while new ones come in, unless the reader has scrolled up; older ones load without a jump.
  const box = useRef<HTMLDivElement>(null)
  const low = useRef(true)
  const grown = useRef<{ first: number; height: number } | null>(null)
  const top = page?.messages[0]?.id
  useLayoutEffect(() => {
    const el = box.current
    if (!el || !page) return
    if (grown.current && top !== grown.current.first) { el.scrollTop += el.scrollHeight - grown.current.height; grown.current = null }
    else if (low.current) el.scrollTop = el.scrollHeight
  }, [page, top])
  const older = () => { if (box.current && page?.older && top) { grown.current = { first: top, height: box.current.scrollHeight }; setStart(page.older) } }
  const names = chat.people.map(first)
  return (
    <section aria-label={chat.name} className="flex min-h-0 min-w-0 flex-col @4xl:rounded-2xl @4xl:border @4xl:border-hair">
      <header className="flex items-start gap-1 border-b border-hair pb-3 @4xl:px-5 @4xl:pt-4">
        {onBack && <button aria-label="All conversations" className={cn('-ml-2 grid h-11 w-10 shrink-0 place-items-center rounded-xl text-violet hover:bg-tint @4xl:hidden', FOCUS)} onClick={onBack}><ChevronLeft className="h-5.5 w-5.5" /></button>}
        <div className="min-w-0 flex-1">
          <h1 className="truncate text-[19px] font-bold tracking-tight">{chat.name}</h1>
          <button aria-expanded={people} className={cn('block max-w-full truncate rounded text-left text-[13.5px] text-dim hover:text-violet', FOCUS)} onClick={() => setPeople(!people)}>{names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names.at(-1)}` : names[0]}</button>
        </div>
        <HowTo className={onBack && 'hidden'} />
      </header>
      {people && (
        <div className="border-b border-hair bg-tint px-4 py-3 text-sm">
          <p className="mb-2 font-semibold">Everyone who can read this</p>
          <ul className="grid gap-1.5 @2xl:grid-cols-2">{chat.people.map((p) => <li key={p.id} className="flex items-center gap-2.5"><span aria-hidden className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-white text-xs font-bold text-violet">{initials(p.name)}</span><span>{p.name}<span className="text-dim">, {p.client ? 'your company' : p.designation ?? 'your accountant'}</span></span></li>)}</ul>
        </div>
      )}
      <div ref={box} onScroll={(e) => { const t = e.currentTarget; low.current = !page?.newer && t.scrollHeight - t.scrollTop - t.clientHeight < 80 }} className="min-h-0 flex-1 overflow-y-auto py-4 @4xl:px-5">
        {error ? <Oops e={error} /> : !page && <p className="text-dim">Loading…</p>}
        {page?.older && <div className="mb-3 text-center"><button className={cn(BTN, 'bg-tint text-violet hover:bg-[#e9e1fa]')} onClick={older}>Show older messages</button></div>}
        <ol className="grid gap-2.5">
          {page?.messages.map((m, i) => (
            <li key={m.id} className="min-w-0">
              {(i === 0 || dayName(page.messages[i - 1].at) !== dayName(m.at)) && <p className="mb-2.5 mt-1 text-center text-[13px] text-dim">{dayName(m.at)}</p>}
              <Bubble m={m} group={id} onReply={() => { setDraft({ ...draft, reply: m }); document.getElementById('portal-chat-box')?.focus() }} again={again} />
            </li>
          ))}
        </ol>
        {page?.newer && <div className="sticky bottom-0 pt-3 text-center"><button className={cn(BTN, 'bg-violet text-white')} onClick={() => { low.current = true; setStart(null) }}>Go to the latest messages</button></div>}
      </div>
      <Write group={id} draft={draft} setDraft={setDraft} onSent={() => { low.current = true; if (page?.newer) setStart(null); void again() }} />
    </section>
  )
}

const LINK = /(https?:\/\/[^\s<>"]+[^\s<>".,;:!?)\]])/g

function Bubble({ m, group, onReply, again }: { m: PMsg; group: number; onReply: () => void; again: () => Promise<unknown> }) {
  const [menu, setMenu] = useState(false)
  const [text, setText] = useState<string | null>(null)
  const [sure, setSure] = useState(false)
  const [err, setErr] = useState<Error | null>(null)
  const holder = useRef<HTMLDivElement>(null)
  const url = `/api/portal/chats/${group}/messages/${m.id}`
  const change = useMutation({ mutationFn: (body: string | null) => (body === null ? api(url, { method: 'DELETE' }) : api(url, { method: 'PATCH', body: { body } })), onSuccess: async () => { await again(); setText(null); setSure(false); setErr(null) }, onError: setErr })
  useEffect(() => {
    if (!menu) return
    holder.current?.querySelector('[role=menu]')?.scrollIntoView({ block: 'nearest' }) // not under the box one writes in
    const off = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !holder.current?.contains(e.target as Node)) setMenu(false) }
    document.addEventListener('pointerdown', off)
    document.addEventListener('keydown', off)
    return () => { document.removeEventListener('pointerdown', off); document.removeEventListener('keydown', off) }
  }, [menu])
  if (m.note) return <p className="text-center text-[13px] text-dim">{m.body}</p>
  const soft = m.mine ? 'text-lilac' : 'text-dim'
  const item = (l: string, fn: () => void, bad?: boolean) => <button role="menuitem" className={cn('block min-h-11 w-full rounded-lg px-3 text-left font-medium hover:bg-tint', FOCUS, bad ? 'text-danger' : 'text-ink')} onClick={() => { setMenu(false); fn() }}>{l}</button>
  return (
    <div className={cn('flex items-start gap-1', m.mine && 'flex-row-reverse')}>
      <div className={cn('min-w-0 max-w-[85%] rounded-2xl px-3.5 py-2.5 @4xl:max-w-[70%]', m.mine ? 'bg-violet text-white' : 'bg-tint')}>
        <p className={cn('text-[13px]', soft)}>{m.mine ? 'You' : [m.user.name, m.user.client ? null : m.user.designation].filter(Boolean).join(', ')}</p>
        {m.reply && <p className={cn('my-1 line-clamp-2 border-l-3 pl-2 text-[13px]', m.mine ? 'border-lilac text-lilac' : 'border-[#cdbdf0] text-dim')}>{m.reply.by}: {m.reply.text}</p>}
        {m.deleted ? <p className={cn('italic', soft)}>Message deleted</p> : text !== null ? (
          <form className="w-72 max-w-full space-y-2 py-1" onSubmit={(e) => { e.preventDefault(); change.mutate(text) }}>
            <textarea aria-label="Correct the message" autoFocus rows={3} className="w-full rounded-lg bg-white p-2 text-ink outline-none" value={text} onChange={(e) => setText(e.target.value)} />
            <div className="flex gap-2"><button className={cn(BTN, 'bg-white text-violet')} disabled={!text.trim() || change.isPending}>Save</button><button type="button" className={cn(BTN, 'text-white')} onClick={() => setText(null)}>Cancel</button></div>
          </form>
        ) : m.body && <p className="whitespace-pre-wrap leading-relaxed [overflow-wrap:anywhere]">{m.body.split(LINK).map((x, i) => (i % 2 ? <a key={i} href={x} target="_blank" rel="noopener noreferrer" className="break-all underline">{x}</a> : x))}</p>}
        {m.files.length > 0 && <div className="mt-1.5 grid gap-1.5">{m.files.map((f) => (
          <button key={f.id} aria-label={`Download ${f.filename}`} className={cn('flex min-h-11 min-w-0 items-center gap-2.5 rounded-xl px-3 text-left', FOCUS, m.mine ? 'bg-white/15 hover:bg-white/25' : 'bg-white hover:bg-[#fbf9ff]')} onClick={() => { setErr(null); download(`/api/portal/chat-files/${f.id}`, f.filename).catch(setErr) }}>
            <FileText className="h-5 w-5 shrink-0" /><span className="min-w-0 flex-1 truncate font-medium">{f.filename}</span><span className={cn('shrink-0 text-[13px]', soft)}>{sizeText(f.size)}</span><Download className="h-4 w-4 shrink-0" />
          </button>
        ))}</div>}
        {sure && <div className="mt-2 rounded-xl bg-white p-3 text-ink"><p className="text-sm">Delete this message for everyone? Your accountant keeps a record of what it said.</p><div className="mt-2 flex gap-2"><button className={cn(BTN, 'bg-danger text-white')} disabled={change.isPending} onClick={() => change.mutate(null)}>Delete</button><button className={cn(BTN, 'text-violet')} onClick={() => setSure(false)}>Keep it</button></div></div>}
        {err && <p role="alert" className="mt-1.5 rounded-lg bg-white px-2 py-1 text-sm text-danger">{err.message}</p>}
        <p className={cn('mt-0.5 text-right text-[13px]', soft)}>{m.edited && !m.deleted && 'corrected, '}{time(m.at)}{m.tick && <> <Ticks tick={m.tick} dark /></>}</p>
      </div>
      {!m.deleted && (
        <div ref={holder} className="relative shrink-0">
          <button aria-label="More" aria-haspopup="menu" aria-expanded={menu} className={cn('grid h-10 w-9 place-items-center rounded-full text-dim hover:bg-tint', FOCUS)} onClick={() => setMenu(!menu)}><MoreHorizontal className="h-4.5 w-4.5" /></button>
          {menu && <div role="menu" className={cn('absolute top-10 z-10 w-36 rounded-xl border border-hair bg-white p-1 shadow-xl', m.mine ? 'left-0' : 'right-0')}>{item('Reply', onReply)}{m.can_edit && m.body && item('Correct', () => setText(m.body))}{m.mine && item('Delete', () => setSure(true), true)}</div>}
        </div>
      )}
    </div>
  )
}

function Write({ group, draft, setDraft, onSent }: { group: number; draft: Draft; setDraft: React.Dispatch<React.SetStateAction<Draft>>; onSent: () => void }) {
  const box = useRef<HTMLTextAreaElement>(null)
  const pick = useRef<HTMLInputElement>(null)
  const send = useMutation({
    mutationFn: async () => {
      const f = new FormData()
      f.append('body', draft.text)
      if (draft.reply) f.append('reply_to', String(draft.reply.id))
      for (const x of draft.files) f.append('files', await shrink(x))
      return api(`/api/portal/chats/${group}/messages`, { form: f })
    },
    onSuccess: () => { setDraft(EMPTY); onSent(); box.current?.focus() },
  })
  const ready = (!!draft.text.trim() || draft.files.length > 0) && !send.isPending
  const add = (fs: Iterable<File>) => { const a = [...fs]; if (a.length) setDraft((d) => ({ ...d, files: [...d.files, ...a] })) }
  useLayoutEffect(() => { const t = box.current; if (t) { t.style.height = 'auto'; t.style.height = `${Math.min(t.scrollHeight, 150)}px` } }, [draft.text])
  return (
    <form className="pb-2 @4xl:px-5 @4xl:pb-4" onSubmit={(e) => { e.preventDefault(); if (ready) send.mutate() }} onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); add(e.dataTransfer.files) }}>
      {send.error && <div className="mb-2"><Oops e={send.error} /></div>}
      <div className="rounded-3xl border-[1.5px] border-[#cdbdf0] bg-white p-1.5 focus-within:border-violet">
        {draft.reply && <div className="mb-1 flex items-center gap-2 px-3 pt-1 text-[13px] text-dim"><Reply className="h-4 w-4 shrink-0" /><span className="min-w-0 flex-1 truncate">{draft.reply.mine ? 'You' : draft.reply.user.name}: {draft.reply.body || 'File'}</span><button type="button" aria-label="Don't reply to this message" className={cn('grid h-8 w-8 place-items-center rounded-full', FOCUS)} onClick={() => setDraft({ ...draft, reply: null })}><X className="h-4 w-4" /></button></div>}
        {draft.files.length > 0 && <div className="flex flex-wrap gap-1.5 px-2 pb-1 pt-1">{draft.files.map((f, i) => <span key={i} className="inline-flex max-w-full items-center gap-1.5 rounded-lg bg-tint pl-2.5 text-[13px]"><span className="truncate">{f.name}</span><button type="button" aria-label={`Remove ${f.name}`} className={cn('grid h-9 w-8 shrink-0 place-items-center rounded-lg', FOCUS)} onClick={() => setDraft({ ...draft, files: draft.files.filter((_, j) => j !== i) })}><X className="h-4 w-4" /></button></span>)}</div>}
        <div className="flex items-end gap-1">
          <input ref={pick} type="file" multiple hidden accept={ACCEPT} onChange={(e) => { add(e.target.files ?? []); e.target.value = '' }} />
          <button type="button" aria-label="Add a file or photo" className={cn('grid h-10 w-10 shrink-0 place-items-center rounded-full text-dim hover:bg-tint', FOCUS)} onClick={() => pick.current?.click()}><Paperclip className="h-5 w-5" /></button>
          <textarea ref={box} id="portal-chat-box" rows={1} aria-label="Message" placeholder="Write a message" className="min-h-10 min-w-0 flex-1 resize-none bg-transparent py-2 text-base leading-6 outline-none placeholder:text-dim" value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })}
            onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && matchMedia('(pointer: fine)').matches) { e.preventDefault(); if (ready) send.mutate() } }}
            onPaste={(e) => { if (e.clipboardData.files.length) { e.preventDefault(); add(e.clipboardData.files) } }} />
          <button aria-label="Send" disabled={!ready} className={cn('grid h-10 w-10 shrink-0 place-items-center rounded-full bg-violet text-white hover:bg-violet-dark disabled:opacity-45', FOCUS)}><Send className="h-4.5 w-4.5" /></button>
        </div>
      </div>
      <span role="status" className="sr-only">{send.isPending ? 'Sending' : ''}</span>
    </form>
  )
}
