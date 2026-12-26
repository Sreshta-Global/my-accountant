import { useQuery } from '@tanstack/react-query'
import { Camera, Check, ChevronLeft, FileText, Folder, FolderInput, FolderPlus, Lock, MoreHorizontal, RotateCcw, Search, Trash2, Upload, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import { useDropzone } from 'react-dropzone'
import { ACCEPT, BTN, FOCUS, H1, H2, SendButton, Sent, Tick, dayMonth, monthName, plural, sentences, sizeText, type PDoc, type PRequest, type Props } from '@/components/PortalHome'
import type { UploadT } from '@/lib/uploads'
import { cn } from '@/lib/utils'

export type PFolder = { id: number; parent_id: number | null; name: string; admin_only: boolean; request_id: number | null; files: number; again: number; sent: number; last_at: string | null }
export type PFile = { id: number; folder_id: number; filename: string; size: number; status: 'sent' | 'received' | 'again'; reply: string | null; cleared: boolean; mine: boolean; via?: string | null; created_at: string }
export type FolderActions = {
  /** Also part of the lists' names, so that View as client keeps admin and staff apart. */
  scope: string
  load: (folder: number) => Promise<PFile[]>
  /** Left out in "View as client". */
  edit?: {
    make: (name: string, parent: number | null) => Promise<number>
    change: (folder: number, body: { name?: string; private?: boolean }) => Promise<unknown>
    drop: (folder: number) => Promise<unknown>
    dropFile: (file: number) => Promise<unknown>
    upload: (folder: number, files: File[], replaces?: number) => void
    fail: (e: Error) => void
  }
}

const LIGHT = 'bg-white text-violet shadow-[inset_0_0_0_1.5px_#cdbdf0] hover:bg-tint'
const under = (all: PFolder[], id: number): PFolder[] => all.filter((f) => f.parent_id === id).flatMap((f) => [f, ...under(all, f.id)])
const dirOf = (f: File) => ((f as File & { path?: string }).webkitRelativePath || (f as File & { path?: string }).path || '').replace(/^[./]+/, '').split('/').slice(0, -1).filter(Boolean)

/** Files into a folder; files that come with their own folders make those first. */
async function put(edit: NonNullable<FolderActions['edit']>, parent: number | null, files: File[]): Promise<number | null> {
  const made = new Map<string, number>()
  const groups = new Map<string, File[]>()
  for (const f of files) groups.set(dirOf(f).join('/'), [...(groups.get(dirOf(f).join('/')) ?? []), f])
  let first: number | null = null
  for (const [dir, list] of groups) {
    let at = parent
    if (dir) {
      let path = ''
      for (const name of dir.split('/')) {
        path += '/' + name
        if (!made.has(path)) made.set(path, await edit.make(name, at))
        at = made.get(path)!
      }
      first ??= made.get('/' + dir.split('/')[0])!
    } else if (at === null) at = first = await edit.make(monthName(new Date().toLocaleDateString('en-CA').slice(0, 7)), null) // loose files go in this month's folder
    edit.upload(at!, list)
  }
  return first
}

function Actions({ parent, edit, onOpen, disabled }: { parent: number | null; edit?: FolderActions['edit']; onOpen: (f: number) => void; disabled?: boolean }) {
  const pick = useRef<HTMLInputElement>(null)
  const dir = useRef<HTMLInputElement>(null)
  const cam = useRef<HTMLInputElement>(null)
  const [shots, setShots] = useState(0)
  const [name, setName] = useState<string | null>(null)
  const off = !edit || disabled
  const go = (files: File[], open = true) => edit && files.length && void put(edit, parent, files).then((f) => { if (f && parent === null && open) onOpen(f) }).catch(edit.fail)
  const taken = (e: React.ChangeEvent<HTMLInputElement>) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; return f }
  return (
    <div className="mb-6 space-y-3">
      <input ref={pick} type="file" multiple hidden accept={ACCEPT} aria-label="Files" onChange={(e) => go(taken(e))} />
      <input ref={dir} type="file" hidden aria-label="A folder" {...{ webkitdirectory: '' }} onChange={(e) => go(taken(e))} />
      <input ref={cam} type="file" hidden accept="image/*" capture="environment" aria-label="Camera" onChange={(e) => {
        const now = new Date().toLocaleString('en-IN', { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false }).replace(/[,:]/g, (c) => (c === ':' ? '.' : ''))
        const f = taken(e).map((x) => new File([x], `Photo ${now}.${x.name.split('.').pop() ?? 'jpg'}`, { type: x.type }))
        if (f.length) { setShots((n) => n + f.length); go(f, false) }
      }} />
      <div className="flex flex-wrap gap-2.5">
        <button className={cn(BTN, 'hidden grow bg-violet text-white hover:bg-violet-dark pointer-coarse:inline-flex @2xl:grow-0')} disabled={off} onClick={() => cam.current?.click()}><Camera className="h-4.5 w-4.5" /> Take photos</button>
        <button className={cn(BTN, 'grow bg-violet text-white hover:bg-violet-dark pointer-coarse:bg-white pointer-coarse:text-violet pointer-coarse:shadow-[inset_0_0_0_1.5px_#cdbdf0] pointer-coarse:hover:bg-tint @2xl:grow-0')} disabled={off} onClick={() => pick.current?.click()}><Upload className="h-4.5 w-4.5" /> Upload files</button>
        <button className={cn(BTN, LIGHT, 'pointer-coarse:hidden')} disabled={off} onClick={() => dir.current?.click()}><FolderInput className="h-4.5 w-4.5" /> Upload a folder</button>
        <button className={cn(BTN, LIGHT, 'grow @2xl:grow-0')} disabled={off} onClick={() => setName('')}><FolderPlus className="h-4.5 w-4.5" /> New folder</button>
      </div>
      {name !== null && (
        <form className="flex flex-wrap gap-2.5" onSubmit={(e) => { e.preventDefault(); void edit!.make(name, parent).then((f) => { setName(null); onOpen(f) }).catch(edit!.fail) }}>
          <input autoFocus aria-label="Name of the new folder" placeholder="Name, for example Purchase bills" maxLength={120} value={name} onChange={(e) => setName(e.target.value)} className={cn('h-11 min-w-0 flex-1 basis-60 rounded-xl border border-hair px-4 text-base @2xl:max-w-sm', FOCUS)} />
          <button className={cn(BTN, 'bg-violet text-white hover:bg-violet-dark')} disabled={!name.trim()}>Make folder</button>
          <button type="button" className={cn(BTN, LIGHT)} onClick={() => setName(null)}>Cancel</button>
        </form>
      )}
      {shots > 0 && createPortal(
        <div role="dialog" aria-label="Take photos" className="fixed inset-x-0 bottom-0 z-30 rounded-t-3xl bg-white p-5 text-[15px] text-ink pb-[calc(20px+env(safe-area-inset-bottom,0px))] shadow-[0_-8px_40px_rgba(43,20,99,.28)]">
          <p className="mb-4 flex items-center gap-3 text-lg font-semibold"><Tick /> {plural(shots, 'photo')} taken</p>
          <div className="grid grid-cols-2 gap-2.5">
            <button className={cn(BTN, LIGHT)} onClick={() => { setShots(0); if (parent === null) void edit!.make(monthName(new Date().toLocaleDateString('en-CA').slice(0, 7)), null).then(onOpen) }}>Done</button>
            <button className={cn(BTN, 'bg-violet text-white')} onClick={() => cam.current?.click()}><Camera className="h-4.5 w-4.5" /> Next photo</button>
          </div>
        </div>, document.body)}
    </div>
  )
}

