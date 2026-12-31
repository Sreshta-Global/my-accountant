import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, Check, Download, FolderOpen, Pencil, Play, UploadCloud, X } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'
import { BooksSource, sourceOf, useBooksFiles } from './BooksFiles'
import { GstinSelect, regLabel, useGstin } from '@/components/GstinPicker'
import { AnnualLockBar, Gstr9 } from './Gstr9'
import { ItcReview } from './ItcReview'

type FileT = { id: number; kind: string; period: string | null; fy: string | null; gstin: string | null; source: string; filename: string
  warnings: string[]; replaced: boolean; created_at: string; registration?: string }
export type RecoT = { id: number; client_id: number; org_id: number; org_name: string | null; fy: string; gstin?: string; status: 'running' | 'ready' | 'partial' | 'failed'
  created_at: string; stats: Record<string, any>; job: { progress: number; message: string | null } | null }
type TableT = { code: string; title: string; about: string; sides: string[]; measures: { key: string; label: string }[]
  rows: { period: string; month: string; cells: (number | null)[][]; note: string }[]; total: (number | null)[][] }
type DetailT = { code: string; title: string; about: string; columns: { key: string; label: string; type: string }[]; rows: Record<string, any>[] }
type Heads = { cgst: number; sgst: number; igst: number }
type LineT = { no: string; key: string; text: string; total: boolean; value: Heads; computed?: Heads; changed?: boolean; note?: string; source?: string }
type RecoDetailT = RecoT & { annual_locked?: { by: string; at: string; reco_id: number | null }; result?: { months: { period: string; label: string }[]; tables: TableT[]; details: DetailT[]; annual_rows: LineT[]
  coverage: Record<string, Record<string, string | null>>; warnings: string[]; annual: { source: string; share: number }
  itc_ledgers?: { seen: string[]; used: string[]; mapped: boolean } } }

type IssueT = { level: 'warn' | 'info'; text: string }
type CheckT = { upload_id: number; filename: string; kind: string; period: string | null; source: string; label: string; take: boolean; issues: IssueT[] }
type CheckRes = { items: CheckT[]; skipped: { filename: string; reason: string }[] }
type RereadRes = { quiet: number; changed: string[]; failed: { filename: string; reason: string }[]; details: { id: number; filename: string; label: string; changes: string[]; warnings: string[] }[] }

function Modal({ title, children, onClose, actions }: { title: string; children: React.ReactNode; onClose: () => void; actions: React.ReactNode }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className="flex max-h-[85vh] w-full max-w-3xl flex-col rounded-lg border border-border bg-card shadow-xl">
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <h2 className="text-base font-semibold">{title}</h2>
          <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 py-3 text-sm">{children}</div>
        <div className="flex justify-end gap-2 border-t border-border px-4 py-3">{actions}</div>
      </div>
    </div>
  )
}

function Issue({ i }: { i: IssueT }) {
  return <div className={cn('flex items-start gap-1 text-xs', i.level === 'warn' ? 'text-[oklch(0.45_0.12_60)]' : 'text-muted-foreground')}>
    {i.level === 'warn' && <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />}<span>{i.text}</span></div>
}

const KINDS = [['GSTR1', 'GSTR-1'], ['GSTR1A', 'GSTR-1A'], ['GSTR3B', 'GSTR-3B'], ['GSTR2A', 'GSTR-2A'], ['GSTR2B', 'GSTR-2B']] as const
const EXT = ['.json', '.xlsx', '.xlsm', '.pdf', '.zip']
const MON = ['Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec', 'Jan', 'Feb', 'Mar']

function fyNow() { const d = new Date(); return d.getMonth() >= 3 ? d.getFullYear() : d.getFullYear() - 1 }
const fyLabel = (y: number) => `${y}-${String(y + 1).slice(2)}`
const months = (y: number) => MON.map((m, i) => ({ p: `${i >= 9 ? y + 1 : y}-${String(((i + 3) % 12) + 1).padStart(2, '0')}`, m }))
function summary(added: FileT[]) {
  const by: Record<string, number> = {}
  for (const f of added) if (f.fy) { const k = `${f.fy}|${f.kind}`; by[k] = (by[k] ?? 0) + 1 }
  const fys = [...new Set(Object.keys(by).map((k) => k.split('|')[0]))].sort().reverse()
  if (!fys.length) return ''
  return ': ' + fys.map((y) => KINDS.filter(([k]) => by[`${y}|${k}`]).map(([k, l]) => `${by[`${y}|${k}`]} month${by[`${y}|${k}`] === 1 ? '' : 's'} of ${l}`).join(', ') + ` for FY ${y}`).join('; ')
}
const num = (v: number | null | undefined) => (v === null || v === undefined ? '' : money(v))

function Status({ r }: { r: RecoT }) {
  if (r.status === 'running') return <Badge tone="info">Reading {r.job?.progress ?? 0}%</Badge>
  if (r.status === 'failed') return <Badge tone="low">Failed</Badge>
  if (r.status === 'partial') return <Badge tone="medium">Part read</Badge>
  return <Badge tone="high">Ready</Badge>
}

