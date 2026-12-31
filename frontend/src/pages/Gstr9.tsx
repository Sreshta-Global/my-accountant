import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Circle, Download, Lock, Pencil, Unlock } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDateTime, money } from '@/lib/utils'

type V = { taxable: number; cgst: number; sgst: number; igst: number; cess: number }
type Row = { code: string; text: string; kind: 'head' | 'worked' | 'entry' | 'total'; amount?: boolean; value: V; computed: V; changed: boolean
  note: string; by?: string; source: string }
type HsnRow = { hsn: string; desc: string; uqc: string; qty: number; rate: number; taxable: number; cgst: number; sgst: number; igst: number; cess: number }
type HsnT = { rows: HsnRow[]; source: string; books: HsnRow[] }
type Out = { fy: string; approvals: Record<string, { by: string; at: string }>; missing: string[]; can_unlock: boolean
  gstr9?: Row[]; gstr9c?: Row[]; hsn?: { '17': HsnT; '18': HsnT }; warnings?: string[]; have?: Record<string, number>
  locked?: { by: string; at: string; reco_id: number | null }; newer_run?: number }

/** Finalise and lock the year's whole annual working (annual ITC, GSTR-9, 9C), unlock it (firm admin, with a reason), and download
 * every working in one Excel. Shown on the Annual ITC and GSTR-9 / 9C tabs. */