function FolderRow({ f, all, request, onOpen }: { f: PFolder; all: PFolder[]; request?: PRequest; onOpen: (f: number) => void }) {
  const inside = [f, ...under(all, f.id)]
  const files = inside.reduce((s, x) => s + x.files, 0)
  const again = inside.reduce((s, x) => s + x.again, 0)
  const sent = inside.reduce((s, x) => s + x.sent, 0)
  return (
    <button onClick={() => onOpen(f.id)} className={cn('flex w-full items-center gap-3.5 rounded-2xl border border-hair px-4 py-3.5 text-left hover:border-[#cdbdf0] hover:bg-tint/60', FOCUS)}>
      <span className="grid h-11 w-11 shrink-0 place-items-center rounded-xl bg-tint text-violet"><Folder className="h-5.5 w-5.5" fill="currentColor" fillOpacity={0.18} /></span>
      <span className="min-w-0 flex-1">
        <b className="flex items-center gap-1.5 font-semibold"><span className="truncate">{f.name}</span>{f.admin_only && <Lock aria-label="Only the admin sees it" className="h-3.5 w-3.5 shrink-0 text-dim" />}</b>
        <span className="block text-[13.5px] text-dim">{files ? plural(files, 'file') : 'Empty'}{sent > 0 && sent < files ? `, ${sent} being checked` : files && !sent && !again ? ', all received' : ''}</span>
      </span>
      {again > 0 ? <span className="whitespace-nowrap rounded-full bg-saffron px-3 py-1 text-[13px] font-semibold text-saffron-ink">Send {again} again</span>
        : request?.status === 'open' ? <span className="whitespace-nowrap rounded-full bg-saffron-soft px-3 py-1 text-[13px] font-semibold text-[#7a4a00]">Needed</span>
        : files > 0 && !sent && <Check aria-hidden className="h-5 w-5 text-leaf" strokeWidth={2.6} />}
    </button>
  )
}

