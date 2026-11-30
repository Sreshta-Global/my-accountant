import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, ArrowLeft, Check, Download, FolderOpen, Pencil, Play, UploadCloud, X } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'

type FileT = { id: number; kind: string; period: string | null; fy: string | null; gstin: string | null; source: string; filename: string
  warnings: string[]; replaced: boolean; created_at: string }
type RecoT = { id: number; client_id: number; org_id: number; org_name: string | null; fy: string; status: 'running' | 'ready' | 'partial' | 'failed'
  created_at: string; stats: Record<string, any>; job: { progress: number; message: string | null } | null }
type TableT = { code: string; title: string; about: string; sides: string[]; measures: { key: string; label: string }[]
  rows: { period: string; month: string; cells: (number | null)[][]; note: string }[]; total: (number | null)[][] }
type DetailT = { code: string; title: string; about: string; columns: { key: string; label: string; type: string }[]; rows: Record<string, any>[] }
type Heads = { cgst: number; sgst: number; igst: number }
type LineT = { no: string; key: string; text: string; total: boolean; value: Heads; computed?: Heads; changed?: boolean; note?: string; source?: string }
type RecoDetailT = RecoT & { result?: { months: { period: string; label: string }[]; tables: TableT[]; details: DetailT[]; annual_rows: LineT[]
  coverage: Record<string, Record<string, string | null>>; warnings: string[]; annual: { source: string; share: number } } }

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
      return api<{ added: FileT[]; skipped: { filename: string; reason: string }[] }>(`/api/clients/${client!.id}/gst-returns`, { form })
    },
    onSuccess: (r) => {
      setMsg(r)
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
    mutationFn: () => api<{ changed: string[]; failed: { filename: string; reason: string }[] }>(`/api/orgs/${org!.id}/gst-returns/reread`, { method: 'POST' }),
    onSuccess: (r) => {
      setErr(''); setMsg(null)
      setReread(r.changed.length || r.failed.length
        ? `${r.changed.length} file${r.changed.length === 1 ? '' : 's'} read differently now${r.failed.length ? `; couldn't read ${r.failed.map((f) => f.filename).join(', ')}` : ''}. Run the reconciliation again.`
        : 'Read again: nothing changed.')
      qc.invalidateQueries({ queryKey: ['gst-returns', org?.id] })
    },
    onError: (e: Error) => setErr(e.message),
  })
  const start = useMutation({
    mutationFn: () => api<RecoT>(`/api/clients/${client!.id}/gst-recos`, { body: { org_id: org!.id, fy: fyLabel(fy) } }),
    onSuccess: (r) => nav(`/audit/returns/${r.id}`),
    onError: (e: Error) => setErr(e.message),
  })
  const send = (list: File[]) => {
    const ok = list.filter((f) => EXT.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.'))
    if (!ok.length) { setErr('No returns in that selection: JSON, Excel, PDF or a zip of them.'); return }
    setErr(''); setMsg(null); upload.mutate(ok)
  }
  const dz = useDropzone({ multiple: true, onDrop: send, disabled: !can('compliance:prepare') })
  const grid = useMemo(() => {
    const g: Record<string, FileT> = {}
    for (const f of files.data ?? []) if (!f.replaced && f.period) g[`${f.kind}:${f.period}`] = f
    return g
  }, [files.data])
  const onFile = useMemo(() => new Set((files.data ?? []).filter((f) => !f.replaced && f.fy).map((f) => Number(f.fy!.slice(0, 4)))), [files.data])
  const fy = pick ?? (onFile.size ? Math.max(...onFile) : fyNow() - 1)
  const setFy = setPick
  const years = [...new Set([...Array.from({ length: 5 }, (_, i) => fyNow() - i), ...onFile])].sort((a, b) => b - a)
  const noneForFy = !!files.data && !onFile.has(fy)
  const ms = [...months(fy), ...months(fy + 1).slice(0, 8)]
  const unknown = (files.data ?? []).filter((f) => !f.period)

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
          <Select className="w-36" value={fy} onChange={(e) => setFy(Number(e.target.value))} aria-label="Financial year">
            {years.map((y) => <option key={y} value={y}>FY {fyLabel(y)}{onFile.has(y) ? ' ✓' : ''}</option>)}
          </Select>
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
          <p className="text-xs text-muted-foreground">The shaded months are April to November of the next year: their GSTR-2B shows this year's invoices claimed late (line 6 of the annual ITC statement).</p>
          {rereadMsg && <p className="text-xs">{rereadMsg}</p>}
          {noneForFy && <p className="text-xs text-danger">No returns uploaded for FY {fyLabel(fy)}.{onFile.size ? ` Returns on file are for FY ${[...onFile].sort((a, b) => b - a).map(fyLabel).join(', ')}: pick that year above.` : ' Upload them first.'}</p>}
          {unknown.length > 0 && <p className="text-xs text-danger">Month not known for: {unknown.map((f) => f.filename).join(', ')}. Put the month in the file name (e.g. GSTR3B_042025.pdf) and upload again.</p>}
          <div className="flex items-center gap-2">
            <Button disabled={!org || !can('compliance:prepare') || start.isPending || noneForFy} onClick={() => { setErr(''); start.mutate() }}>
              <Play className="h-4 w-4" /> {start.isPending ? 'Starting…' : `Reconcile FY ${fyLabel(fy)}`}</Button>
            {(files.data?.length ?? 0) > 0 && can('compliance:prepare') && (
              <Button variant="outline" disabled={reread.isPending} onClick={() => reread.mutate()}
                title="Read the uploaded files again with the latest reader, without uploading them again">{reread.isPending ? 'Reading…' : 'Read the files again'}</Button>)}
            <span className="text-xs text-muted-foreground">Reads the year's invoices, credit notes, bills, expenses and vendor credits from Zoho (read only).</span>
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
                <td className="px-4 py-2.5 font-medium"><Link to={`/audit/returns/${r.id}`} className="hover:underline">FY {r.fy}</Link><div className="text-xs font-normal text-muted-foreground">{r.org_name}</div></td>
                <td className="px-4 py-2.5"><Status r={r} /></td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(r.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

// ---- one reconciliation -----------------------------------------------------------------------
export function GstRecoPage() {
  const { id } = useParams()
  const { can } = useAuth()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [tab, setTab] = useState('annual')
  const [err, setErr] = useState('')
  const q = useQuery<RecoDetailT>({ queryKey: ['gst-reco', id], queryFn: () => api(`/api/gst-recos/${id}`),
    refetchInterval: (s) => (s.state.data?.status === 'running' ? 1500 : false) })
  const rerun = useMutation({
    mutationFn: () => api<RecoT>(`/api/clients/${q.data!.client_id}/gst-recos`, { body: { org_id: q.data!.org_id, fy: q.data!.fy } }),
    onSuccess: (r) => nav(`/audit/returns/${r.id}`), onError: (e: Error) => setErr(e.message),
  })
  const del = useMutation({
    mutationFn: () => api(`/api/gst-recos/${id}`, { method: 'DELETE' }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['gst-recos'] }); nav('/audit') }, onError: (e: Error) => setErr(e.message),
  })
  const r = q.data
  if (!r) return <p className="text-sm text-muted-foreground">Loading…</p>
  const res = r.result
  const items = [{ value: 'annual', label: 'Annual ITC' }, ...(res?.tables ?? []).map((t) => ({ value: t.code, label: t.title })),
    ...(res?.details ?? []).map((d) => ({ value: d.code, label: d.title, count: d.rows.length }))]
  const table = res?.tables.find((t) => t.code === tab)
  const detail = res?.details.find((d) => d.code === tab)

  return (
    <div className="mx-auto max-w-[90rem] space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <Link to="/audit" className="mb-1 inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"><ArrowLeft className="h-3 w-3" /> Audit</Link>
          <h1 className="text-xl font-semibold">GST returns vs books · FY {r.fy}</h1>
          <p className="text-sm text-muted-foreground">{r.org_name} · books read from Zoho {fmtDateTime(r.created_at)}</p>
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
            {res?.warnings.map((w) => <div key={w}>{w}</div>)}
          </div>
        </div>
      )}
      {res && (
        <>
          <Tabs value={tab} onChange={setTab} items={items} />
          {tab === 'annual' && <Annual r={r} />}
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
  const open = (l: LineT) => { setEdit(l.key); setErr(''); setForm({ cgst: String(l.value.cgst), sgst: String(l.value.sgst), igst: String(l.value.igst), note: l.note ?? '' }) }
  return (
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
                <td className="px-2 py-2">{!l.total && can('compliance:prepare') && edit !== l.key && <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Change line ${l.no}`} onClick={() => open(l)}><Pencil className="h-3.5 w-3.5" /></button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}


