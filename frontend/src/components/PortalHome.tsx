import { CalendarCheck, Check, ChevronDown, ChevronLeft, ChevronRight, Download, ExternalLink, FileText, House, IdCard, Landmark, ListTodo, MessagesSquare, Pause, Play, Share2, ShieldCheck, Trash2, Upload } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState, type CSSProperties, type ReactNode } from 'react'
import { FoldersPage, type FolderActions, type PFolder } from '@/components/PortalFolders'
import { NoMessages, PortalMessages, type PChat } from '@/components/PortalMessages'
import { RegCard, RegistrationPage, type RegActions } from '@/components/PortalRegistration'
import { TasksPage, type PTask, type TaskActions, type TFile } from '@/components/PortalTasks'
import { ShareDoc, type ShareActions } from '@/components/ShareDoc'
import { Badge } from '@/components/ui/badge'
import { api } from '@/lib/api'
import { FirmLogos, SisterLogo, type Sister } from '@/components/FirmLogos'
import type { PRegRow } from '@/lib/registration'
import { cn, fmtDate } from '@/lib/utils'

export type PDoc = { id: number; request_id: number | null; category: string | null; title: string; filename: string; size: number; expires_on: string | null; admin_only: boolean; from_client: boolean; status: 'sent' | 'received' | 'again'; reply: string | null; cleared: boolean; shared_until?: string | null; created_at: string }
export type PRequest = { id: number; title: string; note: string | null; period: string | null; due_on: string | null; admin_only: boolean; status: 'open' | 'received' | 'accepted'; reply: string | null; overdue: boolean; folder_id: number | null; file_count: number; files: PDoc[] }
export type PBanner = { id: number; title: string; text: string | null; link_url: string | null; has_image: boolean; /** width over height */ shape: number | null }
export type Stage = 'done' | 'review' | 'you' | 'sent' | 'progress' | 'new'
export type PItem = { id: number; name: string; period: string; due_on: string; stage: Stage; completed_on: string | null; ack_number: string | null; reason: string | null; ask: string | null; request_id: number | null }
export type PFirm = { name: string; logo_url: string | null; sister?: Sister }
export type PHome = { client: { id: number; name: string }; level: 'admin' | 'staff'; banners: PBanner[]; compliance: PItem[]; tasks_on: boolean; tasks: PTask[]; requests: PRequest[]; folders: PFolder[]; folder: PDoc[]; /** GST registrations, for the company's admin */ registrations?: PRegRow[] }

// Not .heic: without it an iPhone hands its photos over as JPG, which Bills can read. A .heic that is dropped in is still taken.
export const ACCEPT = '.pdf,.png,.jpg,.jpeg,.xlsx,.xls,.docx,.doc,.csv,.txt'
export const monthName = (p: string) => new Date(p + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })

export function sizeText(n: number) {
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`
}

export function Expiry({ on }: { on: string | null }) {
  const [now] = useState(Date.now)
  if (!on) return null
  const days = Math.ceil((new Date(on + 'T23:59:59').getTime() - now) / 86400000)
  if (days <= 0) return <Badge tone="low">Expired {fmtDate(on)}</Badge>
  return <Badge tone={days <= 30 ? 'medium' : 'neutral'}>Valid till {fmtDate(on)}</Badge>
}

export function RequestStatus({ r }: { r: PRequest }) {
  if (r.status === 'accepted') return <Badge tone="high">Done</Badge>
  if (r.status === 'received') return <Badge tone="info">Sent, being checked</Badge>
  return r.overdue ? <Badge tone="low">Overdue</Badge> : <Badge tone="medium">Needed</Badge>
}

/** Pictures need the sign-in, so they are fetched rather than linked. */
export function AuthImage({ path, alt, className }: { path: string; alt: string; className?: string }) {
  const { data } = useQuery<Blob>({ queryKey: ['image', path], queryFn: () => api(path), staleTime: Infinity, retry: false })
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    if (!data) return
    const u = URL.createObjectURL(data)
    setUrl(u)
    return () => URL.revokeObjectURL(u)
  }, [data])
  return url ? <img src={url} alt={alt} className={className} /> : null
}

export const BTN = 'inline-flex min-h-11 cursor-pointer items-center justify-center gap-2 whitespace-nowrap rounded-xl px-4 text-[15px] font-semibold transition-colors focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-[#a57efd] disabled:pointer-events-none disabled:opacity-50'
export const FOCUS = 'cursor-pointer focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-[#a57efd]'
const isoToday = () => new Date().toLocaleDateString('en-CA')
export const dayMonth = (d: string) => new Date(d + 'T00:00:00').toLocaleDateString('en-IN', { day: 'numeric', month: 'short' })
const longMonth = (m: string) => new Date(m + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long' })
export const sentences = (parts: (string | null | false | undefined)[]) => parts.filter(Boolean).map((x) => String(x).trim().replace(/[.\s]+$/, '')).join('. ')
export const plural = (n: number, one: string, many = one + 's') => `${n} ${n === 1 ? one : many}`

const STAGE: Record<Stage, { label: string; tag: string; step: number }> = {
  done: { label: 'Completed', tag: 'bg-leaf-soft text-leaf', step: 3 },
  review: { label: 'Under review', tag: 'bg-[#ece6f9] text-violet-dark', step: 2 },
  progress: { label: 'In progress', tag: 'bg-[#ece6f9] text-violet-dark', step: 1 },
  sent: { label: 'Files received', tag: 'bg-[#ece6f9] text-violet-dark', step: 1 },
  you: { label: 'Waiting for you', tag: 'bg-saffron text-saffron-ink', step: 1 },
  new: { label: 'Not started', tag: 'bg-[#efedf4] text-[#544c69]', step: 0 },
}

export function Tag({ stage, children }: { stage: Stage; children?: ReactNode }) {
  return <span className={cn('inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-3 py-1 text-[13px] font-semibold', STAGE[stage].tag)}>{stage === 'done' && <Check className="h-3.5 w-3.5" strokeWidth={3} />}{children ?? STAGE[stage].label}</span>
}
export const STEPS = ['Not started', 'In progress', 'Under review', 'Completed']
export function Steps({ names, step }: { names: string[]; step: number }) {
  return (
    <ol aria-label="Progress" className="grid text-[13px] @2xl:text-[13.5px]" style={{ gridTemplateColumns: `repeat(${names.length}, minmax(0, 1fr))` }}>
      {names.map((s, k) => (
        <li key={s} aria-current={k === step ? 'step' : undefined} className={cn('relative pr-1.5 pt-6', k === step ? 'font-semibold text-ink' : 'text-dim')}>
          {k < names.length - 1 && <i aria-hidden className={cn('absolute inset-x-0 top-2.5 h-[3px]', k < step ? 'bg-violet' : 'bg-[#ddd6ec]')} />}
          <i aria-hidden className={cn('absolute left-0 top-1 h-3.5 w-3.5 rounded-full', k < step ? 'bg-violet' : k === step ? 'border-4 border-violet bg-white' : 'bg-[#ddd6ec]')} />
          {s}
        </li>
      ))}
    </ol>
  )
}
export const Tick = () => <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-leaf-soft text-leaf"><Check className="h-4.5 w-4.5" strokeWidth={2.6} /></span>
export const H2 = ({ children, note }: { children: ReactNode; note?: ReactNode }) => <div className="mb-2 flex min-h-11 items-center gap-3"><h2 className="text-lg font-semibold tracking-tight">{children}</h2>{note}</div>

/** One of several at a time, moving on by itself unless the reader stops it or is on it. */
function useRotation(n: number) {
  const [i, setI] = useState(0)
  const [paused, setPaused] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [hold, setHold] = useState(false)
  const at = i % n
  useEffect(() => {
    if (n < 2 || paused || hold) return
    const t = setTimeout(() => setI(at + 1), 6000)
    return () => clearTimeout(t)
  }, [n, at, paused, hold])
  return { at, go: (k: number) => setI((k + n) % n), paused, setPaused, setHold, on: { onMouseEnter: () => setHold(true), onMouseLeave: () => setHold(false), onFocus: () => setHold(true), onBlur: () => setHold(false) } }
}

function Turn({ r, n, what }: { r: ReturnType<typeof useRotation>; n: number; what: string }) {
  const round = cn('grid h-8 w-9 place-items-center rounded-full text-violet hover:bg-tint', FOCUS)
  return (
    <div className="mt-1 flex items-center justify-center">
      <button className={round} aria-label={`Previous ${what}`} onClick={() => r.go(r.at - 1)}><ChevronLeft className="h-4.5 w-4.5" /></button>
      {Array.from({ length: n }, (_, k) => (
        <button key={k} className={cn('grid h-8 w-6 place-items-center rounded-lg', FOCUS)} aria-label={`${what} ${k + 1} of ${n}`} aria-current={k === r.at} onClick={() => r.go(k)}><i className={cn('h-2 rounded-full transition-all', k === r.at ? 'w-5 bg-violet' : 'w-2 bg-[#cdbdf0]')} /></button>
      ))}
      <button className={round} aria-label={`Next ${what}`} onClick={() => r.go(r.at + 1)}><ChevronRight className="h-4.5 w-4.5" /></button>
      <button className={round} aria-label={r.paused ? `Play ${what}s` : `Pause ${what}s`} onClick={() => r.setPaused(!r.paused)}>{r.paused ? <Play className="h-4 w-4" /> : <Pause className="h-4 w-4" />}</button>
    </div>
  )
}

/** The firm's pictures, a slim strip above everything else. Each is shown whole, with nothing written over it: the picture is the message. */
function Pictures({ items, imagePath }: { items: PBanner[]; imagePath: (id: number) => string }) {
  const n = items.length
  const r = useRotation(n)
  const [big, setBig] = useState<PBanner | null>(null)
  const box = useRef<HTMLDialogElement>(null)
  const from = useRef(0)
  useEffect(() => { if (big) box.current?.showModal() }, [big])
  // One frame for all, in the shape most of them have, so the page doesn't jump as they turn. A picture of another shape
  // sits whole on a soft copy of itself.
  const usual = items.map((b) => b.shape ?? 6).sort((x, y) => x - y)[Math.floor(n / 2)]
  const frame = { '--wide': Math.min(Math.max(usual, 5.9), 8), '--slim': Math.min(Math.max(usual, 3.2), 6) } as CSSProperties
  return (
    <section aria-label="Offers and news from your accountant" aria-roledescription="carousel" className="mb-5" {...r.on}>
      <div className="overflow-hidden rounded-2xl" onTouchStart={(e) => { from.current = e.touches[0].clientX }} onTouchEnd={(e) => { const d = e.changedTouches[0].clientX - from.current; if (n > 1 && Math.abs(d) > 45) r.go(r.at + (d < 0 ? 1 : -1)) }}>
        <div className="flex transition-transform duration-700 ease-out motion-reduce:transition-none" style={{ transform: `translateX(-${r.at * 100}%)` }}>
          {items.map((b, k) => {
            const inside = (
              <>
                <AuthImage path={imagePath(b.id)} alt="" className="absolute inset-0 h-full w-full scale-150 object-cover opacity-60 blur-2xl" />
                <AuthImage path={imagePath(b.id)} alt={b.title} className="absolute inset-0 h-full w-full object-contain" />
              </>
            )
            const cls = cn('relative block aspect-[var(--slim)] w-full overflow-hidden rounded-2xl bg-tint @2xl:aspect-[var(--wide)]', FOCUS, 'focus-visible:-outline-offset-4')
            return (
              <div key={b.id} inert={k !== r.at} className="w-full shrink-0" style={frame}>
                {b.link_url ? <a href={b.link_url} target="_blank" rel="noopener noreferrer" className={cls}>{inside}</a>
                  : <button className={cls} aria-label={`${b.title}, see it larger`} onClick={() => setBig(b)}>{inside}</button>}
              </div>
            )
          })}
        </div>
      </div>
      {n > 1 && <Turn r={r} n={n} what="picture" />}
      {big && (
        <dialog ref={box} aria-label={big.title} className="m-auto max-h-[92dvh] max-w-[94vw] overflow-visible bg-transparent p-0 backdrop:bg-black/75" onClose={() => setBig(null)} onClick={() => box.current?.close()}>
          <AuthImage path={imagePath(big.id)} alt={big.title} className="max-h-[86dvh] max-w-[94vw] rounded-xl object-contain" />
          <button autoFocus className={cn(BTN, 'mx-auto mt-3 flex bg-white text-violet')} onClick={() => box.current?.close()}>Close</button>
        </dialog>
      )}
    </section>
  )
}

/** Banners written as text. */
function Notes({ items }: { items: PBanner[] }) {
  const n = items.length
  const r = useRotation(n)
  return (
    <section aria-label="Announcements" aria-roledescription="carousel" {...r.on}>
      <div className="overflow-hidden rounded-2xl">
        <div className="flex transition-transform duration-700 ease-out motion-reduce:transition-none" style={{ transform: `translateX(-${r.at * 100}%)` }}>
          {items.map((b, k) => (
            <div key={b.id} inert={k !== r.at} className="relative min-h-44 w-full shrink-0 bg-[#dff1ec] p-6 text-[#0b3d33]">
              <svg viewBox="0 0 180 130" aria-hidden className="absolute bottom-0 right-0 w-36"><path d="M20 130V84h26v46zM58 130V62h26v68zM96 130V40h26v90zM134 130V16h26v114z" fill="#9fd6c7" /><path d="M46 84v46h-9V84zM84 62v68h-9V62zM122 40v90h-9V40zM160 16v114h-9V16z" fill="#79bfae" /></svg>
              <div className="relative max-w-md">
                <div className="text-xl font-semibold leading-tight">{b.title}</div>
                {b.text && <p className="mt-1.5 text-[15px]">{b.text}</p>}
                {b.link_url && <a href={b.link_url} target="_blank" rel="noopener noreferrer" className={cn(BTN, 'mt-3 w-fit bg-white text-violet hover:bg-tint')}>Know more <ExternalLink className="h-4 w-4" /></a>}
              </div>
            </div>
          ))}
        </div>
      </div>
      {n > 1 && <Turn r={r} n={n} what="announcement" />}
    </section>
  )
}

type Actions = {
  imagePath: (id: number) => string
  onDownload: (d: PDoc) => void
  /** Left out in "View as client": the firm looks, it doesn't act. */
  onSend?: (r: PRequest, files: File[]) => void
  onRemove?: (d: PDoc) => void
  busy?: number | null
  folders: FolderActions
  share?: ShareActions
  tasks?: TaskActions
  registration: RegActions
  /** Left out in "View as client": what is written is for the people in a group, not for everyone who may look at the client. */
  chats?: PChat[]
  onTaskFile: (f: TFile) => void
}
type Page = 'home' | 'messages' | 'registration' | 'compliance' | 'tasks' | 'documents' | 'folder'
export type Props = { data: PHome; firm: PFirm; menu?: ReactNode; notice?: ReactNode; embedded?: boolean } & Actions

export function SendButton({ r, onSend, busy, dark }: { r: PRequest; dark?: boolean } & Pick<Actions, 'onSend' | 'busy'>) {
  const input = useRef<HTMLInputElement>(null)
  const sending = busy === r.id
  return (
    <>
      <input ref={input} type="file" multiple hidden accept={ACCEPT} onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; if (f.length) onSend?.(r, f) }} />
      <button className={cn(BTN, dark ? 'bg-[#2f1d00] text-white hover:bg-black' : r.status === 'open' ? 'bg-violet text-white hover:bg-violet-dark' : 'bg-white text-violet shadow-[inset_0_0_0_1.5px_#cdbdf0] hover:bg-tint', 'w-full @2xl:w-auto')} disabled={!onSend || sending} onClick={() => input.current?.click()}>
        <Upload className="h-4.5 w-4.5" /> {sending ? 'Sending…' : r.files.length ? 'Send more' : 'Send files'}
      </button>
    </>
  )
}

/** What a client sees. The firm's "View as client" shows this same component. It lays itself out by its own width, not the window's. */
export function PortalView(p: Props) {
  const { data, firm, embedded } = p
  const [page, setPage] = useState<Page>('home')
  const todo = data.requests.filter((r) => r.status === 'open')
  const redo = data.folders.filter((f) => f.again && !todo.some((r) => r.folder_id === f.id))
  const [folder, setFolder] = useState<number | null>(null)
  const [chat, setChat] = useState<number | null>(null)
  const [reg, setReg] = useState<number | null>(null)
  const regs = data.registrations ?? []
  const register = (id: number) => { setReg(id); go('registration') }
  const chats = p.chats ?? []
  const unread = chats.reduce((n, c) => n + c.unread, 0)
  const go: Go = (x, f = null) => { setPage(x); setFolder(f); setChat(null); if (!embedded) window.scrollTo(0, 0) }
  const items: { id: Page; label: string; short: string; icon: typeof House; n?: number }[] = [
    { id: 'home', label: 'Home', short: 'Home', icon: House },
    { id: 'messages', label: 'Messages', short: 'Messages', icon: MessagesSquare, n: unread },
    ...(data.compliance.length ? [{ id: 'compliance' as const, label: 'Compliance', short: 'Compliance', icon: CalendarCheck }] : []),
    ...(data.tasks_on || data.tasks.length ? [{ id: 'tasks' as const, label: 'Tasks', short: 'Tasks', icon: ListTodo, n: data.tasks.filter((t) => t.stage === 'you').length }] : []),
    ...(regs.length ? [{ id: 'registration' as const, label: 'GST registration', short: 'GST', icon: IdCard, n: regs.reduce((k, x) => k + x.todo + (x.otp ? 1 : 0), 0) }] : []),
    { id: 'documents', label: 'Documents', short: 'Documents', icon: Upload, n: todo.length + redo.length },
    { id: 'folder', label: 'Master Documents', short: 'Master', icon: Landmark },
  ]
  const bar = items.filter((x) => x.id !== 'registration')
  const at = items.some((x) => x.id === page) ? page : 'home'
  const talking = at === 'messages' && chats.length > 0 // the page is then as tall as the screen, and the conversation scrolls
  const logo = <img src={firm.logo_url || '/brand/sreshta-logo.svg'} alt={firm.name} className="h-10 max-w-36 object-contain" />
  return (
    <div className={cn('@container bg-white text-[15px] text-ink', embedded && 'overflow-hidden rounded-xl border border-border')}>
      <div className={cn('flex', embedded ? 'min-h-[640px]' : 'min-h-dvh')}>
        <aside className={cn('hidden w-62 shrink-0 flex-col bg-plum p-3.5 pt-5 text-white @5xl:flex', !embedded && 'sticky top-0 h-dvh')}>
          <div className="mb-5 grid gap-2.5 [&>div]:grid [&>div]:min-h-16 [&>div]:place-items-center [&>div]:rounded-xl [&>div]:bg-white [&>div]:px-3 [&>div]:py-3">
            <div>{logo}</div>
            {firm.sister && <div><SisterLogo sister={firm.sister} className="h-auto w-44 max-w-full" /></div>}
          </div>
          <nav aria-label="Pages" className="grid gap-1">
            {items.map(({ id, label, icon: Icon, n }) => (
              <button key={id} aria-current={at === id ? 'page' : undefined} onClick={() => go(id)}
                className={cn('flex min-h-11.5 items-center gap-3 rounded-lg px-3.5 font-medium', FOCUS, at === id ? 'bg-white text-plum' : 'text-lilac hover:bg-plum-2')}>
                <Icon className="h-5 w-5" /> {label}
                {!!n && <span className="ml-auto min-w-5.5 rounded-full bg-saffron px-1.5 text-center text-[13px] font-bold leading-5.5 text-saffron-ink">{n}</span>}
              </button>
            ))}
          </nav>
          <div className="mt-auto border-t border-[#4a3192] px-2 pt-4 text-sm"><span className="text-[#c4b5ec]">Your accountant</span><b className="block font-semibold">{firm.name}</b>{firm.sister && <span className="mt-1 block text-[#d9cff5]">{firm.sister.name}</span>}</div>
        </aside>
        <div className={cn('flex min-w-0 flex-1 flex-col', talking && 'h-dvh')}>
          <main className={cn('mx-auto w-full max-w-6xl flex-1 px-4 pt-5 @2xl:px-8 @5xl:pt-7', talking ? 'flex min-h-0 flex-col @5xl:pb-5' : 'pb-10')}>
            <FirmLogos firm={firm} className={cn('mb-4 border-b border-hair pb-4 @5xl:hidden', talking && '[@media(max-height:560px)]:hidden')} />
            <div className={cn('flex items-center gap-3.5', talking ? 'mb-4 [@media(max-height:560px)]:hidden' : 'mb-6')}>
              <div className="min-w-0 flex-1"><b className="block truncate font-semibold">{data.client.name}</b><span className="text-[13.5px] text-dim">{data.level === 'admin' ? 'Admin access' : 'Staff access'}</span></div>
              {p.menu}
            </div>
            {p.notice}
            {at === 'home' && <Home {...p} unread={unread} todo={todo} redo={redo} go={go} onRegistration={register} />}
            {at === 'messages' && !talking && <NoMessages preview={!p.chats} />}
            {talking && <PortalMessages chats={chats} at={chat} onOpen={setChat} />}
            {at === 'compliance' && <Compliance {...p} />}
            {at === 'tasks' && <TasksPage {...p} onRegistration={register} />}
            {at === 'registration' && <RegistrationPage rows={regs} firm={firm.name} act={p.registration} at={reg} onOpen={setReg} />}
            {at === 'documents' && <FoldersPage {...p} todo={todo} at={folder} onOpen={(f) => go('documents', f)} />}
            {at === 'folder' && <FolderPage {...p} />}
            {!talking && <p className="mt-10 flex items-center gap-2 text-[13px] text-dim"><ShieldCheck className="h-4 w-4 shrink-0" /> Your files travel over an encrypted connection, and every sign-in and download is recorded.</p>}
          </main>
          <nav aria-label="Pages" className="sticky bottom-0 z-10 flex border-t border-hair bg-white p-1.5 pb-[calc(6px+env(safe-area-inset-bottom,0px))] @5xl:hidden">
            {/* a registration is opened from the home page there: the bar has room for six */}
            {bar.map(({ id, short, icon: Icon, n }) => (
              <button key={id} aria-current={at === id ? 'page' : undefined} onClick={() => go(id)}
                className={cn('relative grid flex-1 justify-items-center gap-0.5 rounded-xl py-1.5 text-[13px] font-medium', bar.length > 5 && 'text-[9.5px] @[22rem]:text-[11px] @md:text-[13px]', FOCUS, at === id ? 'bg-tint text-violet' : 'text-dim')}>
                <Icon className="h-5 w-5" /> {short}
                {!!n && <span className="absolute left-[calc(50%+6px)] top-0 min-w-5 rounded-full bg-saffron px-1 text-center text-xs font-bold leading-5 text-saffron-ink">{n}</span>}
              </button>
            ))}
          </nav>
        </div>
      </div>
    </div>
  )
}

export const H1 = ({ children, sub }: { children: ReactNode; sub?: ReactNode }) => <div className="mb-5"><h1 className="text-[26px] font-bold leading-tight tracking-tight @2xl:text-3xl">{children}</h1>{sub && <p className="mt-0.5 text-dim">{sub}</p>}</div>

type Go = (p: Page, folder?: number | null) => void

function Home({ data, todo, redo, go, unread, onRegistration, ...a }: Props & { onRegistration: (id: number) => void; unread: number; todo: PRequest[]; redo: PFolder[]; go: Go }) {
  const today = isoToday()
  const month = today.slice(0, 7)
  const due = data.compliance.filter((i) => i.due_on.startsWith(month))
  const you = data.compliance.filter((i) => i.stage === 'you')
  const parts = [
    { n: due.filter((i) => i.stage === 'done').length, bar: 'bg-leaf-bright', label: 'completed' },
    { n: due.filter((i) => ['review', 'progress', 'sent'].includes(i.stage)).length, bar: 'bg-[#a57efd]', label: 'with us' },
    { n: due.filter((i) => i.stage === 'new').length, bar: 'bg-[#6d55b0]', label: 'not started' },
    { n: due.filter((i) => i.stage === 'you').length, bar: 'bg-saffron', label: 'waiting for you' },
  ].filter((x) => x.n)
  const next = data.compliance.filter((i) => i.stage !== 'done').slice(0, 5)
  const pictures = data.banners.filter((b) => b.has_image)
  const notes = data.banners.filter((b) => !b.has_image)
  const hour = new Date().getHours()
  const need = todo[0]
  const again = need ? null : redo[0]
  const waiting = need || again ? null : you[0]
  const task = need || again || waiting ? undefined : data.tasks.find((t) => t.stage === 'you')
  const regs = (data.registrations ?? []).filter((x) => x.stage < 3 || x.todo)
  const n = regs.reduce((k, x) => k + x.todo + (x.otp ? 1 : 0), 0) + (todo.length + redo.length || you.length) + data.tasks.filter((t) => t.stage === 'you').length
  return (
    <>
      {pictures.length > 0 && <Pictures items={pictures} imagePath={a.imagePath} />}
      <H1>Good {hour < 12 ? 'morning' : hour < 17 ? 'afternoon' : 'evening'}. {n ? `${plural(n, 'thing')} ${n === 1 ? 'needs' : 'need'} you.` : 'Nothing is pending from your side.'}</H1>
      {regs.map((x) => <RegCard key={x.id} r={x} onOpen={() => onRegistration(x.id)} />)}
      {unread > 0 && (
        <button className={cn('mb-4 flex min-h-13 w-full items-center gap-3 rounded-2xl bg-tint px-5 py-3 text-left hover:bg-[#e9e1fa]', FOCUS)} onClick={() => go('messages')}>
          <MessagesSquare className="h-5 w-5 shrink-0 text-violet" /><span className="flex-1 font-semibold">{plural(unread, 'new message')}</span><ChevronRight className="h-5 w-5 shrink-0 text-violet" />
        </button>
      )}
      <section className={cn('grid overflow-hidden rounded-2xl', due.length > 0 && '@3xl:grid-cols-[1.25fr_1fr]')}>
        {due.length > 0 && (
          <div className="flex flex-col gap-4.5 bg-plum p-6 text-white @2xl:p-8">
            <div>Compliance due in {longMonth(month)}</div>
            <div className="text-[56px] font-bold leading-none tracking-tighter">{due.length - parts.reduce((s, x) => s + (x.label === 'completed' ? 0 : x.n), 0)} <span className="text-[22px] font-medium tracking-tight text-lilac">of {due.length} completed</span></div>
            <div aria-hidden className="flex gap-1">{parts.map((x) => <i key={x.label} className={cn('h-3 rounded', x.bar)} style={{ flexGrow: x.n }} />)}</div>
            <div className="flex flex-wrap gap-x-5 gap-y-1.5 text-[13.5px] text-[#e3dafa]">{parts.map((x) => <span key={x.label} className="flex items-center gap-2"><i className={cn('h-2.5 w-2.5 rounded-[3px]', x.bar)} />{x.n} {x.label}</span>)}</div>
          </div>
        )}
        {task ? (
          <div className="flex flex-col gap-2.5 bg-saffron p-6 text-[#2f1d00] @2xl:p-7">
            <h2 className="text-[21px] font-bold leading-tight tracking-tight">{task.title} is waiting for you</h2>
            <p>{task.note ?? 'We need something from you to go ahead.'}</p>
            <button className={cn(BTN, 'mt-auto w-fit bg-[#2f1d00] text-white hover:bg-black')} onClick={() => go('tasks')}>Open the task</button>
          </div>
        ) : need || again || waiting ? (
          <div className="flex flex-col gap-2.5 bg-saffron p-6 text-[#2f1d00] @2xl:p-7">
            <h2 className="text-[21px] font-bold leading-tight tracking-tight">{need ? need.title : again ? `Please send ${plural(again.again, 'file')} again` : `${waiting!.name} is waiting for your documents`}</h2>
            <p>{need ? sentences([need.reply && `Please send again: ${need.reply}`, need.note, need.period && monthName(need.period), need.due_on && `Needed by ${dayMonth(need.due_on)}`]) : again ? `In ${again.name}. Open the folder to see what was wrong.` : sentences([waiting!.period, waiting!.reason])}</p>
            <div className="mt-auto flex flex-wrap items-center gap-x-5 gap-y-2 pt-2">
              {need && <SendButton r={need} dark {...a} />}
              {again && <button className={cn(BTN, 'bg-[#2f1d00] text-white hover:bg-black')} onClick={() => go('documents', again.id)}>Open the folder</button>}
              {todo.length + redo.length > 1 && <button className={cn('min-h-11 font-semibold underline underline-offset-4', FOCUS)} onClick={() => go('documents')}>See all {todo.length + redo.length}</button>}
            </div>
          </div>
        ) : (
          <div className="flex items-center gap-4 bg-leaf-soft p-6 @2xl:p-7"><Tick /><div><h2 className="text-[19px] font-bold tracking-tight">{n ? 'Send your bills any time' : 'You are all set'}</h2><p className="text-[#2c5a45]">{n ? 'What we need from you is shown above.' : 'When we need a document, it will show here. You can also send your bills any time.'}</p><button className={cn(BTN, 'mt-3 bg-white text-leaf hover:bg-[#f3fbf6]')} onClick={() => go('documents')}><Upload className="h-4.5 w-4.5" /> Upload documents</button>{data.tasks_on && <button className={cn('ml-4 mt-3 min-h-11 font-semibold text-leaf underline underline-offset-4', FOCUS)} onClick={() => go('tasks')}>Ask for some work</button>}</div></div>
        )}
      </section>
      <div className={cn('mt-8 grid gap-8', next.length > 0 && notes.length > 0 && '@3xl:grid-cols-[1.25fr_1fr]')}>
        {next.length > 0 && (
          <section>
            <H2 note={<button className={cn('ml-auto min-h-11 font-semibold text-violet', FOCUS)} onClick={() => go('compliance')}>See all</button>}>Pending and coming up</H2>
            {next.map((i) => (
              <div key={i.id} className="flex items-center gap-3.5 border-t border-hair py-3.5">
                <div className="w-12.5 shrink-0 rounded-xl bg-tint py-1.5 text-center leading-tight text-plum"><b className="block text-[19px] font-bold">{Number(i.due_on.slice(8))}</b><span className="text-[13px]">{dayMonth(i.due_on).split(' ')[1]}</span></div>
                <div className="min-w-0 flex-1"><b className="font-semibold">{i.name}</b><div className="text-[13.5px] text-dim">{i.period}</div></div>
                <Tag stage={i.stage} />
              </div>
            ))}
          </section>
        )}
        {notes.length > 0 && <section><H2>From your accountant</H2><Notes items={notes} /></section>}
      </div>
    </>
  )
}

const fyOf = (d: string) => Number(d.slice(0, 4)) - (Number(d.slice(5, 7)) < 4 ? 1 : 0)

function Compliance({ data, ...a }: Props) {
  const now = isoToday().slice(0, 7)
  const [month, setMonth] = useState(now)
  const strip = useRef<HTMLDivElement>(null)
  const fy = fyOf(month + '-01')
  const years = [...new Set([...data.compliance.map((i) => fyOf(i.due_on)), fy])].sort()
  const months = [4, 5, 6, 7, 8, 9, 10, 11, 12, 1, 2, 3].map((m) => `${m < 4 ? fy + 1 : fy}-${String(m).padStart(2, '0')}`)
  const of = (m: string) => data.compliance.filter((i) => i.due_on.startsWith(m))
  const open = of(month).filter((i) => i.stage !== 'done')
  const done = of(month).filter((i) => i.stage === 'done')
  const [shown, setShown] = useState<number | null>(() => (open.find((i) => i.stage === 'you') ?? open[0])?.id ?? null)
  useEffect(() => {
    const el = strip.current?.querySelector<HTMLElement>('[aria-pressed=true]')
    if (el && strip.current) strip.current.scrollLeft = el.offsetLeft - strip.current.clientWidth / 2 + el.offsetWidth / 2
  }, [month])
  return (
    <>
      <H1 sub={years.length > 1 ? (
        <span className="flex flex-wrap items-center gap-2">Financial year
          <select aria-label="Financial year" value={fy} onChange={(e) => { const y = Number(e.target.value); setMonth(y === fyOf(now + '-01') ? now : `${y}-04`) }} className={cn('min-h-9 rounded-lg border border-hair bg-white px-2 font-semibold text-ink', FOCUS)}>{years.map((y) => <option key={y} value={y}>{y}-{String((y + 1) % 100).padStart(2, '0')}</option>)}</select>
          by the month each item is due</span>
      ) : `Financial year ${fy}-${String((fy + 1) % 100).padStart(2, '0')}, by the month each item is due`}>Compliance</H1>
      <div ref={strip} className="ma-strip relative -mx-4 mb-7 flex gap-2 overflow-x-auto px-4 py-1 @2xl:-mx-8 @2xl:px-8 @4xl:mx-0 @4xl:grid @4xl:grid-cols-12 @4xl:px-0">
        {months.map((m) => {
          const all = of(m)
          const n = all.filter((i) => i.stage === 'done').length
          const on = m === month
          return (
            <button key={m} aria-pressed={on} disabled={!all.length && m !== now} onClick={() => { setMonth(m); setShown((of(m).find((i) => i.stage === 'you') ?? of(m).find((i) => i.stage !== 'done'))?.id ?? null) }}
              className={cn('w-18.5 shrink-0 rounded-xl px-1 pb-2.5 pt-2 text-center @4xl:w-auto disabled:cursor-default disabled:opacity-45', FOCUS, on ? 'bg-plum text-white' : 'bg-tint enabled:hover:bg-[#e9e1fa]')}>
              <b className="block font-semibold">{dayMonth(m + '-01').split(' ')[1]}</b>
              <span className={cn('text-[13px]', on ? 'text-lilac' : 'text-dim')}>{!all.length ? 'None' : m > now && !n ? `${all.length} due` : `${n} of ${all.length}`}</span>
              <span aria-hidden className={cn('mx-2 mt-1.5 block h-1.5 overflow-hidden rounded-full', on ? 'bg-[#4b3194]' : 'bg-[#dcd2f2]')}><i className={cn('block h-full', on ? 'bg-leaf-bright' : 'bg-[#2fa86f]')} style={{ width: all.length ? `${(n / all.length) * 100}%` : 0 }} /></span>
            </button>
          )
        })}
      </div>
      {!open.length && !done.length && <p className="text-dim">Nothing is due in {longMonth(month)}.</p>}
      {open.length > 0 && <H2 note={<span className="text-dim">{plural(open.length, 'item')}</span>}>{month > now ? 'Coming up' : 'Pending'}</H2>}
      {open.map((i) => {
        const r = data.requests.find((x) => x.id === i.request_id)
        const isOpen = shown === i.id
        const step = STAGE[i.stage].step
        return (
          <article key={i.id} className={cn('mb-3 overflow-hidden rounded-2xl border', i.stage === 'you' ? 'border-saffron ring-1 ring-saffron' : 'border-hair')}>
            <button aria-expanded={isOpen} onClick={() => setShown(isOpen ? null : i.id)} className={cn('grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-4 py-3.5 text-left @3xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_140px_20px] @3xl:px-5', FOCUS)}>
              <span className="col-start-1 row-start-1"><b className="block text-base font-semibold">{i.name}</b><span className="text-[13.5px] text-dim">{i.period}</span></span>
              <span className="col-start-1 row-start-2 text-[13.5px] text-dim @3xl:col-start-2 @3xl:row-start-1">Due {dayMonth(i.due_on)}</span>
              <span className="justify-self-end"><Tag stage={i.stage} /></span>
              <ChevronDown className={cn('h-5 w-5 justify-self-end transition-transform motion-reduce:transition-none', isOpen && 'rotate-180')} />
            </button>
            {isOpen && (
              <div className="grid gap-4.5 px-4 pb-5 pt-1 @3xl:px-5">
                <Steps names={STEPS} step={step} />
                {(i.reason || i.ask) && (
                  <div className={cn('grid gap-3', i.reason && i.ask && '@3xl:grid-cols-2')}>
                    {i.reason && <div className="rounded-xl bg-tint px-4 py-3.5"><b className="mb-0.5 block font-semibold">{i.stage === 'you' ? 'Why it is pending' : 'Where it stands'}</b><span className="whitespace-pre-line">{i.reason}</span></div>}
                    {i.ask && <div className="rounded-xl bg-saffron-soft px-4 py-3.5 text-[#5e3a00]"><b className="mb-0.5 block font-semibold text-ink">{r?.status === 'open' || !r ? 'What we need from you' : 'What you sent'}</b>{i.ask}{r?.reply && <span className="mt-1 block font-medium">Please send again: {r.reply}</span>}{r?.status === 'open' && r.due_on && <span className="block">Needed by {dayMonth(r.due_on)}</span>}</div>}
                  </div>
                )}
                {!i.reason && !i.ask && <p className="text-dim">{i.stage === 'you' ? 'We are waiting for documents. Please ask us if you are not sure which.' : i.stage === 'new' && i.due_on > isoToday() ? 'We will start on this closer to the due date. Nothing is needed from you now.' : 'This is with us. Nothing is needed from you now.'}</p>}
                {r && r.status !== 'accepted' && <div className="space-y-3"><Sent r={r} {...a} /><SendButton r={r} {...a} /></div>}
              </div>
            )}
          </article>
        )
      })}
      {done.length > 0 && (
        <>
          <div className="mt-7"><H2 note={<span className="text-dim">{plural(done.length, 'item')}</span>}>Completed</H2></div>
          <div className="grid gap-x-9 @3xl:grid-cols-2">
            {done.map((i) => (
              <div key={i.id} className="flex items-center gap-3.5 border-t border-hair py-3">
                <Tick />
                <div className="min-w-0 flex-1"><b className="font-semibold">{i.name}</b><div className="break-words text-[13.5px] text-dim">{i.period}{i.ack_number && ` · Ack. ${i.ack_number}`}</div></div>
                {i.completed_on && <span className="text-right text-[13.5px] text-dim">Done {dayMonth(i.completed_on)}</span>}
              </div>
            ))}
          </div>
        </>
      )}
    </>
  )
}

export function Sent({ r, onDownload, onRemove }: { r: PRequest } & Pick<Actions, 'onDownload' | 'onRemove'>) {
  return (
    <>
      {r.files.map((d) => (
        <div key={d.id} className="flex items-center gap-2 text-[13.5px] text-dim">
          <FileText className="h-4 w-4 shrink-0" />
          {d.cleared ? <span className="break-all">{d.filename}</span> : <button className={cn('break-all text-left font-medium text-violet hover:underline', FOCUS)} onClick={() => onDownload(d)}>{d.filename}</button>}
          <span className="whitespace-nowrap">{sizeText(d.size)}, {dayMonth(d.created_at.slice(0, 10))}</span>
          {onRemove && r.status !== 'accepted' && d.status !== 'received' && <button className={cn('grid h-9 w-9 place-items-center rounded-lg hover:bg-tint hover:text-danger', FOCUS)} aria-label={`Remove ${d.filename}`} onClick={() => onRemove(d)}><Trash2 className="h-4 w-4" /></button>}
        </div>
      ))}
      {r.file_count > r.files.length && <p className="text-[13.5px] text-dim">and {plural(r.file_count - r.files.length, 'earlier file')}, in Documents</p>}
    </>
  )
}

function FolderPage({ data, onDownload, share }: Props) {
  const [open, setOpen] = useState<number | null>(null)
  const shared = data.folder.find((d) => d.id === open)
  const [q, setQ] = useState('')
  const [now] = useState(Date.now)
  const docs = data.folder.filter((d) => `${d.title} ${d.category} ${d.filename}`.toLowerCase().includes(q.trim().toLowerCase()))
  return (
    <>
      <H1 sub={data.folder.length ? 'Your certificates and registrations, always at hand' : data.level === 'admin' ? 'Your certificates and registrations will appear here.' : 'No documents are shared with you here yet.'}>Master Documents</H1>
      {data.folder.length > 6 && <input type="search" aria-label="Search Master Documents" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} className={cn('mb-4 h-11 w-full rounded-xl border border-hair px-4 text-base @2xl:max-w-sm', FOCUS)} />}
      <div className="grid grid-cols-2 gap-2.5 @3xl:grid-cols-3 @3xl:gap-3.5 @5xl:grid-cols-4">
        {docs.map((d) => {
          const days = d.expires_on ? Math.ceil((new Date(d.expires_on + 'T23:59:59').getTime() - now) / 86400000) : null
          return (
            <div key={d.id} className="flex flex-col gap-3 rounded-2xl border border-hair p-3.5 @2xl:p-4.5">
              <div aria-hidden className="grid h-13.5 w-11 place-items-end justify-center rounded-md bg-tint pb-2 text-xs font-bold text-violet [clip-path:polygon(0_0,70%_0,100%_24%,100%_100%,0_100%)]">{(d.filename.split('.').pop() ?? '').slice(0, 4).toUpperCase()}</div>
              <div className="flex-1">
                <b className="break-words font-semibold">{d.title}</b>
                <div className="text-[13.5px] text-dim">{d.category ?? 'Other'}</div>
                {days !== null && <div className={cn('text-[13.5px]', days <= 0 ? 'font-semibold text-danger' : days <= 30 ? 'font-semibold text-[#8a5200]' : 'text-dim')}>{days <= 0 ? 'Expired' : 'Valid till'} {fmtDate(d.expires_on)}</div>}
                {d.shared_until && <div className="text-[13.5px] text-violet">Shared till {fmtDate(d.shared_until)}</div>}
              </div>
              <div className="grid gap-2">
              <button className={cn(BTN, 'w-full bg-violet px-2 text-white hover:bg-violet-dark')} aria-label={`Share ${d.title}`} disabled={!share} onClick={() => setOpen(d.id)}><Share2 className="h-4.5 w-4.5" /> Share</button>
              <button className={cn(BTN, 'w-full bg-white px-2 text-violet shadow-[inset_0_0_0_1.5px_#cdbdf0] hover:bg-tint')} aria-label={`Download ${d.title}`} onClick={() => onDownload(d)}><Download className="h-4.5 w-4.5" /> Download</button>
              </div>
            </div>
          )
        })}
      </div>
      {shared && share && <ShareDoc d={shared} company={data.client.name} act={share} onDownload={() => onDownload(shared)} onClose={() => setOpen(null)} />}
      {q && !docs.length && <p className="text-dim">Nothing matches "{q}".</p>}
    </>
  )
}
