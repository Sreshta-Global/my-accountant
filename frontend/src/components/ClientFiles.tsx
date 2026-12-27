import { useQuery } from '@tanstack/react-query'
import { ChevronLeft, ChevronRight, Download, Eraser, Folder, FolderOpen, Lock, ReceiptText, X } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { from } from '@/lib/sender'
import { DocFrame } from '@/components/DocView'
import type { PFile, PFolder } from '@/components/PortalFolders'
import { plural, sizeText, type PRequest } from '@/components/PortalHome'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { ClientT } from '@/lib/types'
import { cn, fmtDate, fmtDateTime } from '@/lib/utils'

export type InboxT = { client_id: number; client: string; folder_id: number | null; path: string[]; request: string | null; files: number; size: number; last_at: string }
type FileT = PFile & { path: string[]; sender: string | null; saved: boolean; used_in: 'bills' | 'sales' | null; used_batch_id: number | null; clearable: boolean }
type Space = { used: number; clearable: number; clearable_files: number; free: number; total: number }
type Tree = { folders: PFolder[]; loose: number; space: Space }
/** Runs a change and reads the page again; what fails is shown on the page. */
export type Run = <T>(f: () => Promise<T>) => Promise<T | undefined>

const base = (c: ClientT) => `/api/clients/${c.id}/portal`
const big = (n: number) => (n >= 1073741824 ? `${(n / 1073741824).toFixed(1)} GB` : sizeText(n))
const WHERE = { bills: 'Bills', sales: 'Sales' }

/** Files that nobody has marked received yet, over every client. */
export function Inbox({ rows, onOpen }: { rows: InboxT[]; onOpen: (r: InboxT) => void }) {
  const [q, setQ] = useState('')
  const shown = rows.filter((r) => `${r.client} ${r.path.join(' ')}`.toLowerCase().includes(q.trim().toLowerCase()))
  if (!rows.length) return <p className="rounded-lg border border-border bg-card p-6 text-sm text-muted-foreground">Nothing new. When a client sends files, they show here until you mark them received.</p>
  return (
    <div className="space-y-3">
      {rows.length > 8 && <Input type="search" aria-label="Search clients and folders" placeholder="Search client or folder" className="max-w-sm" value={q} onChange={(e) => setQ(e.target.value)} />}
      <Card>
        <CardContent className="divide-y divide-border p-0">
          {shown.map((r) => (
            <button key={`${r.client_id}-${r.folder_id}-${r.request}`} onClick={() => onOpen(r)} className="flex w-full cursor-pointer flex-wrap items-center gap-x-4 gap-y-1 px-4 py-3 text-left text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-primary">
              <span className="min-w-48 flex-1"><b className="block font-medium">{r.client}</b><span className="text-muted-foreground">{r.path.join(' / ') || r.request}</span></span>
              <Badge tone="info">{plural(r.files, 'new file')}</Badge>
              <span className="w-48 whitespace-nowrap text-right text-xs text-muted-foreground">{sizeText(r.size)}, {fmtDateTime(r.last_at)}</span>
              <ChevronRight className="h-4 w-4 text-muted-foreground" />
            </button>
          ))}
          {!shown.length && <p className="p-4 text-sm text-muted-foreground">Nothing matches "{q}".</p>}
        </CardContent>
      </Card>
    </div>
  )
}

/** The files as one zip, straight to where the person chooses (such as the office server) where the browser allows it. */
async function saveZip(c: ClientT, ids: number[], name: string): Promise<boolean> {
  const file = `${name.replace(/[\\/:*?"<>|]+/g, ' ').trim()}.zip`
  const pick = (window as unknown as { showSaveFilePicker?: (o: object) => Promise<{ createWritable: () => Promise<{ write: (b: Blob) => Promise<void>; close: () => Promise<void> }> }> }).showSaveFilePicker
  let to: Awaited<ReturnType<NonNullable<typeof pick>>> | null = null
  if (pick) {
    try {
      to = await pick({ suggestedName: file, id: 'client-files', types: [{ description: 'Zip', accept: { 'application/zip': ['.zip'] } }] })
    } catch (e) {
      if ((e as Error).name === 'AbortError') return false // they closed the window
    }
  }
  const blob = await api<Blob>(`${base(c)}/zip`, { body: { doc_ids: ids } })
  if (to) {
    const w = await to.createWritable()
    await w.write(blob)
    await w.close()
  } else {
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = file
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 60000)
  }
  await api(`${base(c)}/saved`, { body: { doc_ids: ids } })
  return true
}