function Row({ d, folder, onDownload, edit, reload }: { d: PFile; folder: PFolder; onDownload: (d: PDoc) => void; edit?: FolderActions['edit']; reload: () => void }) {
  const input = useRef<HTMLInputElement>(null)
  const again = d.status === 'again'
  return (
    <div className={cn('flex flex-wrap items-center gap-x-3.5 gap-y-2 border-t border-hair py-3', again && 'mb-2 rounded-xl border-t-0 bg-saffron-soft px-3.5')}>
      <span className={cn('grid h-9 w-9 shrink-0 place-items-center rounded-full', d.status === 'received' ? 'bg-leaf-soft text-leaf' : again ? 'bg-saffron text-saffron-ink' : 'bg-tint text-violet')}>
        {d.status === 'received' ? <Check className="h-4.5 w-4.5" strokeWidth={2.6} /> : again ? <RotateCcw className="h-4 w-4" /> : <FileText className="h-4 w-4" />}
      </span>
      <div className="min-w-0 flex-1 basis-44">
        {d.cleared ? <span className="break-all font-medium">{d.filename}</span> : <button className={cn('break-all text-left font-medium hover:text-violet hover:underline', FOCUS)} onClick={() => onDownload(d as unknown as PDoc)}>{d.filename}</button>}
        <div className="text-[13.5px] text-dim">{again ? <span className="font-medium text-[#5e3a00]">Please send again: {d.reply}</span> : `${d.status === 'received' ? 'Received' : 'Sent, being checked'} · ${dayMonth(d.created_at.slice(0, 10))} · ${sizeText(d.size)}`}</div>
      </div>
      {again && (
        <>
          <input ref={input} type="file" hidden accept={ACCEPT} aria-label={`New ${d.filename}`} onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; if (f.length) edit?.upload(folder.id, f, d.id) }} />
          <button className={cn(BTN, 'w-full bg-[#2f1d00] text-white hover:bg-black @2xl:w-auto')} disabled={!edit} onClick={() => input.current?.click()}><Upload className="h-4.5 w-4.5" /> Send again</button>
        </>
      )}
      {edit && d.mine && d.status === 'sent' && (
        <button aria-label={`Remove ${d.filename}`} className={cn('grid h-11 w-11 place-items-center rounded-xl text-dim hover:bg-tint hover:text-danger', FOCUS)}
          onClick={() => window.confirm(`Remove ${d.filename}?`) && void edit.dropFile(d.id).then(reload).catch(edit.fail)}><Trash2 className="h-4 w-4" /></button>
      )}
    </div>
  )
}