export function AnnualLockBar({ orgId, fy, gstin = '' }: { orgId: number; fy: string; gstin?: string }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const key = ['gstr9', orgId, fy, gstin]
  const g = `&gstin=${encodeURIComponent(gstin)}`
  const q = useQuery<Out>({ queryKey: key, queryFn: () => api(`/api/orgs/${orgId}/gstr9?fy=${fy}${g}`) })
  const [err, setErr] = useState('')
  const [reason, setReason] = useState<string | null>(null)
  const done = (o: Out) => {
    qc.setQueryData(key, o); setErr(''); setReason(null)
    qc.invalidateQueries({ queryKey: ['gst-reco'] }); qc.invalidateQueries({ queryKey: ['itc-review'] })
  }
  const lock = useMutation({ mutationFn: () => api<Out>(`/api/orgs/${orgId}/annual-working/lock`, { body: { fy, gstin } }), onSuccess: done, onError: (e: Error) => setErr(e.message) })
  const unlock = useMutation({ mutationFn: () => api<Out>(`/api/orgs/${orgId}/annual-working/unlock`, { body: { fy, gstin, reason: reason ?? '' } }), onSuccess: done, onError: (e: Error) => setErr(e.message) })
  const o = q.data
  if (!o) return null
  const xl = () => download(`/api/orgs/${orgId}/annual-working/excel?fy=${fy}${g}`, `Annual GST working ${gstin ? gstin + ' ' : ''}FY ${fy}${o.locked ? '' : ' DRAFT'}.xlsx`).catch((e) => setErr(e.message))
  return (
    <div className={cn('space-y-2 rounded-md border p-3 text-sm', o.locked ? 'border-[oklch(0.75_0.1_150)] bg-[oklch(0.97_0.03_150)]' : 'border-border bg-card')}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          {o.locked ? <><Lock className="h-4 w-4 text-[oklch(0.5_0.13_150)]" /> <span><b>Locked</b> by {o.locked.by}, {fmtDateTime(o.locked.at)}{o.locked.reco_id ? ` · from Returns vs books run #${o.locked.reco_id}` : ''}. The annual ITC statement, GSTR-9 and 9C show the locked figures.</span></>
            : <span>Annual working <b>not locked</b>: figures follow the latest run and approvals. {o.missing.length ? `To lock: ${o.missing.join('; ')}.` : 'Lock it once the figures are final.'}</span>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={xl}><Download className="h-4 w-4" /> All workings (Excel{o.locked ? '' : ', draft'})</Button>
          {!o.locked && can('compliance:approve') && <Button size="sm" disabled={!!o.missing.length || lock.isPending} onClick={() => lock.mutate()}><Lock className="h-4 w-4" /> Finalise and lock</Button>}
          {o.locked && o.can_unlock && reason === null && <Button size="sm" variant="ghost" onClick={() => setReason('')}><Unlock className="h-4 w-4" /> Unlock</Button>}
        </div>
      </div>
      {o.locked && o.newer_run && <p className="text-xs text-[oklch(0.45_0.1_70)]">Run #{o.newer_run} is newer than the locked working; it doesn't change the locked figures.</p>}
      {reason !== null && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="min-w-72 flex-1"><Label>Why unlock?</Label><Input value={reason} placeholder="e.g. supplier amendment received after lock" onChange={(e) => setReason(e.target.value)} /></div>
          <Button size="sm" disabled={!reason.trim() || unlock.isPending} onClick={() => unlock.mutate()}>Unlock</Button>
          <Button size="sm" variant="ghost" onClick={() => setReason(null)}>Cancel</Button>
        </div>
      )}
      {err && <p className="text-danger">{err}</p>}
    </div>
  )
}
const COLS = ['taxable', 'cgst', 'sgst', 'igst', 'cess'] as const
const LABEL: Record<string, string> = { taxable: 'Value', cgst: 'Central tax', sgst: 'State/UT tax', igst: 'Integrated tax', cess: 'Cess' }

export function Gstr9({ orgId, fy, gstin = '', only, onReview }: { orgId: number; fy: string; gstin?: string; /** just this form, on its own page */ only?: 'gstr9' | 'gstr9c'; onReview: () => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const key = ['gstr9', orgId, fy, gstin]
  const g = `&gstin=${encodeURIComponent(gstin)}`
  const q = useQuery<Out>({ queryKey: key, queryFn: () => api(`/api/orgs/${orgId}/gstr9?fy=${fy}${g}`) })
  const [form, setForm] = useState<'gstr9' | 'gstr9c' | 'hsn'>(only ?? 'gstr9')
  const [err, setErr] = useState('')
  const done = (o: Out) => { qc.setQueryData(key, o); setErr('') }
  const approve = useMutation({ mutationFn: () => api<Out>(`/api/orgs/${orgId}/gstr1-approval`, { body: { fy, gstin } }), onSuccess: done, onError: (e: Error) => setErr(e.message) })
  const unlock = useMutation({ mutationFn: () => api<Out>(`/api/orgs/${orgId}/gstr1-approval?fy=${fy}${g}`, { method: 'DELETE' }), onSuccess: done, onError: (e: Error) => setErr(e.message) })
  const o = q.data
  if (q.error) return <p className="text-sm text-danger">{(q.error as Error).message}</p>
  if (!o) return <p className="text-sm text-muted-foreground">Loading…</p>
  const step = (ok: boolean, text: React.ReactNode) => (
    <div className="flex items-start gap-2">{ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 text-[oklch(0.5_0.13_150)]" /> : <Circle className="mt-0.5 h-4 w-4 text-muted-foreground" />}<div>{text}</div></div>)
  const g1 = o.approvals.gstr1, itc = o.approvals.itc

  return (
    <div className="space-y-3">
      <AnnualLockBar orgId={orgId} fy={fy} gstin={gstin} />
      <Card>
        <CardHeader className="flex-col items-start gap-1">
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <CardTitle>{only === 'gstr9' ? 'GSTR-9' : only === 'gstr9c' ? 'GSTR-9C' : 'GSTR-9 and GSTR-9C'} for FY {fy}</CardTitle>
            {o.gstr9 && <Button size="sm" onClick={() => download(`/api/orgs/${orgId}/gstr9/excel?fy=${fy}${g}`, `GSTR-9 and 9C ${gstin ? gstin + ' ' : ''}FY ${fy}.xlsx`).catch((e) => setErr(e.message))}><Download className="h-4 w-4" /> Download Excel{only && ' (9 and 9C)'}</Button>}
          </div>
          <p className="text-xs font-normal text-muted-foreground">Prepared once GSTR-1 vs books and the ITC review are both approved. Figures are worked out from the uploaded returns, {only ? 'returns vs books' : 'this reconciliation'} and the ITC review; any figure can be changed, and figures the app can't know are typed in, each with a reason.</p>
        </CardHeader>
        <CardContent className="space-y-2 pt-0 text-sm">
          {step(!!g1, g1 ? <>GSTR-1 vs books approved by {g1.by}, {fmtDateTime(g1.at)} {o.can_unlock && !o.locked && <button className="ml-2 inline-flex cursor-pointer items-center gap-1 text-xs text-muted-foreground hover:text-foreground" onClick={() => unlock.mutate()}><Unlock className="h-3 w-3" /> Unlock</button>}</>
            : <span className="flex flex-wrap items-center gap-2">GSTR-1 vs books: check the GSTR-1 tables {only ? 'in Returns vs books' : 'of this reconciliation'}, then approve them.
              {can('compliance:approve') && <Button size="sm" disabled={approve.isPending} onClick={() => approve.mutate()}>Approve GSTR-1 vs books</Button>}</span>)}
          {step(!!itc, itc ? <>ITC review approved by {itc.by}, {fmtDateTime(itc.at)}</> : <span>ITC review: set a status on every line and approve it in the <button className="cursor-pointer text-primary underline" onClick={onReview}>ITC review</button>{only ? '' : ' tab'}.</span>)}
          {(o.warnings ?? []).map((w) => <div key={w} className="flex items-start gap-2 text-[oklch(0.45_0.1_70)]"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {w}</div>)}
          {err && <p className="text-danger">{err}</p>}
        </CardContent>
      </Card>
      {o.gstr9 && o.gstr9c && (
        <>
          {only !== 'gstr9c' && <Tabs value={form} onChange={setForm} items={[{ value: 'gstr9', label: 'GSTR-9' }, ...(only ? [] : [{ value: 'gstr9c' as const, label: 'GSTR-9C' }]),
            ...(o.hsn ? [{ value: 'hsn' as const, label: 'HSN summary (17, 18)' }] : [])]} />}
          {form === 'hsn' && o.hsn ? (
            <Card><CardContent className="space-y-5 pt-4">
              <HsnTable title="Table 17: HSN-wise summary of outward supplies" t={o.hsn['17']} rows={o.hsn['17'].rows} />
              {o.hsn['17'].books.length > 0 && <HsnTable title="For comparison: outward supplies in the books by HSN/SAC" t={null} rows={o.hsn['17'].books} />}
              <HsnTable title="Table 18: HSN-wise summary of inward supplies" t={o.hsn['18']} rows={o.hsn['18'].rows} />
            </CardContent></Card>
          ) : <Form orgId={orgId} fy={fy} gstin={gstin} form={form === 'hsn' ? 'gstr9' : form} rows={form === 'gstr9c' ? o.gstr9c : o.gstr9} onDone={done} locked={!!o.locked} />}
        </>
      )}
    </div>
  )
}

function HsnTable({ title, t, rows }: { title: string; t: HsnT | null; rows: HsnRow[] }) {
  const sum = (k: keyof HsnRow) => rows.reduce((a, r) => a + (Number(r[k]) || 0), 0)
  const H = ['taxable', 'cgst', 'sgst', 'igst', 'cess'] as const
  return (
    <div className="space-y-1">
      <div className="text-sm font-semibold">{title}</div>
      {t?.source && <div className="text-xs text-muted-foreground">{t.source}</div>}
      {!rows.length ? <div className="text-sm text-muted-foreground">Nothing to show.</div> : (
        <div className="max-h-[60vh] overflow-auto">
          <table className="w-full text-sm">
            <thead className="sticky top-0 bg-muted text-xs text-muted-foreground"><tr>
              <th className="px-2 py-1 text-left font-medium">HSN/SAC</th><th className="px-2 py-1 text-left font-medium">Description</th><th className="px-2 py-1 text-left font-medium">UQC</th>
              <th className="px-2 py-1 text-right font-medium">Quantity</th><th className="px-2 py-1 text-right font-medium">Rate</th><th className="px-2 py-1 text-right font-medium">Taxable value</th>
              <th className="px-2 py-1 text-right font-medium">Central tax</th><th className="px-2 py-1 text-right font-medium">State/UT tax</th><th className="px-2 py-1 text-right font-medium">Integrated tax</th><th className="px-2 py-1 text-right font-medium">Cess</th>
            </tr></thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={i} className="border-t border-border">
                  <td className="px-2 py-1 font-mono text-xs">{r.hsn || <span className="text-danger">no HSN/SAC</span>}</td><td className="px-2 py-1 text-xs">{r.desc}</td><td className="px-2 py-1 text-xs">{r.uqc}</td>
                  <td className="px-2 py-1 text-right tabular-nums">{r.qty ? r.qty.toLocaleString('en-IN') : ''}</td><td className="px-2 py-1 text-right tabular-nums">{r.rate}%</td>
                  {H.map((k) => <td key={k} className="px-2 py-1 text-right tabular-nums">{money(r[k])}</td>)}
                </tr>
              ))}
              <tr className="border-t border-border bg-muted/50 font-semibold"><td className="px-2 py-1" colSpan={5}>Total</td>{H.map((k) => <td key={k} className="px-2 py-1 text-right tabular-nums">{money(sum(k))}</td>)}</tr>
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

function Form({ orgId, fy, gstin, form, rows, onDone, locked }: { orgId: number; fy: string; gstin: string; form: 'gstr9' | 'gstr9c'; rows: Row[]; onDone: (o: Out) => void; locked: boolean }) {
  const { can } = useAuth()
  const [edit, setEdit] = useState<string | null>(null)
  const [vals, setVals] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const save = useMutation({
    mutationFn: (lines: Record<string, any>) => api<Out>(`/api/orgs/${orgId}/gstr9`, { method: 'PUT', body: { fy, gstin, form, lines } }),
    onSuccess: (o) => { onDone(o); setEdit(null); setErr('') }, onError: (e: Error) => setErr(e.message),
  })
  const open = (r: Row) => { setEdit(r.code); setErr(''); setVals({ ...Object.fromEntries(COLS.map((k) => [k, String(r.value[k])])), note: r.note }) }
  const cols = (r: Row) => (r.amount ? (['taxable'] as const) : COLS)
  return (
    <Card>
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-xs text-muted-foreground">
            <tr><th className="px-3 py-2 text-left font-medium">Table</th><th className="px-3 py-2 text-left font-medium">Particulars</th>
              {COLS.map((k) => <th key={k} className="px-3 py-2 text-right font-medium">{LABEL[k]} (₹)</th>)}<th className="w-8" /></tr>
          </thead>
          <tbody>
            {rows.map((r) => r.kind === 'head' ? (
              <tr key={r.code} className="border-t border-border bg-muted/30"><td /><td colSpan={7} className="px-3 py-2 font-semibold">{r.text}</td></tr>
            ) : (
              <tr key={r.code} className={cn('border-t border-border align-top', r.kind === 'total' && 'bg-muted/50 font-semibold')}>
                <td className="px-3 py-2 font-mono text-xs">{r.code}</td>
                <td className="px-3 py-2">{r.text}
                  <div className="text-xs font-normal text-muted-foreground">{r.changed ? <span className="text-[oklch(0.45_0.1_70)]">{r.kind === 'entry' ? 'Typed in' : 'Changed'}: {r.note}{r.by ? ` (${r.by})` : ''}</span> : r.source}</div>
                  {edit === r.code && (
                    <div className="mt-2 space-y-2 rounded-md border border-border bg-card p-2 font-normal">
                      <div className="flex flex-wrap gap-2">
                        {cols(r).map((k) => <div key={k} className="w-36"><Label>{LABEL[k]}</Label><Input type="number" step="0.01" value={vals[k] ?? ''} onChange={(e) => setVals({ ...vals, [k]: e.target.value })} /></div>)}
                      </div>
                      <div><Label>Where it comes from</Label><Input value={vals.note ?? ''} placeholder="e.g. as per the audited P&L, note 18" onChange={(e) => setVals({ ...vals, note: e.target.value })} /></div>
                      {err && <p className="text-xs text-danger">{err}</p>}
                      <div className="flex gap-2">
                        <Button size="sm" disabled={save.isPending} onClick={() => save.mutate({ [r.code]: { ...Object.fromEntries(COLS.map((k) => [k, Number(vals[k] || 0)])), note: vals.note ?? '' } })}>Save</Button>
                        {r.changed && <Button size="sm" variant="outline" onClick={() => save.mutate({ [r.code]: null })}>{r.kind === 'entry' ? 'Clear' : 'Use the worked-out figure'}</Button>}
                        <Button size="sm" variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>
                      </div>
                    </div>
                  )}
                </td>
                {COLS.map((k) => <td key={k} className={cn('whitespace-nowrap px-3 py-2 text-right tabular-nums', ['5R', '7G', '9R', '12F', '6J', '8D'].includes(r.code) && Math.abs(r.value[k]) > 1 && 'text-danger')}>{r.amount && k !== 'taxable' ? '' : money(r.value[k])}</td>)}
                <td className="px-2 py-2">{r.kind !== 'total' && !locked && can('compliance:prepare') && edit !== r.code && <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Change ${r.code}`} onClick={() => open(r)}><Pencil className="h-3.5 w-3.5" /></button>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
