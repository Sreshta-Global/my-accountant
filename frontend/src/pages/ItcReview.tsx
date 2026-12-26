import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Download, Lock, Unlock } from 'lucide-react'
import { useMemo, useState } from 'react'
import { Badge, type Tone } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, fmtDate, fmtDateTime, money } from '@/lib/utils'

type Amt = { taxable?: number; igst?: number; cgst?: number; sgst?: number; cess?: number; kind?: string; period?: string; late?: boolean }
type Line = { id: number; group: string; doc_type: string; gstin: string; party: string; no: string; date: string | null; two: Amt | null; books: Amt | null
  two_tax: number | null; books_tax: number | null; suggested: string | null; why: string | null; status: string | null; effective: string | null
  note: string | null; set_by: string | null; set_at: string | null; origin_fy: string | null; seen: boolean }
type Tot = { count: number; taxable: number; igst: number; cgst: number; sgst: number; cess: number }
type Review = { fy: string; statuses: Record<string, string>; groups: Record<string, string>; deadline: string; lines: Line[]; totals: Record<string, Tot>
  approval: { by: string; at: string } | null; inward_files: number; py: { fy: string; lines: number; approved: boolean }; can_unlock: boolean
  reco: { id: number; status: string; created_at: string; review: Record<string, any> | null } | null }

const TONE: Record<string, Tone> = { claimed: 'high', claimed_next: 'info', carried_forward: 'medium', reversed: 'low', lapsed: 'low' }
const tax = (a: Amt | null) => (a ? (a.igst ?? 0) + (a.cgst ?? 0) + (a.sgst ?? 0) + (a.cess ?? 0) : 0)