function FolderMenu({ f, empty, admin, asked, edit, onGone }: { f: PFolder; empty: boolean; admin: boolean; asked: boolean; edit: NonNullable<FolderActions['edit']>; onGone: () => void }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const out = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', out)
    document.addEventListener('keydown', out)
    return () => { document.removeEventListener('pointerdown', out); document.removeEventListener('keydown', out) }
  }, [open])
  const row = cn('flex min-h-11 w-full items-center gap-2.5 rounded-lg px-3 text-left font-medium hover:bg-tint', FOCUS)
  const run = (p: Promise<unknown>) => { setOpen(false); void p.catch(edit.fail) }
  const acts: ReactNode[] = [
    !f.request_id && <button key="n" className={row} onClick={() => { setOpen(false); const n = window.prompt('New name for this folder', f.name); if (n?.trim()) run(edit.change(f.id, { name: n })) }}>Rename</button>,
    admin && !asked && <button key="p" className={row} onClick={() => run(edit.change(f.id, { private: !f.admin_only }))}><span>{f.admin_only ? 'Let your staff see it' : 'Hide from your staff'}</span></button>,
    empty && !f.request_id && <button key="d" className={cn(row, 'text-danger')} onClick={() => { setOpen(false); void edit.drop(f.id).then(onGone).catch(edit.fail) }}>Delete this empty folder</button>,
  ].filter(Boolean)
  if (!acts.length) return null
  return (
    <div ref={box} className="relative">
      <button aria-label="Folder options" aria-expanded={open} onClick={() => setOpen(!open)} className={cn('grid h-11 w-11 place-items-center rounded-xl hover:bg-tint', FOCUS)}><MoreHorizontal className="h-5 w-5" /></button>
      {open && <div className="absolute right-0 top-12 z-20 w-64 rounded-2xl border border-hair bg-white p-2 shadow-xl">{acts}</div>}
    </div>
  )
}