export function GstReturnsHome() {
  const { client, org, can } = useAuth()
  const qc = useQueryClient()
  const nav = useNavigate()
  const folder = useRef<HTMLInputElement>(null)
  const [pick, setPick] = useState<number | null>(null)
  const [msg, setMsg] = useState<{ added: FileT[]; skipped: { filename: string; reason: string }[] } | null>(null)
  const [err, setErr] = useState('')
  const [rereadMsg, setReread] = useState('')
  const [review, setReview] = useState<CheckRes | null>(null)
  const [ticks, setTicks] = useState<Set<number>>(new Set())
  const [rereadDry, setRereadDry] = useState<RereadRes | null>(null)
  const [gaps, setGaps] = useState<{ missing: string[]; warned: string[] } | null>(null)
  const [src, setSrc] = useState(() => { try { const v = localStorage.getItem('books-source') ?? ''; localStorage.removeItem('books-source'); return v } catch { return '' } })
  const books = useBooksFiles()
  const reg = useGstin(org?.id)
  const files = useQuery<FileT[]>({ queryKey: ['gst-returns', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/gst-returns`), enabled: !!org })
  const recos = useQuery<RecoT[]>({
    queryKey: ['gst-recos', client?.id], queryFn: () => api(`/api/clients/${client!.id}/gst-recos`), enabled: !!client,
    refetchInterval: (q) => (q.state.data?.some((r) => r.status === 'running') ? 1500 : false),
  })
  const upload = useMutation({
    mutationFn: (list: File[]) => {
      const form = new FormData()
      form.append('org_id', String(org!.id))
      list.forEach((f) => form.append('files', f))
      return api<CheckRes>(`/api/clients/${client!.id}/gst-returns/check`, { form })
    },
    onSuccess: (r) => {
      if (!r.items.length) { setMsg({ added: [], skipped: r.skipped }); return }
      setReview(r); setTicks(new Set(r.items.filter((x) => x.take).map((x) => x.upload_id)))
    },
    onError: (e: Error) => setErr(e.message),
  })
  const confirm = useMutation({
    mutationFn: () => api<{ added: FileT[]; skipped: { filename: string; reason: string }[] }>(`/api/clients/${client!.id}/gst-returns/confirm`,
      { body: { org_id: org!.id, upload_ids: review!.items.filter((x) => ticks.has(x.upload_id)).map((x) => x.upload_id) } }),
    onSuccess: (r) => {
      setMsg({ added: r.added, skipped: [...(review?.skipped ?? []), ...r.skipped] }); setReview(null)
      const ys = r.added.map((f) => (f.fy ? Number(f.fy.slice(0, 4)) : 0)).filter(Boolean)
      if (ys.length) setPick(Math.max(...ys))
      qc.invalidateQueries({ queryKey: ['gst-returns', org?.id] })
    },
    onError: (e: Error) => setErr(e.message),
  })
  const remove = useMutation({
    mutationFn: (id: number) => api(`/api/gst-returns/${id}`, { method: 'DELETE' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['gst-returns', org?.id] }),
  })
  const reread = useMutation({
    mutationFn: (apply: boolean) => api<RereadRes>(`/api/orgs/${org!.id}/gst-returns/reread?apply=${apply}`, { method: 'POST' }),
    onSuccess: (r, apply) => {
      setErr(''); setMsg(null)
      if (!apply) {
        if (r.changed.length || r.failed.length) setRereadDry(r)
        else if (r.quiet) reread.mutate(true)  // only bookkeeping, no amount or return changes: nothing to confirm
        else setReread('Read again: nothing changed.')
        return
      }
      setRereadDry(null)
      setReread(r.changed.length ? `${r.changed.length} file${r.changed.length === 1 ? '' : 's'} updated. Run the reconciliation again.` : 'Read again: nothing changed.')
      qc.invalidateQueries({ queryKey: ['gst-returns', org?.id] })
    },
    onError: (e: Error) => setErr(e.message),
  })
  const start = useMutation({
    mutationFn: () => api<RecoT>(`/api/clients/${client!.id}/gst-recos`, { body: { org_id: org!.id, fy: fyLabel(fy), source: sourceOf(src, books.data), gstin: reg.gstin } }),
    onSuccess: (r) => nav(`/gst/returns/${r.id}`),
    onError: (e: Error) => setErr(e.message),
  })
  const send = (list: File[]) => {
    const ok = list.filter((f) => EXT.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.'))
    if (!ok.length) { setErr('No returns in that selection: JSON, Excel, PDF or a zip of them.'); return }
    setErr(''); setMsg(null); upload.mutate(ok)
  }
  const dz = useDropzone({ multiple: true, onDrop: send, disabled: !can('compliance:prepare') })
  // the returns of the GSTIN picked (all of them for 'All GSTINs')
  const mine = useMemo(() => (files.data ?? []).filter((f) => reg.gstin === '*' || !f.registration || f.registration === reg.gstin), [files.data, reg.gstin])
  const grid = useMemo(() => {
    const g: Record<string, FileT> = {}
    for (const f of mine) if (!f.replaced && f.period) g[`${f.kind}:${f.period}`] = f
    return g
  }, [mine])
  const onFile = useMemo(() => new Set(mine.filter((f) => !f.replaced && f.fy).map((f) => Number(f.fy!.slice(0, 4)))), [mine])
  const main = useMemo(() => new Set(mine.filter((f) => !f.replaced && f.fy && ['GSTR1', 'GSTR1A', 'GSTR3B'].includes(f.kind))
    .map((f) => Number(f.fy!.slice(0, 4)))), [mine])
  // default: the latest year with a GSTR-1 or GSTR-3B (a GSTR-2B alone may be next year's, for late claims)
  const fy = pick ?? (main.size ? Math.max(...main) : onFile.size ? Math.max(...onFile) : fyNow() - 1)
  const setFy = setPick
  const years = [...new Set([...Array.from({ length: 5 }, (_, i) => fyNow() - i), ...onFile])].sort((a, b) => b - a)
  const noneForFy = !!files.data && !onFile.has(fy)
  const ms = [...months(fy), ...months(fy + 1).slice(0, 8)]
  const unknown = (files.data ?? []).filter((f) => !f.period)
  const askStart = () => {
    const missing: string[] = []
    for (const { p, m } of months(fy)) {
      const no = [['GSTR1', 'GSTR-1'], ['GSTR3B', 'GSTR-3B']].filter(([k]) => !grid[`${k}:${p}`]).map(([, l]) => l)
      if (!grid[`GSTR2B:${p}`] && !grid[`GSTR2A:${p}`]) no.push('GSTR-2A/2B')
      if (no.length) missing.push(`${m}-${p.slice(2, 4)}: ${no.join(', ')}`)
    }
    const warned = Object.values(grid).filter((f) => f.fy === fyLabel(fy) && f.warnings.length).map((f) => `${f.filename}: ${f.warnings.join('; ')}`)
    if (missing.length || warned.length) setGaps({ missing, warned })
    else start.mutate()
  }

  return (
    <div className="space-y-4">
      <Card>
        <CardHeader><CardTitle>Upload returns</CardTitle><span className="text-xs text-muted-foreground">{org?.name}</span></CardHeader>
        <CardContent className="space-y-3">
          <div {...dz.getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-6 text-center',
            dz.isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
            <input {...dz.getInputProps()} aria-label="Return files" />
            <UploadCloud className="h-7 w-7 text-muted-foreground" />
            <div className="text-sm font-medium">{upload.isPending ? 'Reading the returns…' : 'Drop the GSTR-1, GSTR-3B and GSTR-2A/2B files or a whole folder here'}</div>
            <div className="text-xs text-muted-foreground">JSON or Excel from the GST portal, or the portal PDF (GSTR-1, GSTR-3B), or a zip. Any months; each file's return and month are read from it.</div>
          </div>
          <div className="flex items-center gap-2">
            <input ref={folder} type="file" multiple webkitdirectory="" className="hidden" aria-label="Returns folder"
              onChange={(e) => { send(Array.from(e.target.files ?? [])); e.target.value = '' }} />
            <Button variant="outline" size="sm" disabled={!can('compliance:prepare') || upload.isPending} onClick={() => folder.current?.click()}><FolderOpen className="h-4 w-4" /> Choose a folder</Button>
          </div>
          {err && <p className="text-sm text-danger">{err}</p>}
          {msg && (
            <div className="space-y-1 text-xs">
              <div>Read {msg.added.length} return{msg.added.length === 1 ? '' : 's'}{summary(msg.added)}.</div>
              {msg.added.filter((f) => f.warnings.length).map((f) => <div key={f.id} className="text-[oklch(0.45_0.1_70)]">{f.filename}: {f.warnings.join('; ')}</div>)}
              {msg.skipped.map((s) => <div key={s.filename} className="text-danger">{s.filename}: {s.reason}</div>)}
            </div>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Returns on file</CardTitle>
          <div className="flex flex-wrap items-center gap-2">
          <GstinSelect state={reg} allowAll />
          <Select className="w-36" value={fy} onChange={(e) => setFy(Number(e.target.value))} aria-label="Financial year">
            {years.map((y) => <option key={y} value={y}>FY {fyLabel(y)}{onFile.has(y) ? ' ✓' : ''}</option>)}
          </Select>
          </div>
        </CardHeader>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-xs text-muted-foreground">
              <tr><th className="px-3 py-2 text-left font-medium">Return</th>{ms.map(({ p, m }, i) => <th key={p} className={cn('px-2 py-2 font-medium', i >= 12 && 'text-muted-foreground/60')}>{m}{i >= 12 ? ` ${p.slice(2, 4)}` : ''}</th>)}</tr>
            </thead>
            <tbody>
              {KINDS.map(([k, l]) => (
                <tr key={k} className="border-t border-border">
                  <td className="px-3 py-2 font-medium">{l}</td>
                  {ms.map(({ p }, i) => {
                    const f = grid[`${k}:${p}`]
                    return (
                      <td key={p} className={cn('px-2 py-2 text-center', i >= 12 && 'bg-muted/30')}>
                        {f ? <span title={`${f.filename} · ${f.source.toUpperCase()}${f.warnings.length ? ' · ' + f.warnings.join('; ') : ''}`}
                          className={cn('inline-flex items-center gap-0.5 rounded px-1 text-[11px]', f.warnings.length ? 'bg-warning/20' : 'bg-success/15')}>
                          <Check className="h-3 w-3" />{f.source === 'pdf' ? 'PDF' : f.source === 'excel' ? 'XLS' : 'JSON'}
                          {can('compliance:prepare') && <button className="ml-0.5 cursor-pointer opacity-50 hover:opacity-100" aria-label={`Remove ${f.filename}`} onClick={() => remove.mutate(f.id)}><X className="h-3 w-3" /></button>}
                        </span> : <span className="text-muted-foreground/40">·</span>}
                      </td>
                    )
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <CardContent className="space-y-2 pt-3">
          {reg.several && <p className="text-xs text-muted-foreground">{reg.gstin === '*'
            ? 'All GSTINs: the grid shows a month as on file when any GSTIN has it; the reconciliation adds every GSTIN\'s returns and books together. The ITC review and GSTR-9 are prepared GSTIN by GSTIN.'
            : `Returns and books of ${regLabel(reg.list, reg.gstin)} only: documents count under the GSTIN of the Zoho Location they are booked in; those with no location count under the main GSTIN.`}</p>}
          <p className="text-xs text-muted-foreground">The shaded months are April to November of the next year: their GSTR-2B shows this year's invoices claimed late (line 6 of the annual ITC statement).</p>
          {rereadMsg && <p className="text-xs">{rereadMsg}</p>}
          {noneForFy && <p className="text-xs text-danger">No returns uploaded for FY {fyLabel(fy)}.{onFile.size ? ` Returns on file are for FY ${[...onFile].sort((a, b) => b - a).map(fyLabel).join(', ')}: pick that year above.` : ' Upload them first.'}</p>}
          {unknown.length > 0 && <p className="text-xs text-danger">Month not known for: {unknown.map((f) => f.filename).join(', ')}. Put the month in the file name (e.g. GSTR3B_042025.pdf) and upload again.</p>}
          <div className="flex flex-wrap items-end gap-2">
            <BooksSource value={src} onChange={setSrc} />
            <Button disabled={!org || !can('compliance:prepare') || start.isPending || noneForFy} onClick={() => { setErr(''); askStart() }}>
              <Play className="h-4 w-4" /> {start.isPending ? 'Starting…' : `Reconcile FY ${fyLabel(fy)}${reg.several ? (reg.gstin === '*' ? ' · all GSTINs' : ` · ${reg.gstin}`) : ''}`}</Button>
            {(files.data?.length ?? 0) > 0 && can('compliance:prepare') && (
              <Button variant="outline" disabled={reread.isPending} onClick={() => reread.mutate(false)}
                title="Read the uploaded files again with the latest reader, without uploading them again">{reread.isPending ? 'Reading…' : 'Read GST returns again'}</Button>)}
            <span className="text-xs text-muted-foreground">Reads the year's invoices, credit notes, bills, expenses and vendor credits
              {sourceOf(src, books.data) === 'upload' ? ' from the books files uploaded under Books files.' : ' from Zoho (read only).'}</span>
          </div>
        </CardContent>
      </Card>

      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr><th className="px-4 py-2 font-medium">Year</th><th className="px-4 py-2 font-medium">Status</th><th className="px-4 py-2 font-medium">Run</th></tr>
          </thead>
          <tbody>
            {recos.data?.length === 0 && <tr><td colSpan={3} className="px-4 py-6 text-muted-foreground">No reconciliation run yet.</td></tr>}
            {recos.data?.map((r) => (
              <tr key={r.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-2.5 font-medium"><Link to={`/gst/returns/${r.id}`} className="hover:underline">FY {r.fy}</Link><div className="text-xs font-normal text-muted-foreground">{r.org_name}{reg.several && r.gstin ? ` · ${r.gstin === '*' ? 'All GSTINs' : r.gstin}` : ''}</div></td>
                <td className="px-4 py-2.5"><Status r={r} /></td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      {review && (
        <Modal title="Check the returns before they are kept" onClose={() => setReview(null)} actions={<>
          <Button variant="outline" onClick={() => setReview(null)}>Cancel</Button>
          <Button disabled={!ticks.size || confirm.isPending} onClick={() => confirm.mutate()}>{confirm.isPending ? 'Keeping…' : `Keep ${ticks.size} ticked`}</Button>
        </>}>
          <p className="mb-2 text-xs text-muted-foreground">Read {review.items.length} file{review.items.length === 1 ? '' : 's'}
            {review.items.some((x) => x.issues.some((i) => i.level === 'warn')) ? '. Some need a look (marked ⚠); untick any you don\'t want kept.' : '.'} Nothing is kept until you confirm.</p>
          <table className="w-full text-sm">
            <tbody>
              {review.items.map((x) => (
                <tr key={x.upload_id} className={cn('border-t border-border align-top', x.issues.some((i) => i.level === 'warn') && 'bg-warning/10')}>
                  <td className="w-8 py-2 pl-1"><input type="checkbox" aria-label={`Keep ${x.filename}`} checked={ticks.has(x.upload_id)}
                    onChange={(e) => { const t = new Set(ticks); if (e.target.checked) t.add(x.upload_id); else t.delete(x.upload_id); setTicks(t) }} /></td>
                  <td className="py-2 pr-3"><div className="font-medium">{x.label}</div><div className="text-xs text-muted-foreground">{x.filename} · {x.source.toUpperCase()}</div></td>
                  <td className="space-y-0.5 py-2">{x.issues.length ? x.issues.map((i, k) => <Issue key={k} i={i} />) : <span className="text-xs text-muted-foreground">No issues</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {review.skipped.length > 0 && <div className="mt-3 space-y-0.5 text-xs text-danger">{review.skipped.map((s) => <div key={s.filename}>Not read: {s.filename}: {s.reason}</div>)}</div>}
        </Modal>
      )}

      {rereadDry && (
        <Modal title="Read the GST returns again?" onClose={() => setRereadDry(null)} actions={<>
          <Button variant="outline" onClick={() => setRereadDry(null)}>Cancel</Button>
          <Button disabled={reread.isPending} onClick={() => reread.mutate(true)}>{reread.isPending ? 'Updating…' : `Update ${rereadDry.changed.length} file${rereadDry.changed.length === 1 ? '' : 's'}`}</Button>
        </>}>
          <p className="mb-2 text-xs text-muted-foreground">With the latest reader these files read differently. Nothing changes until you confirm.</p>
          <table className="w-full text-sm"><tbody>
            {rereadDry.details.map((d) => (
              <tr key={d.id} className="border-t border-border align-top">
                <td className="py-2 pr-3"><div className="font-medium">{d.label}</div><div className="text-xs text-muted-foreground">{d.filename}</div></td>
                <td className="space-y-0.5 py-2">{d.changes.map((c) => <Issue key={c} i={{ level: c.startsWith('was ') ? 'warn' : 'info', text: c }} />)}
                  {d.warnings.map((w) => <Issue key={w} i={{ level: 'warn', text: w }} />)}</td>
              </tr>
            ))}
          </tbody></table>
          {rereadDry.failed.length > 0 && <div className="mt-3 space-y-0.5 text-xs text-danger">{rereadDry.failed.map((s) => <div key={s.filename}>Couldn't read {s.filename}: {s.reason}</div>)}</div>}
        </Modal>
      )}

      {gaps && (
        <Modal title={`Reconcile FY ${fyLabel(fy)}?`} onClose={() => setGaps(null)} actions={<>
          <Button variant="outline" onClick={() => setGaps(null)}>Cancel</Button>
          <Button disabled={start.isPending} onClick={() => { setGaps(null); start.mutate() }}>Reconcile anyway</Button>
        </>}>
          {gaps.missing.length > 0 && <>
            <p className="mb-1 font-medium">Not uploaded for these months</p>
            <p className="mb-1 text-xs text-muted-foreground">Those months show the books only, and every amount in them will appear as a difference.</p>
            <ul className="mb-3 list-disc space-y-0.5 pl-5 text-xs">{gaps.missing.map((m) => <li key={m}>{m}</li>)}</ul>
          </>}
          {gaps.warned.length > 0 && <>
            <p className="mb-1 font-medium">Returns with a warning</p>
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-[oklch(0.45_0.12_60)]">{gaps.warned.map((m) => <li key={m}>{m}</li>)}</ul>
          </>}
        </Modal>
      )}
    </div>
  )
}

// ---- one reconciliation -----------------------------------------------------------------------
export function GstRecoPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [params] = useSearchParams()
  const [tab, setTab] = useState(params.get('tab') ?? 'annual')
  const [mapOpen, setMapOpen] = useState(false)
  const [err, setErr] = useState('')
  const q = useQuery<RecoDetailT>({ queryKey: ['gst-reco', id], queryFn: () => api(`/api/gst-recos/${id}`),
    refetchInterval: (s) => (s.state.data?.status === 'running' ? 1500 : false) })
  const rerun = useMutation({
    mutationFn: () => api<RecoT>(`/api/clients/${q.data!.client_id}/gst-recos`, { body: { org_id: q.data!.org_id, fy: q.data!.fy, source: q.data!.stats?.source, gstin: q.data!.gstin ?? '' } }),
    onSuccess: (r) => nav(`/gst/returns/${r.id}`), onError: (e: Error) => setErr(e.message),
  })
  const del = useMutation({
    mutationFn: () => api(`/api/gst-recos/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['gst-recos'] }); nav('/gst/returns') }, onError: (e: Error) => setErr(e.message),
  })
  const r = q.data
  if (!r) return <p className="text-sm text-muted-foreground">Loading…</p>
  const res = r.result
  const items = [{ value: 'annual', label: 'Annual ITC' }, { value: 'itc', label: 'ITC review' }, { value: 'gstr9', label: 'GSTR-9 / 9C' }, ...(res?.tables ?? []).map((t) => ({ value: t.code, label: t.title })),
    ...(res?.details ?? []).map((d) => ({ value: d.code, label: d.title, count: d.rows.length }))]
  const table = res?.tables.find((t) => t.code === tab)
  const detail = res?.details.find((d) => d.code === tab)

  return (
    <div className="mx-auto max-w-[90rem] space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/gst/returns" className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3 w-3" /> Returns vs books</Link>
          <h1 className="text-xl font-semibold">GST returns vs books · FY {r.fy}</h1>
          <p className="text-sm text-muted-foreground">{r.org_name}{r.gstin ? ` · ${r.gstin === '*' ? 'All GSTINs' : `GSTIN ${r.gstin}`}` : ''} · {r.stats?.source === 'upload' ? 'books from the uploaded files' : 'books read from Zoho'} {fmtDateTime(r.created_at)}</p>
        </div>
        <div className="flex gap-2">
          {r.status !== 'running' && can('compliance:prepare') && <Button variant="outline" disabled={rerun.isPending} onClick={() => rerun.mutate()}><Play className="h-4 w-4" /> Run again</Button>}
          {res && <Button onClick={() => download(`/api/gst-recos/${r.id}/excel`, `GST returns vs books FY ${r.fy}.xlsx`).catch((e) => setErr(e.message))}><Download className="h-4 w-4" /> Download Excel</Button>}
        </div>
      </div>
      {err && <p className="text-sm text-danger">{err}</p>}
      {r.status === 'running' && (
        <Card><CardContent className="space-y-2 p-4">
          <div className="text-sm">{r.job?.message ?? 'Starting…'}</div>
          <div className="h-2 overflow-hidden rounded bg-muted"><div className="h-full bg-primary transition-all" style={{ width: `${r.job?.progress ?? 0}%` }} /></div>
        </CardContent></Card>
      )}
      {r.status === 'failed' && <Card><CardContent className="p-4 text-sm text-danger">It failed: {r.stats.error ?? r.job?.message}</CardContent></Card>}
      {(r.status === 'partial' || (res?.warnings.length ?? 0) > 0) && (
        <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div className="space-y-0.5">
            {r.status === 'partial' && <div>Not every document could be read from Zoho ({r.stats.pending} still to read: {r.stats.stopped}). Run again later; what was read is kept.</div>}
            {res?.warnings.map((w) => <div key={w}>{w}
              {w.startsWith('ITC: GSTR-3B vs Books') && <button className="ml-2 cursor-pointer font-medium text-primary underline"
                onClick={() => { setTab('itc_books'); setMapOpen(true) }}>Map ITC ledgers</button>}</div>)}
          </div>
        </div>
      )}
      {res && (
        <>
          <Tabs value={tab} onChange={setTab} items={items} />
          {tab === 'annual' && <Annual r={r} />}
          {(tab === 'itc' || tab === 'gstr9') && r.gstin === '*' && <Card><CardContent className="p-4 text-sm text-muted-foreground">The ITC review and GSTR-9 / 9C are prepared GSTIN by GSTIN. Pick one GSTIN under Returns on file and reconcile it.</CardContent></Card>}
          {tab === 'itc' && r.gstin !== '*' && <ItcReview orgId={r.org_id} fy={r.fy} gstin={r.gstin ?? ''} onRerun={r.status === 'running' ? undefined : () => rerun.mutate()} />}
          {tab === 'gstr9' && r.gstin !== '*' && <Gstr9 orgId={r.org_id} fy={r.fy} gstin={r.gstin ?? ''} onReview={() => setTab('itc')} />}
          {(tab === 'itc_books' || tab === 'itc_net_parts') && r.gstin !== '*' &&
            <ItcLedgerMap orgId={r.org_id} gstin={r.gstin ?? ''} used={res.itc_ledgers?.used ?? []} open={mapOpen} setOpen={setMapOpen}
              canEdit={can('compliance:prepare')} onRerun={r.status === 'running' ? undefined : () => rerun.mutate()} />}
          {table && <MonthTable t={table} />}
          {detail && <Detail d={detail} />}
        </>
      )}
      {r.status !== 'running' && can('compliance:prepare') && (
        <div className="flex justify-end"><button className="cursor-pointer text-xs text-muted-foreground hover:text-danger" onClick={() => del.mutate()}>Delete this reconciliation</button></div>
      )}
    </div>
  )
}

