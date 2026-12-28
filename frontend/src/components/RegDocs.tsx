import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Check, CircleHelp, Download, FileText, FolderOpen, Loader2, Lock, Plus, ShieldAlert, Trash2, TriangleAlert, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { DocFrame } from '@/components/DocView'
import { SendMenu } from '@/components/RegSend'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { api, download, saveBlob } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import type { Found, Reg, RegFile, RegItem, TrackerFile } from '@/lib/registration'
import { cn } from '@/lib/utils'
import { Dialog, Problem } from '@/pages/Registrations'

export const kb = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`)
const KIND: Record<string, string> = { pdf: 'application/pdf', jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png' } // the server sends every file as a download
const SIGNED = { names: 'Names and address match the documents', all: 'Everyone who must sign has signed', clear: 'The whole page is readable' }

export function useReg(r: Reg) {
  const qc = useQueryClient()
  return () => Promise.all([qc.invalidateQueries({ queryKey: ['registration', r.id] }), qc.invalidateQueries({ queryKey: ['reg-uploads', r.id] })])
}

function FoundLines({ f }: { f: Found }) {
  return (
    <ul className="space-y-1">
      {f.lines.map((l, i) => (
        <li key={i} className="flex gap-1.5">
          {l.ok === true ? <Check aria-label="Matches" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-success" /> : l.ok === false ? <TriangleAlert aria-label="Look again" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[oklch(0.55_0.13_70)]" /> : <CircleHelp aria-label="Not known" className="mt-0.5 h-3.5 w-3.5 shrink-0 text-muted-foreground" />}
          <span className={l.ok === false ? 'text-[oklch(0.45_0.1_70)]' : ''}>{l.text}</span>
        </li>
      ))}
    </ul>
  )
}

export function UploadButton({ r, i, label = 'Upload', solid }: { r: Reg; i: RegItem; label?: string; solid?: boolean }) {
  const done = useReg(r)
  const ref = useRef<HTMLInputElement>(null)
  const go = useMutation({
    mutationFn: (fs: File[]) => { const form = new FormData(); fs.forEach((f) => form.append('files', f)); return api(`/api/registrations/items/${i.id}/files`, { form }) },
    onSuccess: done, onSettled: () => { if (ref.current) ref.current.value = '' },
  })
  return (
    <span className="inline-block">
      <input ref={ref} type="file" multiple hidden accept={i.photo ? 'image/*' : 'application/pdf,image/*'} onChange={(e) => e.target.files?.length && go.mutate([...e.target.files])} />
      <Button size="sm" variant={solid ? 'default' : 'outline'} disabled={go.isPending} onClick={() => ref.current?.click()}>{go.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />} {label}</Button>
      <Problem e={go.error} />
    </span>
  )
}

export function Documents({ r, toPapers }: { r: Reg; toPapers: () => void }) {
  const done = useReg(r)
  const [open, setOpen] = useState<number | null>(null)
  const [pick, setPick] = useState<RegItem | null>(null)
  const [adding, setAdding] = useState(false)
  const update = useMutation({ mutationFn: () => api(`/api/registrations/${r.id}/update-list`, { method: 'POST' }), onSuccess: done })
  const list = r.items.filter((i) => !i.off)
  const gone = r.items.filter((i) => i.off)
  const at = r.items.find((i) => i.id === open)
  if (!r.confirmed) return (
    <div className="space-y-4">
      <Card className="p-6 text-sm text-muted-foreground">Fill in Details and press Save and see the checklist. The list depends on those answers.</Card>
      <FromTracker r={r} />
    </div>
  )
  return (
    <div className="space-y-4">
      {r.can_edit && (
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="outline" onClick={() => setAdding(true)}><Plus className="h-4 w-4" /> Add a document</Button>
          <Button variant="outline" onClick={() => void download(`/api/registrations/${r.id}/checklist.pdf`, `GST registration documents, ${r.client}.pdf`)}><Download className="h-4 w-4" /> PDF</Button>
          <SendMenu r={r} what="list" label="Send checklist" />
        </div>
      )}
      {r.changed && (
        <Card className="space-y-2 border-warning/60 bg-warning/10 p-4 text-sm">
          <p className="font-medium">The document rules have changed</p>
          {r.changed.new.length > 0 && <p>New: {r.changed.new.join(', ')}</p>}
          {r.changed.gone.length > 0 && <p>No longer needed: {r.changed.gone.join(', ')}</p>}
          {r.changed.other.length > 0 && <p>Worded differently: {r.changed.other.join(', ')}</p>}
          {r.can_edit && <Button size="sm" disabled={update.isPending} onClick={() => update.mutate()}>Update this list</Button>}
          <Problem e={update.error} />
        </Card>
      )}
      <FromTracker r={r} />
      <Card className="overflow-x-auto">
        <table className="w-full min-w-3xl text-sm">
          <thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2.5 [&>th]:font-medium"><th className="w-10"><span className="sr-only">Ready</span></th><th className="w-[36%]">Document</th><th>What the app found</th><th className="w-64"><span className="sr-only">Action</span></th></tr></thead>
          <tbody className="divide-y divide-border">
            {list.map((i) => (
              <tr key={i.id} className="[&>td]:px-4 [&>td]:py-3 [&>td]:align-top">
                <td><span role="img" aria-label={i.status === 'ok' ? 'Ready' : 'Not ready'} className={cn('mt-0.5 grid h-[18px] w-[18px] place-items-center rounded border', i.status === 'ok' ? 'border-success bg-success text-white' : 'border-border')}>{i.status === 'ok' && <Check className="h-3 w-3" strokeWidth={3} />}</span></td>
                <td><span className="font-medium">{i.name}</span>{i.private && <Lock aria-label="Private" className="ml-1.5 inline h-3 w-3 text-muted-foreground" />}{i.help && <span className="block text-xs text-muted-foreground">{i.help}</span>}{!i.must && <span className="block text-xs text-muted-foreground">Can come later</span>}</td>
                <td>
                  {i.status === 'again' ? <span className="text-[oklch(0.45_0.1_70)]">Asked again: {i.reply}</span>
                    : i.files.length === 0 ? <span className="text-muted-foreground">Not yet</span>
                      : i.files.map((f) => <Said key={f.id} f={f} />)}
                  {i.checked_by && <span className="mt-1 block text-xs text-muted-foreground">Checked by {i.checked_by}</span>}
                </td>
                <td className="text-right">
                  {i.locked ? (i.files.length ? <span className="text-xs text-muted-foreground">Only the person handling it can open this</span> : <Badge>Not yet</Badge>)
                    : i.files.length > 0 ? (
                      <span className="inline-flex items-center gap-2">
                        {i.status === 'ok' ? <Badge tone="high">OK</Badge> : i.status === 'check' && i.files.some((f) => f.found?.say === 'look') ? <Badge tone="medium" className="whitespace-nowrap">Look again</Badge> : null}
                        <Button size="sm" variant={i.status === 'check' ? 'default' : 'outline'} onClick={() => setOpen(i.id)}>{i.status === 'check' ? 'Open and check' : 'Open'}</Button>
                      </span>
                    ) : i.paper ? <button type="button" onClick={toPapers} className="inline-flex cursor-pointer items-center gap-1 font-medium text-primary hover:underline">Prepare <ArrowRight className="h-4 w-4" /></button>
                      : r.can_edit && <span className="inline-flex gap-1.5"><Button size="sm" variant="ghost" onClick={() => setPick(i)}><FolderOpen className="h-3.5 w-3.5" /> Client's files</Button><UploadButton r={r} i={i} /></span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      {gone.length > 0 && <p className="text-sm text-muted-foreground">Kept but no longer asked: {gone.map((i) => <button key={i.id} type="button" disabled={i.locked || !i.files.length} onClick={() => setOpen(i.id)} className="mr-2 cursor-pointer text-primary hover:underline disabled:cursor-default disabled:text-muted-foreground disabled:no-underline">{i.name}</button>)}</p>}
      <div className="flex gap-2.5 rounded-lg bg-muted px-4 py-3 text-sm"><ShieldAlert className="mt-0.5 h-4 w-4 shrink-0" /><p>The app only suggests. Open each document and tick it yourself. The list follows {r.basis}.</p></div>
      {at && <Look key={at.id} r={r} i={at} close={() => setOpen(null)} />}
      {pick && <PickFile r={r} i={pick} close={() => setPick(null)} />}
      {adding && <AddItem r={r} close={() => setAdding(false)} />}
    </div>
  )
}

function PlaceSelect({ r, not, fits = [], label, disabled, go }: { r: Reg; not?: number; fits?: number[]; label: string; disabled: boolean; go: (id: number) => void }) {
  const on = r.items.filter((i) => !i.off && !i.locked && i.id !== not)
  const first = on.filter((i) => fits.includes(i.id)), rest = on.filter((i) => !fits.includes(i.id))
  return (
    <label className="block text-xs text-muted-foreground">{label}
      <select aria-label={label} disabled={disabled} value="" onChange={(e) => e.target.value && go(Number(e.target.value))} className="mt-1 block h-9 w-full min-w-0 rounded-md border border-border bg-background px-2 text-sm text-foreground outline-none focus:border-primary">
        <option value="">Choose the document</option>
        {first.length > 0 && <optgroup label="Likely">{first.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</optgroup>}
        <optgroup label={first.length ? 'All others' : 'Documents'}>{rest.map((i) => <option key={i.id} value={i.id}>{i.name}</option>)}</optgroup>
      </select>
    </label>
  )
}

/** Files attached to the registration in Work Tracker that have no place on the checklist yet. */
function FromTracker({ r }: { r: Reg }) {
  const done = useReg(r)
  const place = useMutation({ mutationFn: (x: { id: number; item_ids: number[] }) => api(`/api/registrations/tracker-files/${x.id}/place`, { body: { item_ids: x.item_ids } }), onSuccess: done })
  const [open, setOpen] = useState<TrackerFile | null>(null)
  const wait = r.tracker_files.filter((f) => f.state !== 'aside'), aside = r.tracker_files.filter((f) => f.state === 'aside')
  if (!r.tracker_files.length) return null
  const row = (f: TrackerFile) => (
    <li key={f.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
      <span className="min-w-0 flex-1 basis-60"><span className="block break-words font-medium">{f.filename}{f.locked && <Lock aria-label="Private" className="ml-1.5 inline h-3 w-3 text-muted-foreground" />}</span><span className="block text-xs text-muted-foreground">Attached there as {f.label}, {kb(f.size)}</span></span>
      {f.state === 'sorting' ? <span className="flex items-center gap-1.5 text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Reading</span>
        : f.locked ? <span className="text-xs text-muted-foreground">Only the person handling it can open this</span>
          : <span className="flex flex-wrap items-end gap-2">
              <Button size="sm" variant="outline" className="h-9" onClick={() => setOpen(f)}>Open</Button>
              {r.confirmed && r.can_edit && <><span className="w-60"><PlaceSelect r={r} fits={f.fits} label="Put it under" disabled={place.isPending} go={(x) => place.mutate({ id: f.id, item_ids: [x] })} /></span>
                {f.state !== 'aside' && <Button size="sm" variant="ghost" className="h-9" disabled={place.isPending} onClick={() => place.mutate({ id: f.id, item_ids: [] })}>Not needed</Button>}</>}
            </span>}
    </li>
  )
  return (
    <Card className="text-sm">
      {wait.length > 0 && <>
        <div className="border-b border-border px-4 py-3"><p className="font-medium">From Work Tracker ({wait.length})</p><p className="text-muted-foreground">{r.confirmed ? 'The app could not tell where these belong. Open each one and choose its document.' : 'These files are attached in Work Tracker. They show under their documents by themselves once the details are saved.'}</p></div>
        <ul className="divide-y divide-border">{wait.map(row)}</ul>
      </>}
      {aside.length > 0 && <details className={wait.length ? 'border-t border-border' : ''}><summary className="cursor-pointer px-4 py-3 text-muted-foreground">Not needed, from Work Tracker ({aside.length})</summary><ul className="divide-y divide-border border-t border-border">{aside.map(row)}</ul></details>}
      <div className="px-4 empty:hidden"><Problem e={place.error} /></div>
      {open && <TrackerLook f={open} close={() => setOpen(null)} />}
    </Card>
  )
}

function TrackerLook({ f, close }: { f: TrackerFile; close: () => void }) {
  const kind = KIND[f.filename.split('.').pop()?.toLowerCase() ?? ''] ?? ''
  const [x, setX] = useState<{ url: string; blob: Blob } | null>(null)
  const [err, setErr] = useState<Error | null>(null)
  useEffect(() => {
    let live = true, made = ''
    api<Blob>(`/api/registrations/tracker-files/${f.id}`).then((b) => { if (live) { made = URL.createObjectURL(new Blob([b], { type: kind || 'application/octet-stream' })); setX({ url: made, blob: b }) } }, (e) => live && setErr(e))
    return () => { live = false; if (made) URL.revokeObjectURL(made) }
  }, [f.id, kind])
  return (
    <Dialog wide title={f.filename} close={close}>
      <div className="overflow-hidden rounded-md border border-border">{err ? <p className="p-4 text-sm text-danger">{err.message}</p> : <DocFrame url={x?.url ?? null} kind={kind} text="" title={f.filename} empty={<p className="p-4 text-sm">This file can't be shown here. Download it to look at it.</p>} />}</div>
      <Button size="sm" variant="outline" className="mt-3" disabled={!x} onClick={() => x && saveBlob(x.blob, f.filename)}><Download className="h-3.5 w-3.5" /> Download</Button>
    </Dialog>
  )
}

function Said({ f }: { f: RegFile }) {
  if (f.state === 'reading') return <span className="flex items-center gap-1.5 text-muted-foreground"><Loader2 className="h-3.5 w-3.5 animate-spin" /> Reading {f.filename}</span>
  return f.found?.lines.length ? <FoundLines f={f.found} /> : <span className="text-muted-foreground">{f.filename}. Open it to check.</span>
}

function AddItem({ r, close }: { r: Reg; close: () => void }) {
  const done = useReg(r)
  const [x, setX] = useState({ name: '', help: '', must: true })
  const go = useMutation({ mutationFn: () => api(`/api/registrations/${r.id}/items`, { body: x }), onSuccess: async () => { await done(); close() } })
  return (
    <Dialog title="Add a document" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <p className="text-sm text-muted-foreground">Only for this registration. For all of them, a firm admin changes the Document rules.</p>
        <div><Label>Document</Label><Input aria-label="Document" required minLength={2} maxLength={200} value={x.name} onChange={(e) => setX({ ...x, name: e.target.value })} /></div>
        <div><Label hint="optional">What to tell the client</Label><Input aria-label="What to tell the client" maxLength={400} value={x.help} onChange={(e) => setX({ ...x, help: e.target.value })} /></div>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={x.must} onChange={(e) => setX({ ...x, must: e.target.checked })} /> Needed before applying</label>
        <Problem e={go.error} /><Button disabled={go.isPending}>Add</Button>
      </form>
    </Dialog>
  )
}

function PickFile({ r, i, close }: { r: Reg; i: RegItem; close: () => void }) {
  const done = useReg(r)
  const [q, setQ] = useState('')
  const { data, error } = useQuery<{ id: number; filename: string; size: number; at: string; where: string }[]>({ queryKey: ['reg-client-files', r.id, q], queryFn: () => api(`/api/registrations/${r.id}/client-files?q=${encodeURIComponent(q)}`), placeholderData: (x) => x })
  const go = useMutation({ mutationFn: (doc_id: number) => api(`/api/registrations/items/${i.id}/pick`, { body: { doc_id } }), onSuccess: async () => { await done(); close() } })
  return (
    <Dialog title={i.name} close={close}>
      <p className="mb-3 text-sm text-muted-foreground">Files the client sent by login, WhatsApp or email, and the Master Documents.</p>
      <Input autoFocus aria-label="Search by file name" placeholder="Search by file name" value={q} onChange={(e) => setQ(e.target.value)} />
      <ul className="mt-3 max-h-96 divide-y divide-border overflow-y-auto">
        {data?.map((f) => <li key={f.id}><button type="button" disabled={go.isPending} onClick={() => go.mutate(f.id)} className="w-full cursor-pointer px-1 py-2 text-left text-sm hover:bg-muted"><span className="block break-words font-medium">{f.filename}</span><span className="text-xs text-muted-foreground">{f.where}, {dmy(f.at)}, {kb(f.size)}</span></button></li>)}
        {data && !data.length && <li className="py-3 text-sm text-muted-foreground">No file found.</li>}
      </ul>
      <Problem e={error ?? go.error} />
    </Dialog>
  )
}

/** The document beside what the app found. A person decides. */
function Look({ r, i, close }: { r: Reg; i: RegItem; close: () => void }) {
  const done = useReg(r)
  const [n, setN] = useState(0)
  const f = i.files[Math.min(n, i.files.length - 1)]
  const [url, setUrl] = useState<{ id: number; url: string; kind: string; blob: Blob } | null>(null)
  const [err, setErr] = useState<Error | null>(null)
  const [seen, setSeen] = useState<string[]>([])
  const [reply, setReply] = useState<string | null>(null)
  const id = f?.id, kind = KIND[f?.filename.split('.').pop()?.toLowerCase() ?? ''] ?? ''
  useEffect(() => {
    if (!id) return
    let live = true, made = ''
    api<Blob>(`/api/registrations/files/${id}`).then((b) => { if (live) { made = URL.createObjectURL(new Blob([b], { type: kind || 'application/octet-stream' })); setErr(null); setUrl({ id, url: made, kind, blob: b }) } }, (e) => live && setErr(e))
    return () => { live = false; if (made) URL.revokeObjectURL(made) }
  }, [id, kind])
  const act = (path: string, body?: unknown, method = 'POST') => api(`/api/registrations/${path}`, { method, body })
  const ok = useMutation({ mutationFn: () => act(`items/${i.id}/ok`, { seen }), onSuccess: async () => { await done(); close() } })
  const undo = useMutation({ mutationFn: () => act(`items/${i.id}/undo`), onSuccess: done })
  const again = useMutation({ mutationFn: () => act(`items/${i.id}/again`, { reply }), onSuccess: async () => { await done(); setReply(null) } })
  const drop = useMutation({ mutationFn: (fid: number) => act(`files/${fid}`, undefined, 'DELETE'), onSuccess: async () => { await done(); setN(0); if (i.files.length === 1) close() } })
  const move = useMutation({ mutationFn: (item_id: number) => act(`files/${f.id}/move`, { item_id }), onSuccess: async () => { await done(); setN(0); if (i.files.length === 1) close() } })
  if (!f) return null
  const bad = f.found?.lines.find((l) => l.ok === false)
  const all = !i.paper || Object.keys(SIGNED).every((k) => seen.includes(k))
  return (
    <Dialog wide title={i.name} close={close}>
      <div className="grid gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <div className="min-w-0">
          {i.files.length > 1 && <div className="mb-2 flex flex-wrap gap-1">{i.files.map((x, k) => <button key={x.id} type="button" aria-pressed={x.id === f.id} onClick={() => setN(k)} className={cn('max-w-full cursor-pointer truncate rounded-md border px-2 py-1 text-xs', x.id === f.id ? 'border-primary text-primary' : 'border-border')}>{x.filename}</button>)}</div>}
          <div className="overflow-hidden rounded-md border border-border">
            {err ? <p className="p-4 text-sm text-danger">{err.message}</p> : <DocFrame url={url?.id === f.id ? url.url : null} kind={url?.kind ?? ''} text="" title={f.filename} empty={<p className="p-4 text-sm">This file can't be shown here. Download it to look at it.</p>} />}
          </div>
        </div>
        <div className="space-y-4 text-sm">
          <div><p className="break-words font-medium">{f.filename}</p><p className="text-xs text-muted-foreground">{kb(f.size)}, {f.from_tracker ? 'from Work Tracker' : f.from_client ? 'sent by the client' : 'added by your team'} on {dmy(f.at)}</p></div>
          <div><h3 className="mb-1.5 font-semibold">What the app found</h3>{f.state === 'reading' ? <p className="text-muted-foreground">Reading it…</p> : f.found?.lines.length ? <FoundLines f={f.found} /> : <p className="text-muted-foreground">Nothing could be read. Please look at it yourself.</p>}</div>
          {f.found?.address && <dl className="space-y-2 rounded-md bg-muted p-3"><div><dt className="text-xs text-muted-foreground">Address on the paper</dt><dd>{f.found.address}</dd></div><div><dt className="text-xs text-muted-foreground">Address in Details</dt><dd>{r.address}</dd></div></dl>}
          {r.can_edit && !i.off && i.status !== 'ok' && (reply === null ? (
            <div className="space-y-3 border-t border-border pt-4">
              {i.paper && <fieldset className="space-y-2"><legend className="mb-2 font-semibold">Check the signed copy</legend>{Object.entries(SIGNED).map(([k, t]) => <label key={k} className="flex cursor-pointer gap-2"><input type="checkbox" className="mt-0.5" checked={seen.includes(k)} onChange={(e) => setSeen(e.target.checked ? [...seen, k] : seen.filter((x) => x !== k))} />{t}</label>)}</fieldset>}
              <div className="flex flex-wrap gap-2"><Button disabled={!all || ok.isPending || !url} onClick={() => ok.mutate()}><Check className="h-4 w-4" /> It is right</Button><Button variant="outline" onClick={() => setReply(i.reply ?? (bad ? bad.text : ''))}>Ask again</Button></div>
              {i.status === 'again' && <><p className="text-[oklch(0.45_0.1_70)]">Asked again: {i.reply}</p><SendMenu r={r} what="again" item={i} label="Tell the client" outline /></>}
            </div>
          ) : (
            <form className="space-y-3 border-t border-border pt-4" onSubmit={(e) => { e.preventDefault(); again.mutate() }}>
              <div><Label>What should the client do? They read this.</Label><textarea autoFocus aria-label="What should the client do" required minLength={3} maxLength={300} rows={3} value={reply} onChange={(e) => setReply(e.target.value)} className="w-full rounded-md border border-border px-3 py-2 outline-none focus:border-primary" /></div>
              <div className="flex gap-2"><Button disabled={again.isPending}>Save</Button><Button type="button" variant="ghost" onClick={() => setReply(null)}>Cancel</Button></div>
            </form>
          ))}
          {i.status === 'ok' && <p className="flex items-center gap-2 border-t border-border pt-4"><Badge tone="high">OK</Badge> {i.checked_by && `Checked by ${i.checked_by}`}{r.can_edit && !r.arn && <button type="button" onClick={() => undo.mutate()} className="ml-auto cursor-pointer text-primary hover:underline">Undo</button>}</p>}
          <Problem e={ok.error ?? again.error ?? drop.error ?? undo.error ?? move.error} />
          {r.can_edit && !r.arn && i.status !== 'ok' && <PlaceSelect r={r} not={i.id} label="In the wrong place? Move it to" disabled={move.isPending} go={(x) => move.mutate(x)} />}
          <div className="flex flex-wrap gap-2 border-t border-border pt-4">
            <Button size="sm" variant="outline" disabled={url?.id !== f.id} onClick={() => url && saveBlob(url.blob, f.filename)}><Download className="h-3.5 w-3.5" /> Download</Button>
            {r.can_edit && !i.off && <UploadButton r={r} i={i} label="Add another file" />}
            {r.can_edit && !r.arn && <Button size="sm" variant="danger" disabled={drop.isPending} onClick={() => window.confirm(`Remove ${f.filename} from this registration?`) && drop.mutate(f.id)}><Trash2 className="h-3.5 w-3.5" /> Remove</Button>}
          </div>
        </div>
      </div>
    </Dialog>
  )
}

export const FileIcon = () => <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