/** Documents: what is asked, and the client's own folders. */
export function FoldersPage({ data, todo, at, onOpen, folders: act, ...a }: Props & { todo: PRequest[]; at: number | null; onOpen: (f: number | null) => void }) {
  const all = data.folders
  const here = all.find((f) => f.id === at) ?? null
  const [q, setQ] = useState('')
  useEffect(() => setQ(''), [at])
  const files = useQuery<PFile[]>({ queryKey: ['portal-files', act.scope, here?.id], queryFn: () => act.load(here!.id), enabled: !!here })
  const drop = useDropzone({ noClick: true, noKeyboard: true, disabled: !act.edit, onDrop: (fs) => { if (act.edit && fs.length) void put(act.edit, here?.id ?? null, fs).then((f) => { if (f && !here) onOpen(f) }).catch(act.edit.fail) } })
  const kids = all.filter((f) => f.parent_id === (here?.id ?? null)).sort((x, y) => (here ? x.name.localeCompare(y.name) : y.id - x.id))
  const reqOf = (f: PFolder) => data.requests.find((r) => r.id === f.request_id)
  const trail: PFolder[] = []
  for (let f = here; f; f = all.find((x) => x.id === f!.parent_id) ?? null) trail.unshift(f)
  const over = drop.isDragActive && <div className="pointer-events-none absolute -inset-2 z-10 grid place-items-center rounded-2xl border-2 border-dashed border-violet bg-tint/90 text-lg font-semibold text-violet">Drop to upload{here ? ` into ${here.name}` : ''}</div>

  if (!here) {
    const loose = data.requests.filter((r) => r.status !== 'open' && !r.folder_id).reverse()
    return (
      <div {...drop.getRootProps({ className: 'relative outline-none' })}>
        {over}
        <H1 sub="Send your bills and papers any time. PDF, photo, Excel or Word.">Documents</H1>
        <Actions parent={null} edit={act.edit} onOpen={onOpen} />
        {todo.length > 0 && (
          <section className="mb-7">
            <H2 note={<span className="text-dim">{plural(todo.length, 'item')}</span>}>We need these from you</H2>
            {todo.map((r) => (
              <div key={r.id} className="mb-3 grid items-center gap-x-5 gap-y-3.5 rounded-2xl border border-saffron px-5 py-4 @2xl:grid-cols-[minmax(0,1fr)_auto]">
                <div>
                  <b className="text-base font-semibold">{r.title}</b>
                  <p className="whitespace-pre-line text-dim">{sentences([r.period && monthName(r.period), r.note, !r.overdue && r.due_on && `Needed by ${dayMonth(r.due_on)}`])}</p>
                  {r.overdue && <p className="text-[13.5px] font-semibold text-[#a3480b]">Was needed by {dayMonth(r.due_on!)}</p>}
                  {r.reply && <p className="mt-2 rounded-xl bg-saffron-soft px-3.5 py-2.5 text-[#5e3a00]">Please send again: {r.reply}</p>}
                  {r.folder_id ? r.file_count > 0 && <button className={cn('mt-1 min-h-9 font-semibold text-violet', FOCUS)} onClick={() => onOpen(r.folder_id)}>See the {plural(r.file_count, 'file')} you sent</button> : <Sent r={r} {...a} />}
                </div>
                <SendButton r={r} {...a} />
              </div>
            ))}
          </section>
        )}
        <H2>Your folders</H2>
        {kids.length ? <div className="grid gap-2.5 @3xl:grid-cols-2">{kids.map((f) => <FolderRow key={f.id} f={f} all={all} request={reqOf(f)} onOpen={onOpen} />)}</div>
          : <p className="rounded-2xl bg-tint px-5 py-6 text-dim">No folders yet. Upload your bills and they go into a folder for this month, or make a folder of your own.</p>}
        {loose.length > 0 && (
          <section className="mt-7">
            <H2>Sent earlier</H2>
            {loose.map((r) => (
              <div key={r.id} className="flex gap-3.5 border-t border-hair py-4">
                {r.status === 'accepted' ? <Tick /> : <span className="grid h-9 w-9 shrink-0 place-items-center rounded-full bg-tint text-violet"><Upload className="h-4 w-4" /></span>}
                <div className="min-w-0"><b className="font-semibold">{r.title}</b><p className="text-[13.5px] text-dim">{sentences([r.period && monthName(r.period), r.note, r.status === 'accepted' ? 'Accepted' : 'We are checking it'])}</p><Sent r={r} {...a} /></div>
              </div>
            ))}
          </section>
        )}
      </div>
    )
  }

  const r = reqOf(here)
  const list = files.data ?? []
  const wanted = list.filter((d) => d.filename.toLowerCase().includes(q.trim().toLowerCase())).sort((x, y) => Number(y.status === 'again') - Number(x.status === 'again'))
  const asked = [here, ...under(all, here.id)].some((f) => f.request_id)
  return (
    <div {...drop.getRootProps({ className: 'relative min-h-96 outline-none' })}>
      {over}
      <nav aria-label="Where you are" className="mb-1 flex flex-wrap items-center gap-x-1.5 text-dim">
        <button className={cn('-ml-1.5 flex min-h-11 items-center gap-0.5 rounded-lg px-1 font-medium text-violet', FOCUS)} onClick={() => onOpen(here.parent_id)}><ChevronLeft className="h-5 w-5" /> {trail.length > 1 ? trail[trail.length - 2].name : 'All folders'}</button>
      </nav>
      <div className="mb-5 flex items-start gap-3">
        <div className="min-w-0 flex-1">
          <h1 className="break-words text-[26px] font-bold leading-tight tracking-tight @2xl:text-3xl">{here.name}</h1>
          <p className="mt-0.5 text-dim">{sentences([here.admin_only && 'Hidden from your staff', r ? r.status === 'open' ? sentences(['We asked for this', r.note, r.due_on && `${r.overdue ? 'Was needed' : 'Needed'} by ${dayMonth(r.due_on)}`]) : r.status === 'accepted' ? 'This is complete. Thank you' : here.sent || here.again ? 'Received, we are checking it' : 'We have received all you sent. You can still add more' : null]) || (trail.length > 1 ? trail.slice(0, -1).map((f) => f.name).join(' / ') : 'Your folder')}</p>
        </div>
        {act.edit && <FolderMenu f={here} empty={!kids.length && !here.files} admin={data.level === 'admin'} asked={asked} edit={act.edit} onGone={() => onOpen(here.parent_id)} />}
      </div>
      <Actions key={here.id} parent={here.id} edit={act.edit} onOpen={onOpen} />
      {kids.length > 0 && <div className="mb-6 grid gap-2.5 @3xl:grid-cols-2">{kids.map((f) => <FolderRow key={f.id} f={f} all={all} request={reqOf(f)} onOpen={onOpen} />)}</div>}
      {list.length > 0 && <H2 note={<span className="text-dim">{plural(list.length, 'file')}</span>}>Files</H2>}
      {list.length > 12 && <label className="relative mb-3 block @2xl:max-w-sm"><Search className="absolute left-3.5 top-3.5 h-4 w-4 text-dim" /><input type="search" aria-label="Search the files" placeholder="Search" value={q} onChange={(e) => setQ(e.target.value)} className={cn('h-11 w-full rounded-xl border border-hair pl-10 pr-4 text-base', FOCUS)} /></label>}
      {wanted.map((d) => <Row key={d.id} d={d} folder={here} onDownload={a.onDownload} edit={act.edit} reload={() => void files.refetch()} />)}
      {files.data && !list.length && !kids.length && <p className="rounded-2xl bg-tint px-5 py-6 text-dim">This folder is empty.<span className="pointer-coarse:hidden"> You can also drop files or a whole folder here.</span></p>}
      {files.error && <p role="alert" className="text-danger">{files.error.message}</p>}
    </div>
  )
}