const clearText = (n: number, size: number) => `Clear ${plural(n, 'file')} (${big(size)}) from the server?\n\nThis can't be undone. The client still sees that you received them. If you saved a zip, open it once first to be sure it is complete.`

export function Modal({ title, onClose, wide, children }: { title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }) {
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])
  return (
    <div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-black/50 p-4" onPointerDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={title} className={cn('w-full rounded-xl bg-card shadow-2xl', wide ? 'max-w-6xl' : 'max-w-lg')}>
        <div className="flex items-center gap-3 border-b border-border px-5 py-3"><h2 className="min-w-0 flex-1 truncate font-semibold">{title}</h2><Button size="icon" variant="ghost" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></Button></div>
        {children}
      </div>
    </div>
  )
}

/** First whether to keep a copy at the office, then into Bills or Sales. */
function Push({ c, files, name, run, onClose }: { c: ClientT; files: FileT[]; name: string; run: Run; onClose: () => void }) {
  const can = (['bills', 'sales'] as const).filter((m) => c.permissions.includes(`${m}:prepare`))
  const [step, setStep] = useState<'copy' | 'where' | 'done'>('copy')
  const [kept, setKept] = useState(false)
  const [busy, setBusy] = useState(false)
  const [to, setTo] = useState<'bills' | 'sales'>(can.includes('sales') && /sale/i.test(name) ? 'sales' : can[0] ?? 'bills')
  const [org, setOrg] = useState(c.orgs[0]?.id ?? 0)
  const [label, setLabel] = useState(name)
  const [out, setOut] = useState<{ batch_id: number; sent: number; left_out: { filename: string; why: string }[] } | null>(null)
  const [cleared, setCleared] = useState('')
  const stop = !can.length ? "You don't have access to prepare Bills or Sales for this client. Ask a firm admin." : !c.orgs.length ? `${c.name} has no company to file these under. Ask a firm admin to add one under Connect.` : ''
  const ids = files.map((f) => f.id)
  const go = async <T,>(f: () => Promise<T>) => { setBusy(true); const r = await run(f); setBusy(false); return r }
  const left = new Set(out?.left_out.map((x) => x.filename))
  const went = files.filter((f) => !left.has(f.filename))
  const size = went.reduce((s, f) => s + f.size, 0)
  return (
    <Modal title={`Send ${plural(files.length, 'file')} to Bills or Sales`} onClose={onClose}>
      <div className="space-y-4 p-5 text-sm">
        {stop && <p>{stop}</p>}
        {!stop && step === 'copy' && (
          <>
            <p className="text-base font-medium">Save a copy on your office server first?</p>
            <p className="text-muted-foreground">You get one zip with the files in their folders. In Chrome or Edge you choose where it goes, for example the client's folder on the office server.</p>
            <div className="flex flex-wrap gap-2">
              <Button disabled={busy} onClick={() => void go(() => saveZip(c, ids, name)).then((ok) => { if (ok) { setKept(true); setStep('where') } })}><Download className="h-4 w-4" /> {busy ? 'Saving…' : 'Yes, save a copy'}</Button>
              <Button variant="outline" disabled={busy} onClick={() => setStep('where')}>No, go on without</Button>
            </div>
          </>
        )}
        {step === 'where' && (
          <>
            {kept && <p className="rounded-md bg-success/10 px-3 py-2">The copy is saved.</p>}
            <fieldset className="grid grid-cols-2 gap-2"><legend className="mb-1.5 font-medium">Where should they go?</legend>
              {can.map((m) => <label key={m} className={cn('flex cursor-pointer items-center gap-2.5 rounded-lg border px-4 py-3', to === m ? 'border-primary bg-primary/5' : 'border-border')}><input type="radio" name="to" checked={to === m} onChange={() => setTo(m)} /> <span><b className="block font-medium">{WHERE[m]}</b><span className="text-xs text-muted-foreground">{m === 'bills' ? 'Purchases and expenses' : 'Invoices they raised'}</span></span></label>)}
            </fieldset>
            {c.orgs.length > 1 && <div><Label>Books</Label><Select aria-label="Books" value={org} onChange={(e) => setOrg(Number(e.target.value))}>{c.orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select></div>}
            <div><Label>Name of the batch</Label><Input aria-label="Name of the batch" maxLength={200} value={label} onChange={(e) => setLabel(e.target.value)} /></div>
            <Button className="w-full" disabled={busy} onClick={() => void go(() => api(`${base(c)}/push`, { body: { doc_ids: ids, to, org_id: org, name: label } })).then((r) => { if (r) { setOut(r); setStep('done') } })}>{busy ? 'Sending…' : `Send to ${WHERE[to]}`}</Button>
          </>
        )}
        {step === 'done' && out && (
          <>
            <p className="text-base font-medium">{plural(out.sent, 'file is', 'files are')} in {WHERE[to]} and being read now.</p>
            {out.left_out.length > 0 && <div className="rounded-md bg-warning/10 px-3 py-2"><p className="font-medium">{plural(out.left_out.length, 'file was', 'files were')} left out:</p><ul className="max-h-32 overflow-y-auto">{out.left_out.map((x, i) => <li key={i} className="break-words">{x.filename}: {x.why}</li>)}</ul></div>}
            <div className="flex flex-wrap items-center gap-2">
              <Link to={`/${to}/${out.batch_id}`}><Button><ReceiptText className="h-4 w-4" /> Open in {WHERE[to]}</Button></Link>
              {cleared ? <span>{cleared}</span> : <Button variant="outline" disabled={busy} onClick={() => window.confirm(clearText(went.length, size)) && void go(() => api(`${base(c)}/clear`, { body: { doc_ids: went.map((f) => f.id) } })).then((r) => r && setCleared(`${big(r.freed)} cleared.`))}><Eraser className="h-4 w-4" /> Clear them from client uploads ({big(size)})</Button>}
            </div>
            <p className="text-xs text-muted-foreground">{WHERE[to]} keeps its own copy of each file.</p>
          </>
        )}
      </div>
    </Modal>
  )
}

const TYPES: Record<string, string> = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg', csv: 'text', txt: 'text' }

function Viewer({ files, at, onAt, edit, run, onClose, onReceived }: { files: FileT[]; at: number; onAt: (i: number) => void; edit: boolean; run: Run; onClose: () => void; onReceived: (f: FileT) => Promise<unknown> }) {
  const f = files[at]
  const kind = TYPES[f.filename.split('.').pop()?.toLowerCase() ?? ''] ?? ''
  const [why, setWhy] = useState<string | null>(null)
  const [url, setUrl] = useState<string | null>(null)
  const [text, setText] = useState('')
  const { data, error } = useQuery<Blob>({ queryKey: ['cp-blob', f.id], queryFn: () => api(`/api/portal-docs/${f.id}/file`), staleTime: Infinity, gcTime: 60000, retry: false })
  useEffect(() => setWhy(null), [f.id])
  useEffect(() => {
    setUrl(null)
    setText('')
    if (!data) return
    // Only a PDF, a picture or plain text is ever opened here, whatever the file really is.
    const u = URL.createObjectURL(new Blob([data], { type: kind === 'text' ? 'text/plain' : kind || 'application/octet-stream' }))
    setUrl(u)
    if (kind === 'text') void data.slice(0, 200000).text().then(setText)
    return () => URL.revokeObjectURL(u)
  }, [data, kind])
  const step = (n: number) => files[at + n] && onAt(at + n)
  return (
    <Modal wide title={f.filename} onClose={onClose}>
      <div className="flex flex-wrap items-center gap-2 border-b border-border px-5 py-2.5 text-sm">
        <Button size="sm" variant="outline" disabled={at === 0} onClick={() => step(-1)}><ChevronLeft className="h-3.5 w-3.5" /> Previous</Button>
        <span className="text-muted-foreground">{at + 1} of {files.length}</span>
        <Button size="sm" variant="outline" disabled={at === files.length - 1} onClick={() => step(1)}>Next <ChevronRight className="h-3.5 w-3.5" /></Button>
        <span className="flex-1" />
        <Status f={f} />
        {edit && f.status !== 'received' && <Button size="sm" variant="success" onClick={() => void onReceived(f).then(() => step(1))}>Received</Button>}
        {edit && f.status !== 'again' && f.folder_id && <Button size="sm" variant="outline" onClick={() => setWhy('')}>Ask again</Button>}
        {url && <a href={url} download={f.filename}><Button size="icon" variant="ghost" aria-label="Download"><Download className="h-4 w-4" /></Button></a>}
      </div>
      {why !== null && (
        <form className="flex gap-2 border-b border-border px-5 py-2.5" onSubmit={(e) => { e.preventDefault(); void run(() => api(`/api/portal-docs/${f.id}/again`, { body: { reply: why } }).then(() => true)).then((ok) => { if (ok) { setWhy(null); step(1) } }) }}>
          <Input autoFocus aria-label="What is wrong with it" placeholder="Tell the client why, for example: too dark to read" maxLength={300} value={why} onChange={(e) => setWhy(e.target.value)} />
          <Button disabled={!why.trim()}>Ask again</Button>
          <Button type="button" variant="outline" onClick={() => setWhy(null)}>Cancel</Button>
        </form>
      )}
      {error ? <p role="alert" className="p-5 text-sm text-danger">{error.message}</p>
        : <DocFrame key={f.id} tall url={url} kind={kind === 'text' ? '' : kind} text={text} title={f.filename} empty={<p className="p-8 text-center text-sm text-muted-foreground">This kind of file can't be shown here. Download it to open it.</p>} />}
    </Modal>
  )
}

function Status({ f }: { f: FileT }) {
  return (
    <span className="flex flex-wrap justify-end gap-1">
      {f.used_in && <Link to={`/${f.used_in}/${f.used_batch_id}`} onClick={(e) => e.stopPropagation()}><Badge tone="info" className="hover:underline">In {WHERE[f.used_in]}</Badge></Link>}
      {f.saved && <Badge>Copy saved</Badge>}
      {f.cleared ? <Badge>Received and cleared</Badge> : f.status === 'received' ? <Badge tone="high">Received</Badge> : f.status === 'again' ? <Badge tone="medium">Asked again</Badge> : <Badge tone="info">New</Badge>}
    </span>
  )
}

/** One client's own folders, and what to do with the files in them. */
export function ClientFiles({ c, requests, edit, at, onAt, run, onError }: { c: ClientT; requests: PRequest[]; edit: boolean; at: number | null; onAt: (f: number | null) => void; run: Run; onError: (e: Error) => void }) {
  const tree = useQuery<Tree>({ queryKey: ['cp-tree', c.id], queryFn: () => api(`${base(c)}/folders`) })
  const all = useMemo(() => tree.data?.folders ?? [], [tree.data])
  const flat = useMemo(() => {
    const out: (PFolder & { depth: number; total: number; fresh: number })[] = []
    const walk = (parent: number | null, depth: number): [number, number] => {
      let n = 0, s = 0
      const kids = all.filter((f) => f.parent_id === parent).sort((x, y) => (parent ? x.name.localeCompare(y.name) : y.id - x.id))
      for (const f of kids) {
        const row = { ...f, depth, total: 0, fresh: 0 }
        out.push(row)
        const [a, b] = walk(f.id, depth + 1)
        row.total = f.files + a
        row.fresh = f.sent + b
        n += row.total
        s += row.fresh
      }
      return [n, s]
    }
    walk(null, 0)
    return out
  }, [all])
  const here = flat.find((f) => f.id === at) ?? flat.find((f) => f.fresh) ?? flat[0]
  const loose = at === 0 || (!here && !!tree.data?.loose)
  const files = useQuery<FileT[]>({ queryKey: ['cp-files', c.id, loose ? 0 : here?.id], queryFn: () => api(`${base(c)}/files${loose ? '' : `?folder_id=${here!.id}`}`), enabled: loose || !!here })
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [view, setView] = useState<number | null>(null)
  const [push, setPush] = useState<FileT[] | null>(null)
  const [busy, setBusy] = useState('')
  const [note, setNote] = useState('')
  const id = loose ? 0 : here?.id
  useEffect(() => { setSel(new Set()); setNote('') }, [id])
  if (!tree.data) return <p className="text-sm text-muted-foreground">{tree.error ? tree.error.message : 'Loading…'}</p>
  const { space } = tree.data
  if (!flat.length && !tree.data.loose) return <p className="rounded-lg border border-border bg-card p-6 text-sm text-muted-foreground">{c.name} has no folders yet. Ask for documents and each gets its own folder, or the client makes folders and uploads on their own.</p>

  const list = files.data ?? []
  const picked = list.filter((f) => !f.cleared && (sel.size === 0 || sel.has(f.id)))
  const some = sel.size > 0
  const asked = loose ? undefined : requests.find((r) => r.id === here?.request_id)
  const path: string[] = []
  for (let f = here as PFolder | undefined; f && !loose; f = all.find((x) => x.id === f!.parent_id)) path.unshift(f.name)
  const name = `${c.name} - ${path.join(' - ') || 'files'}`
  const act = async (what: string, f: () => Promise<unknown>) => { setBusy(what); setNote(''); await run(f); setBusy(''); setSel(new Set()) }
  const fresh = picked.filter((f) => f.status === 'sent')
  const can = picked.filter((f) => f.clearable)
  const sum = (a: FileT[]) => a.reduce((s, f) => s + f.size, 0)
  const clear = (ids: number[] | null, n: number, size: number) => window.confirm(clearText(n, size)) && void act('clear', () => api(`${base(c)}/clear`, { body: { doc_ids: ids } }).then((r) => setNote(`${plural(r.cleared, 'file')} cleared, ${big(r.freed)} free again.`)))
  const upto = some ? '' : ' all'
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-border bg-card px-4 py-3 text-sm">
        <span>{c.name}'s files use <b>{big(space.used)}</b></span>
        <span className={space.free < space.total * 0.15 ? 'font-medium text-danger' : 'text-muted-foreground'}>{big(space.free)} free on the server</span>
        <span className="flex-1" />
        {space.clearable_files > 0 ? <Button size="sm" variant="outline" disabled={!edit || !!busy} onClick={() => clear(null, space.clearable_files, space.clearable)}><Eraser className="h-3.5 w-3.5" /> Clear {big(space.clearable)} already received and kept elsewhere</Button>
          : <span className="text-xs text-muted-foreground">Files can be cleared once they are received and saved, or sent to Bills or Sales.</span>}
      </div>
      <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Card className="self-start"><CardContent className="max-h-[70vh] overflow-y-auto p-2">
          <nav aria-label="Client folders" className="space-y-0.5 text-sm">
            {flat.map((f) => {
              const on = !loose && f.id === here?.id
              const Icon = on ? FolderOpen : Folder
              return (
                <button key={f.id} aria-current={on ? 'true' : undefined} onClick={() => onAt(f.id)} style={{ paddingLeft: 8 + f.depth * 16 }} className={cn('flex w-full cursor-pointer items-center gap-2 rounded-md py-1.5 pr-2 text-left focus-visible:outline-2 focus-visible:outline-primary', on ? 'bg-primary/10 font-medium text-primary' : 'hover:bg-muted')}>
                  <Icon className="h-4 w-4 shrink-0" /><span className="min-w-0 flex-1 truncate" title={f.name}>{f.name}</span>
                  {f.admin_only && <Lock aria-label="Hidden from client staff" className="h-3 w-3 shrink-0 text-muted-foreground" />}
                  {f.fresh ? <span className="rounded-full bg-primary px-1.5 text-xs text-primary-foreground">{f.fresh}</span> : <span className="text-xs text-muted-foreground">{f.total || ''}</span>}
                </button>
              )
            })}
            {tree.data.loose > 0 && <button aria-current={loose ? 'true' : undefined} onClick={() => onAt(0)} className={cn('flex w-full cursor-pointer items-center gap-2 rounded-md px-2 py-1.5 text-left', loose ? 'bg-primary/10 font-medium text-primary' : 'hover:bg-muted')}><Folder className="h-4 w-4" /><span className="flex-1">Sent on older requests</span><span className="text-xs text-muted-foreground">{tree.data.loose}</span></button>}
          </nav>
        </CardContent></Card>
        <Card className="min-w-0"><CardContent className="p-0">
          <div className="space-y-3 border-b border-border px-4 py-3">
            <div className="flex flex-wrap items-baseline gap-x-3"><h2 className="font-semibold">{loose ? 'Sent on older requests' : path.join(' / ')}</h2><span className="text-sm text-muted-foreground">{plural(list.length, 'file')}{list.some((f) => f.path.length) && ', with the folders inside'}</span></div>
            {asked && (
              <div className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                {asked.status === 'accepted' ? 'You asked for this. It is complete.' : `You asked for this${asked.due_on ? `, needed by ${fmtDate(asked.due_on)}` : ''}.`}
                {edit && asked.status === 'received' && <button className="cursor-pointer font-medium text-primary hover:underline" disabled={!!busy} onClick={() => void act('accept', () => api(`/api/portal-requests/${asked.id}`, { method: 'PATCH', body: { status: 'accepted' } }))}>Mark the request complete</button>}
              </div>
            )}
            {picked.length > 0 && (
              <div className="flex flex-wrap gap-2">
                {edit && <Button size="sm" disabled={!!busy} onClick={() => setPush(picked)}><ReceiptText className="h-3.5 w-3.5" /> Send{upto} to Bills or Sales</Button>}
                {edit && fresh.length > 0 && <Button size="sm" variant="success" disabled={!!busy} onClick={() => void act('receive', () => api(`${base(c)}/receive`, { body: { doc_ids: fresh.map((f) => f.id) } }))}>Mark{upto} received</Button>}
                <Button size="sm" variant="outline" disabled={!!busy || !edit} onClick={() => void act('zip', () => saveZip(c, picked.map((f) => f.id), name).then((ok) => { if (ok) setNote('The zip is saved.') }))}><Download className="h-3.5 w-3.5" /> {busy === 'zip' ? 'Saving…' : `Save${upto} as a zip`}</Button>
                {edit && can.length > 0 && <Button size="sm" variant="danger" disabled={!!busy} onClick={() => clear(can.map((f) => f.id), can.length, sum(can))}><Eraser className="h-3.5 w-3.5" /> Clear {big(sum(can))}</Button>}
                <span className="self-center text-xs text-muted-foreground">{some ? `${sel.size} chosen` : 'Tick files to act on only those'}</span>
              </div>
            )}
            {note && <p role="status" className="text-sm font-medium text-success">{note}</p>}
          </div>
          {files.isLoading && <p className="p-4 text-sm text-muted-foreground">Loading…</p>}
          {files.data && !list.length && <p className="p-4 text-sm text-muted-foreground">Nothing in this folder yet.</p>}
          <div className="divide-y divide-border">
            {list.filter((f) => !f.cleared).length > 1 && <label className="flex items-center gap-3 px-4 py-2 text-xs text-muted-foreground"><input type="checkbox" checked={sel.size > 0 && sel.size === list.filter((f) => !f.cleared).length} onChange={(e) => setSel(e.target.checked ? new Set(list.filter((f) => !f.cleared).map((f) => f.id)) : new Set())} /> Choose all</label>}
            {list.map((f, i) => (
              <div key={f.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5 text-sm">
                <input type="checkbox" aria-label={`Choose ${f.filename}`} disabled={f.cleared} checked={sel.has(f.id)} onChange={(e) => { const s = new Set(sel); if (e.target.checked) s.add(f.id); else s.delete(f.id); setSel(s) }} />
                <div className="min-w-48 flex-1">
                  {f.cleared ? <span className="break-all text-muted-foreground">{f.filename}</span> : <button className="cursor-pointer break-all text-left font-medium hover:text-primary hover:underline focus-visible:outline-2 focus-visible:outline-primary" onClick={() => setView(i)}>{f.filename}</button>}
                  <div className="text-xs text-muted-foreground">{[f.path.join(' / '), sizeText(f.size), fmtDateTime(f.created_at), f.sender && `${f.via === 'whatsapp' ? 'WhatsApp from' : 'emailed by'} ${from({ via: f.via ?? null, sender: f.sender })}`, f.reply && `You wrote: ${f.reply}`].filter(Boolean).join(' · ')}</div>
                </div>
                <Status f={f} />
              </div>
            ))}
          </div>
        </CardContent></Card>
      </div>
      {push && <Push c={c} files={push} name={name} run={run} onClose={() => { setPush(null); setSel(new Set()) }} />}
      {view !== null && list[view] && <Viewer files={list} at={view} onAt={setView} edit={edit} run={run} onClose={() => setView(null)} onReceived={(f) => api(`${base(c)}/receive`, { body: { doc_ids: [f.id] } }).then(() => files.refetch()).catch(onError)} />}
    </div>
  )
}