type ItcLedgerT = { name: string; head: string | null; auto: string | null; looks_itc: boolean }
const HEADS: [string, string][] = [['cgst', 'CGST'], ['sgst', 'SGST / UTGST'], ['igst', 'IGST'], ['cess', 'Cess']]

/** Which ledgers are the books' ITC ledgers, head by head, for this GSTIN. Without a saved mapping they count by their names. */
function ItcLedgerMap({ orgId, gstin, used, open, setOpen, canEdit, onRerun }: { orgId: number; gstin: string; used: string[]; open: boolean
  setOpen: (v: boolean) => void; canEdit: boolean; onRerun?: () => void }) {
  const qc = useQueryClient()
  const key = ['itc-ledgers', orgId, gstin]
  const q = useQuery<{ gstin: string; mapped: boolean; ledgers: ItcLedgerT[] }>({ queryKey: key, enabled: open,
    queryFn: () => api(`/api/orgs/${orgId}/itc-ledgers?gstin=${encodeURIComponent(gstin)}`) })
  const [pick, setPick] = useState<Record<string, string> | null>(null)
  const [saved, setSaved] = useState(false)
  const [err, setErr] = useState('')
  const cur = pick ?? Object.fromEntries((q.data?.ledgers ?? []).map((l) => [l.name, l.head ?? '']))
  const save = useMutation({
    mutationFn: (reset: boolean) => {
      const body: Record<string, string | string[]> = { gstin, cgst: [], sgst: [], igst: [], cess: [], setoff: [] }
      if (!reset) for (const [n, h] of Object.entries(cur)) if (h) (body[h] as string[]).push(n)
      return api(`/api/orgs/${orgId}/itc-ledgers`, { method: 'PUT', body })
    },
    onSuccess: (d) => { qc.setQueryData(key, d); setPick(null); setSaved(true); setErr('') }, onError: (e: Error) => setErr(e.message),
  })
  return (
    <Card>
      <CardContent className="space-y-2 p-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div><span className="font-medium">ITC ledgers: </span>
            <span className="text-muted-foreground">{used.length ? used.join(', ') : 'none used in this run (the books side is the ITC on documents)'}</span></div>
          <Button variant="outline" size="sm" onClick={() => setOpen(!open)}>{open ? 'Close' : 'Map ITC ledgers'}</Button>
        </div>
        {open && (q.isLoading ? <p className="text-xs text-muted-foreground">Loading…</p> : (
          <div className="space-y-2">
            <p className="text-xs text-muted-foreground">Pick the head each ledger counts under; several ledgers may go to one head and are added together.
              Mark output tax and GST payable ledgers as set-off ledgers: a journal that debits one while crediting ITC uses ITC to pay tax, and those credits are left out.
              {q.data?.mapped ? ' This GSTIN has a saved mapping: only the ledgers picked here count.' : ' Nothing is saved yet: ledgers count by their names (Input CGST, Input SGST, …).'}
              {' '}The list comes from the synced chart of accounts, the uploaded ITC ledger files and the last run's Zoho chart of accounts.</p>
            {(q.data?.ledgers.length ?? 0) === 0 ? <p className="text-xs">No GST ledgers known yet: upload the ITC ledger file, or, with Zoho connected, sync the chart of accounts.</p> : (
              <table className="text-sm">
                <tbody>
                  {q.data!.ledgers.map((l) => (
                    <tr key={l.name} className="border-t border-border">
                      <td className="py-1 pr-3">{l.name}{l.looks_itc && !cur[l.name] && <span className="ml-2 text-xs text-[oklch(0.45_0.12_60)]">looks like ITC, not counted</span>}</td>
                      <td className="py-1"><Select aria-label={`Head for ${l.name}`} value={cur[l.name] ?? ''} disabled={!canEdit}
                        onChange={(e) => { setPick({ ...cur, [l.name]: e.target.value }); setSaved(false) }}>
                        <option value="">Not an ITC ledger</option>
                        {HEADS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                        <option value="setoff">Output / GST payable (set-off) ledger</option>
                      </Select></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {err && <p className="text-xs text-danger">{err}</p>}
            {canEdit && <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" disabled={save.isPending || !pick} onClick={() => save.mutate(false)}>Save mapping</Button>
              {q.data?.mapped && <Button size="sm" variant="outline" disabled={save.isPending} onClick={() => save.mutate(true)}>Go back to matching by name</Button>}
              {saved && <span className="text-xs text-muted-foreground">Saved. {onRerun && <button className="cursor-pointer font-medium text-primary underline" onClick={onRerun}>Run again</button>} to use it.</span>}
            </div>}
          </div>
        ))}
      </CardContent>
    </Card>
  )
}

function MonthTable({ t }: { t: TableT }) {
  const sides = t.sides
  return (
    <Card>
      <CardHeader className="flex-col items-start gap-1"><CardTitle>{t.title}</CardTitle><p className="text-xs font-normal text-muted-foreground">{t.about}</p></CardHeader>
      <div className="overflow-x-auto">
        <table className="w-full text-sm tabular-nums">
          <thead className="bg-muted/60 text-xs text-muted-foreground">
            <tr>
              <th rowSpan={sides.length > 1 ? 2 : 1} className="px-3 py-2 text-left font-medium">Month</th>
              {t.measures.map((m) => <th key={m.key} colSpan={sides.length} className="border-l border-border px-3 py-1.5 text-center font-medium">{m.label}</th>)}
              <th rowSpan={sides.length > 1 ? 2 : 1} className="px-3 py-2 text-left font-medium">Note</th>
            </tr>
            {sides.length > 1 && (
              <tr>{t.measures.flatMap((m) => sides.map((s, i) => <th key={`${m.key}-${s}`} className={cn('whitespace-nowrap px-3 py-1 text-right font-normal', i === 0 && 'border-l border-border')}>{s}</th>))}</tr>
            )}
          </thead>
          <tbody>
            {[...t.rows, { period: 'total', month: 'Total', cells: t.total, note: '' }].map((row) => (
              <tr key={row.period} className={cn('border-t border-border', row.period === 'total' && 'bg-muted/50 font-semibold')}>
                <td className="whitespace-nowrap px-3 py-1.5">{row.month}</td>
                {row.cells.flatMap((cs, mi) => cs.map((v, i) => {
                  const diff = sides[i] === 'Difference'
                  return <td key={`${mi}-${i}`} className={cn('whitespace-nowrap px-3 py-1.5 text-right', i === 0 && 'border-l border-border', diff && 'bg-danger/5',
                    diff && v !== null && Math.abs(v) > 1 && 'font-semibold text-danger')}>{num(v)}</td>
                }))}
                <td className="whitespace-nowrap px-3 py-1.5 text-xs text-muted-foreground">{row.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function Detail({ d }: { d: DetailT }) {
  return (
    <Card>
      <CardHeader className="flex-col items-start gap-1"><CardTitle>{d.title}</CardTitle><p className="text-xs font-normal text-muted-foreground">{d.about}</p></CardHeader>
      <div className="max-h-[36rem] overflow-auto">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-muted text-left text-xs text-muted-foreground">
            <tr>{d.columns.map((c) => <th key={c.key} className={cn('whitespace-nowrap px-3 py-2 font-medium', c.type === 'money' && 'text-right')}>{c.label}</th>)}</tr>
          </thead>
          <tbody>
            {d.rows.length === 0 && <tr><td colSpan={d.columns.length} className="px-3 py-6 text-muted-foreground">No differences.</td></tr>}
            {d.rows.map((row, i) => (
              <tr key={i} className="border-t border-border">
                {d.columns.map((c) => <td key={c.key} className={cn('px-3 py-1.5', c.type === 'money' ? 'whitespace-nowrap text-right tabular-nums' : c.key === 'party' || c.key === 'name' ? 'min-w-[10rem]' : 'whitespace-nowrap',
                  c.key === 'status' && 'font-medium')}>{c.type === 'money' ? num(row[c.key]) : c.type === 'date' ? fmtDate(row[c.key]) : row[c.key] ?? ''}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function Annual({ r }: { r: RecoDetailT }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const [edit, setEdit] = useState<string | null>(null)
  const [form, setForm] = useState({ cgst: '', sgst: '', igst: '', note: '' })
  const [err, setErr] = useState('')
  const save = useMutation({
    mutationFn: (lines: Record<string, any>) => api<RecoDetailT>(`/api/gst-recos/${r.id}/annual`, { method: 'PUT', body: { lines } }),
    onSuccess: (n) => { qc.setQueryData(['gst-reco', String(r.id)], n); setEdit(null); setErr('') },
    onError: (e: Error) => setErr(e.message),
  })
  const rows = r.result!.annual_rows
  const locked = !!r.annual_locked
  const open = (l: LineT) => { setEdit(l.key); setErr(''); setForm({ cgst: String(l.value.cgst), sgst: String(l.value.sgst), igst: String(l.value.igst), note: l.note ?? '' }) }
  return (
    <div className="space-y-3">
    {r.gstin !== '*' && <AnnualLockBar orgId={r.org_id} fy={r.fy} gstin={r.gstin ?? ''} />}
    <Card>
      <CardHeader className="flex-col items-start gap-1">
        <CardTitle>GST – ITC Reconciliation for FY {r.fy}</CardTitle>
        <p className="text-xs font-normal text-muted-foreground">Lines 1, 2, 6 and 7 come from {r.result!.annual.source.replace('GSTR', 'GSTR-')}; 3, 4, 5, 11 and 12 from GSTR-3B; 8 to 10 are worked out on the books. Change any line with the pencil; the reason is kept and shown in the Excel.</p>
      </CardHeader>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-xs text-muted-foreground">
            <tr><th className="px-3 py-2 text-left font-medium">Sl. No.</th><th className="px-3 py-2 text-left font-medium">Particulars</th>
              <th className="px-3 py-2 text-right font-medium">CGST (₹)</th><th className="px-3 py-2 text-right font-medium">SGST (₹)</th><th className="px-3 py-2 text-right font-medium">IGST (₹)</th><th className="w-10" /></tr>
          </thead>
          <tbody>
            {rows.map((l) => (
              <tr key={l.key} className={cn('border-t border-border align-top', l.total && 'bg-muted/50 font-semibold')}>
                <td className="px-3 py-2">{l.no}</td>
                <td className="px-3 py-2">{l.text}
                  {!l.total && <div className="text-xs font-normal text-muted-foreground">{l.changed ? <span className="text-[oklch(0.45_0.1_70)]">Changed: {l.note} (worked out: {money(l.computed!.cgst)} / {money(l.computed!.sgst)} / {money(l.computed!.igst)})</span> : l.source}</div>}
                  {edit === l.key && (
                    <div className="mt-2 space-y-2 rounded-md border border-border bg-card p-2 font-normal">
                      <div className="flex flex-wrap gap-2">
                        {(['cgst', 'sgst', 'igst'] as const).map((h) => (
                          <div key={h} className="w-36"><Label>{h.toUpperCase()}</Label><Input type="number" step="0.01" value={form[h]} onChange={(e) => setForm({ ...form, [h]: e.target.value })} /></div>
                        ))}
                      </div>
                      <div><Label>Why</Label><Input value={form.note} placeholder="e.g. as per the Rule 42 working" onChange={(e) => setForm({ ...form, note: e.target.value })} /></div>
                      {err && <p className="text-xs text-danger">{err}</p>}
                      <div className="flex gap-2">
                        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate({ [l.key]: { cgst: Number(form.cgst || 0), sgst: Number(form.sgst || 0), igst: Number(form.igst || 0), note: form.note } })}>Save</Button>
                        {l.changed && <Button size="sm" variant="outline" onClick={() => save.mutate({ [l.key]: null })}>Use the worked-out figure</Button>}
                        <Button size="sm" variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
                      </div>
                    </div>
                  )}
                </td>
                {(['cgst', 'sgst', 'igst'] as const).map((h) => <td key={h} className={cn('whitespace-nowrap px-3 py-2 text-right tabular-nums', l.key === 'C' && l.value[h] !== 0 && (l.value[h] > 0 ? 'text-danger' : 'text-[oklch(0.45_0.1_70)]'))}>{money(l.value[h])}</td>)}
                <td className="px-2 py-2">{!l.total && !locked && can('compliance:prepare') && edit !== l.key && <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Change line ${l.no}`} onClick={() => open(l)}><Pencil className="h-3.5 w-3.5" /></button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
    </div>
  )
}