/** What is going up, over the bottom of the page. */
export function UploadTray({ items, busy, retry, clear }: { items: UploadT[]; busy: boolean; retry: () => void; clear: () => void }) {
  if (!items.length) return null
  const failed = items.filter((u) => u.state === 'failed')
  const same = items.filter((u) => u.state === 'same').length
  const done = items.filter((u) => u.state === 'done').length
  const over = done + same + failed.length
  return (
    <section aria-live="polite" aria-label="Uploads" className="fixed inset-x-3 bottom-20 z-20 mx-auto max-w-md rounded-2xl border border-hair bg-white p-4 text-[15px] text-ink shadow-[0_10px_40px_rgba(43,20,99,.25)] md:inset-x-auto md:bottom-5 md:right-5 md:w-96">
      <div className="flex items-center gap-3">
        <b className="flex-1 font-semibold">{busy ? `Sending ${Math.min(over + 1, items.length)} of ${items.length}` : failed.length ? `${plural(failed.length, 'file')} could not be sent` : done ? `${plural(done, 'file')} sent` : 'Nothing new to send'}</b>
        {!busy && <button aria-label="Close" className={cn('grid h-9 w-9 place-items-center rounded-lg hover:bg-tint', FOCUS)} onClick={clear}><X className="h-4.5 w-4.5" /></button>}
      </div>
      {busy && <div className="mt-2.5 h-2 overflow-hidden rounded-full bg-tint"><i className="block h-full rounded-full bg-violet transition-[width]" style={{ width: `${(over / items.length) * 100}%` }} /></div>}
      {busy && <p className="mt-2 text-[13.5px] text-dim">Keep this page open until it is done.</p>}
      {!busy && failed.length > 0 && done > 0 && <p className="text-[13.5px] text-dim">{plural(done, 'file')} sent.</p>}
      {!busy && same > 0 && <p className="text-[13.5px] text-dim">{plural(same, 'file was', 'files were')} already in the folder.</p>}
      {failed.length > 0 && (
        <>
          <ul className="mt-2 max-h-40 space-y-1 overflow-y-auto text-[13.5px]">{failed.map((u) => <li key={u.id} className="break-words text-danger">{u.error?.includes(u.name) ? u.error : `${u.name}: ${u.error}`}</li>)}</ul>
          {!busy && failed.some((u) => u.retry) && <button className={cn(BTN, LIGHT, 'mt-3 w-full')} onClick={retry}>Try again</button>}
        </>
      )}
    </section>
  )
}