export function ItcReview({ orgId, fy, gstin = '', onRerun }: { orgId: number; fy: string; gstin?: string; onRerun?: () => void }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const key = ['itc-review', orgId, fy, gstin]
  const g = `&gstin=${encodeURIComponent(gstin)}`
  const q = useQuery<Review>({ queryKey: key, queryFn: () => api(`/api/orgs/${orgId}/itc-review?fy=${fy}${g}`) })
  const [group, setGroup] = useState('all')
  const [vendor, setVendor] = useState('')
  const [find, setFind] = useState('')
  const [pick, setPick] = useState<Set<number>>(new Set())
  const [bulk, setBulk] = useState({ status: '', note: '' })
  const [err, setErr] = useState('')
  const done = (r: Review) => { qc.setQueryData(key, r); setErr('') }
  const setLines = useMutation({
    mutationFn: (b: { ids: number[]; status: string | null; note?: string | null }) => api<Review>(`/api/orgs/${orgId}/itc-review/lines`, { method: 'PUT', body: { fy, gstin, ...b } }),
    onSuccess: (r) => { done(r); setPick(new Set()) }, onError: (e: Error) => setErr(e.message),
  })
  const approve = useMutation({ mutationFn: () => api<Review>(`/api/orgs/${orgId}/itc-review/approve`, { body: { fy, gstin } }), onSuccess: done, onError: (e: Error) => setErr(e.message) })
  const unlock = useMutation({ mutationFn: () => api<Review>(`/api/orgs/${orgId}/itc-review/approve?fy=${fy}${g}`, { method: 'DELETE' }), onSuccess: done, onError: (e: Error) => setErr(e.message) })
  const r = q.data
  const inGroup = useMemo(() => (r?.lines ?? []).filter((l) => group === 'all' || (group === 'open' ? !l.effective : group === 'gone' ? !l.seen : l.group === group && l.seen)), [r, group])
  // suppliers in the group, most lines first: the same supplier usually gets the same treatment
  const vendors = useMemo(() => {
    const m = new Map<string, { name: string; n: number }>()
    for (const l of inGroup) { const k = l.gstin || l.party || ''; const v = m.get(k) ?? { name: l.party || l.gstin || '(no name)', n: 0 }; v.n++; m.set(k, v) }
    return [...m.entries()].sort((a, b) => b[1].n - a[1].n || a[1].name.localeCompare(b[1].name))
  }, [inGroup])
  const lines = useMemo(() => {
    const f = find.trim().toLowerCase()
    return inGroup.filter((l) => (!vendor || (l.gstin || l.party || '') === vendor)
      && (!f || `${l.party ?? ''} ${l.gstin ?? ''} ${l.no ?? ''}`.toLowerCase().includes(f)))
  }, [inGroup, vendor, find])
  if (q.error) return <p className="text-sm text-danger">{(q.error as Error).message}</p>
  if (!r) return <p className="text-sm text-muted-foreground">Loading…</p>
  const locked = !!r.approval
  const edit = can('compliance:prepare') && !locked
  const live = r.lines.filter((l) => l.seen)
  const open = live.filter((l) => !l.effective).length
  const count = (g: string) => live.filter((l) => l.group === g).length
  const all = lines.length > 0 && lines.every((l) => pick.has(l.id))
  const toggle = (id: number) => { const n = new Set(pick); if (n.has(id)) n.delete(id); else n.add(id); setPick(n) }

  return (
    <div className="space-y-3">
      <Card>
        <CardHeader className="flex-col items-start gap-1">
          <div className="flex w-full flex-wrap items-center justify-between gap-2">
            <CardTitle>ITC review for FY {fy}</CardTitle>
            <div className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => download(`/api/orgs/${orgId}/itc-review/excel?fy=${fy}${g}`, `ITC review ${gstin ? gstin + ' ' : ''}FY ${fy}.xlsx`).catch((e) => setErr(e.message))}><Download className="h-4 w-4" /> Excel</Button>
              {!locked && can('compliance:approve') && <Button size="sm" disabled={approve.isPending || open > 0 || !live.length} title={open ? `${open} lines still need a status` : ''} onClick={() => approve.mutate()}><CheckCircle2 className="h-4 w-4" /> Approve FY {fy}</Button>}
              {locked && r.can_unlock && <Button variant="outline" size="sm" disabled={unlock.isPending} onClick={() => unlock.mutate()}><Unlock className="h-4 w-4" /> Unlock</Button>}
            </div>
          </div>
          <p className="text-xs font-normal text-muted-foreground">
            Each GSTR-2A/2B document is matched to the books on supplier GSTIN and number. Lines in 2A/2B but not in the books are suggested as carried forward to the next year;
            once the Section 16(4) time limit ({fmtDate(r.deadline)}) has passed they are suggested as lapsed. A suggestion is taken as the status when you approve.
            Lines carried forward, or to be claimed next year, appear in FY {Number(fy.slice(0, 4)) + 1}-{String(Number(fy.slice(0, 4)) + 2).slice(2)} as brought forward from this year.
          </p>
        </CardHeader>
        <CardContent className="space-y-2 pt-0 text-sm">
          {locked && <div className="flex items-center gap-2 rounded-md border border-success/40 bg-success/10 px-3 py-2"><Lock className="h-4 w-4" /> Approved by {r.approval!.by} on {fmtDateTime(r.approval!.at)}. Statuses are locked{r.can_unlock ? '; unlock to change them.' : '; a firm admin can unlock.'}</div>}
          {r.py.lines > 0 && !r.py.approved && <div className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2"><AlertTriangle className="h-4 w-4" /> FY {r.py.fy}'s review is not approved yet, so the lines brought forward from it may still change.</div>}
          {r.reco?.review?.skipped && <div className="flex items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2"><AlertTriangle className="h-4 w-4" /> {r.reco.review.skipped}.</div>}
          {!r.lines.length && (
            <div className="flex flex-wrap items-center gap-3 rounded-md border border-border bg-muted/40 px-3 py-2">
              <span>{!r.inward_files ? `No GSTR-2A or GSTR-2B is uploaded for FY ${fy}. Upload them under Returns vs books (check the months belong to this year), then run again.`
                : !r.reco ? `${r.inward_files} GSTR-2A/2B file${r.inward_files === 1 ? ' is' : 's are'} uploaded for FY ${fy}, but the year hasn't been run yet.`
                : r.reco.review?.skipped ? `${r.reco.review.skipped}. Run again once Zoho can be read in full.`
                : !r.reco.review ? `The last run for FY ${fy} was made before the ITC review existed, so it holds no lines. Run again to build them from the ${r.inward_files} GSTR-2A/2B file${r.inward_files === 1 ? '' : 's'}.`
                : 'The last run found no GSTR-2A/2B document with ITC and no purchase in the books for this year.'}</span>
              {onRerun && r.inward_files > 0 && can('compliance:prepare') && <Button size="sm" onClick={onRerun}>Run again</Button>}
            </div>
          )}
          {r.lines.length > 0 && (
            <table className="text-sm">
              <thead className="text-xs text-muted-foreground"><tr><th className="pr-6 text-left font-medium">Status</th><th className="px-3 text-right font-medium">Lines</th><th className="px-3 text-right font-medium">IGST</th><th className="px-3 text-right font-medium">CGST</th><th className="px-3 text-right font-medium">SGST</th><th className="px-3 text-right font-medium">Cess</th></tr></thead>
              <tbody>
                {[...Object.entries(r.statuses), ['open', 'No status yet'] as [string, string]].filter(([k]) => r.totals[k]).map(([k, label]) => (
                  <tr key={k}><td className="pr-6">{label}</td><td className="px-3 text-right tabular-nums">{r.totals[k].count}</td>
                    {(['igst', 'cgst', 'sgst', 'cess'] as const).map((h) => <td key={h} className="px-3 text-right tabular-nums">{money(r.totals[k][h])}</td>)}</tr>
                ))}
              </tbody>
            </table>
          )}
          {err && <p className="text-danger">{err}</p>}
        </CardContent>
      </Card>

      {r.lines.length > 0 && (
        <Card>
          <div className="flex flex-wrap items-center gap-2 border-b border-border p-3">
            {[['all', 'All', live.length], ...Object.entries(r.groups).map(([g, l]) => [g, l, count(g)]), ['open', 'No status', open], ['gone', 'No longer found', r.lines.length - live.length]]
              .filter(([g, , n]) => g === 'all' || (n as number) > 0).map(([g, l, n]) => (
                <button key={g as string} onClick={() => { setGroup(g as string); setVendor(''); setPick(new Set()) }}
                  className={cn('cursor-pointer rounded-full border px-2.5 py-0.5 text-xs', group === g ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground hover:text-foreground')}>{l} · {n}</button>
              ))}
            <div className="flex w-full flex-wrap items-center gap-2">
              <Select className="h-8 w-72" value={vendor} aria-label="Supplier" onChange={(e) => { setVendor(e.target.value); setPick(new Set()) }}>
                <option value="">All suppliers ({vendors.length})</option>
                {vendors.map(([k, v]) => <option key={k} value={k}>{v.name}{k && k !== v.name ? ` · ${k}` : ''} · {v.n}</option>)}
              </Select>
              <Input className="h-8 w-56" placeholder="Find supplier, GSTIN or number" value={find} onChange={(e) => { setFind(e.target.value); setPick(new Set()) }} />
              {(vendor || find) && <span className="text-xs text-muted-foreground">{lines.length} line{lines.length === 1 ? '' : 's'} shown</span>}
              {edit && lines.length > 0 && !all && <Button variant="outline" size="sm" onClick={() => setPick(new Set(lines.map((l) => l.id)))}>Pick all {lines.length} shown</Button>}
            </div>
            {edit && pick.size > 0 && (
              <div className="ml-auto flex items-center gap-2">
                <span className="text-xs text-muted-foreground">{pick.size} picked</span>
                <Select className="h-8 w-52" value={bulk.status} onChange={(e) => setBulk({ ...bulk, status: e.target.value })}>
                  <option value="">Set status…</option>
                  {Object.entries(r.statuses).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
                  <option value="__suggested">Back to the suggestion</option>
                </Select>
                <Input className="h-8 w-56" placeholder="Note (optional)" value={bulk.note} onChange={(e) => setBulk({ ...bulk, note: e.target.value })} />
                <Button size="sm" disabled={!bulk.status || setLines.isPending}
                  onClick={() => setLines.mutate({ ids: [...pick], status: bulk.status === '__suggested' ? null : bulk.status, note: bulk.note || null })}>Apply</Button>
              </div>
            )}
          </div>
          <div className="max-h-[70vh] overflow-auto">
            <table className="w-full text-sm">
              <thead className="sticky top-0 bg-muted text-xs text-muted-foreground">
                <tr>
                  {edit && <th className="w-8 px-2 py-2"><input type="checkbox" aria-label="Pick all" checked={all} onChange={() => setPick(all ? new Set() : new Set(lines.map((l) => l.id)))} /></th>}
                  <th className="px-2 py-2 text-left font-medium">Group</th><th className="px-2 py-2 text-left font-medium">Supplier</th><th className="px-2 py-2 text-left font-medium">Document</th>
                  <th className="px-2 py-2 text-right font-medium">2A/2B ITC</th><th className="px-2 py-2 text-right font-medium">Books ITC</th><th className="px-2 py-2 text-left font-medium">Status</th>
                </tr>
              </thead>
              <tbody>
                {lines.map((l) => (
                  <tr key={l.id} className={cn('border-t border-border align-top', !l.seen && 'opacity-60')}>
                    {edit && <td className="px-2 py-2"><input type="checkbox" aria-label={`Pick ${l.no}`} checked={pick.has(l.id)} onChange={() => toggle(l.id)} /></td>}
                    <td className="px-2 py-2 text-xs">{r.groups[l.group] ?? l.group}{l.origin_fy && <div className="text-muted-foreground">from FY {l.origin_fy}</div>}{!l.seen && <div className="text-danger">no longer found</div>}</td>
                    <td className="px-2 py-2">{l.party}<div className="font-mono text-xs text-muted-foreground">{l.gstin}</div></td>
                    <td className="px-2 py-2">{l.doc_type === 'invoice' ? '' : <span className="text-xs text-muted-foreground">{l.doc_type} </span>}{l.no}
                      <div className="text-xs text-muted-foreground">{l.date ? fmtDate(l.date) : ''}{l.two?.period ? ` · ${l.two.kind?.replace('GSTR', 'GSTR-')} ${l.two.period}` : ''}</div></td>
                    <td className="whitespace-nowrap px-2 py-2 text-right tabular-nums">{l.two ? money(tax(l.two)) : ''}</td>
                    <td className={cn('whitespace-nowrap px-2 py-2 text-right tabular-nums', l.two && l.books && Math.abs(tax(l.two) - tax(l.books)) > 1 && 'text-danger')}>{l.books ? money(tax(l.books)) : ''}</td>
                    <td className="px-2 py-2">
                      {edit ? (
                        <Select className="h-8 w-60" value={l.status ?? ''} onChange={(e) => setLines.mutate({ ids: [l.id], status: e.target.value || null })}>
                          <option value="">{l.suggested ? `Suggested: ${r.statuses[l.suggested]}` : 'Pick a status…'}</option>
                          {Object.entries(r.statuses).map(([k, s]) => <option key={k} value={k}>{s}</option>)}
                        </Select>
                      ) : l.effective ? <Badge tone={TONE[l.effective]}>{r.statuses[l.effective]}</Badge> : <Badge>No status</Badge>}
                      <div className="mt-0.5 max-w-xs text-xs text-muted-foreground">{l.status && l.status !== l.suggested && l.suggested ? `Suggested ${r.statuses[l.suggested]}. ` : ''}{l.status ? '' : l.why}
                        {l.note && <div>Note: {l.note}</div>}{l.set_by && <div>{l.set_by}, {fmtDateTime(l.set_at!)}</div>}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  )
}
