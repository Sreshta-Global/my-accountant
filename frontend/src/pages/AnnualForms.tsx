import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { GstinSelect, useGstin } from '@/components/GstinPicker'
import { Card, CardContent } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { Gstr9 } from './Gstr9'
import type { RecoT } from './GstReturns'

/** GSTR-9 or 9C on a page of its own, for a year that was compared with the books. */
export function AnnualFormHome({ form }: { form: 'gstr9' | 'gstr9c' }) {
  const { client, org } = useAuth()
  const nav = useNavigate()
  const reg = useGstin(org?.id)
  const [pick, setPick] = useState('')
  const q = useQuery<RecoT[]>({ queryKey: ['gst-recos', client?.id], queryFn: () => api(`/api/clients/${client!.id}/gst-recos`), enabled: !!client })
  const main = reg.list.find((r) => r.main)?.gstin ?? reg.list[0]?.gstin ?? ''
  const gstin = reg.gstin === '*' ? main : reg.gstin
  // the latest comparison of each year; one made before the company had several GSTINs is the main one's
  const byYear = new Map<string, RecoT>()
  for (const r of [...(q.data ?? [])].sort((a, b) => b.id - a.id)) {
    if (r.org_id === org?.id && r.gstin !== '*' && (r.gstin || main) === gstin && !byYear.has(r.fy)) byYear.set(r.fy, r)
  }
  const years = [...byYear.keys()].sort().reverse()
  const fy = byYear.has(pick) ? pick : years[0]
  const r = fy ? byYear.get(fy) : undefined
  if (!org) return <p className="text-sm text-muted-foreground">This client has no books company yet.</p>
  if (q.error) return <p className="text-sm text-danger">{(q.error as Error).message}</p>
  if (!q.data) return <p className="text-sm text-muted-foreground">Loading…</p>
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <GstinSelect state={{ ...reg, gstin }} />
        {years.length > 0 && <Select className="w-36" value={fy} onChange={(e) => setPick(e.target.value)} aria-label="Financial year">{years.map((y) => <option key={y} value={y}>FY {y}</option>)}</Select>}
        {r && <Link className="text-sm text-primary hover:underline" to={`/gst/returns/${r.id}`}>Open its returns vs books</Link>}
      </div>
      {r ? <Gstr9 key={`${r.id}`} orgId={r.org_id} fy={r.fy} gstin={r.gstin ?? ''} only={form} onReview={() => nav(`/gst/returns/${r.id}?tab=itc`)} /> : (
        <Card><CardContent className="p-6 text-sm">
          <p className="font-medium">No year is compared with the books yet{reg.several ? ' for this GSTIN' : ''}.</p>
          <p className="mt-1 text-muted-foreground">Upload the year's returns and compare them first, in <Link className="text-primary underline" to="/gst/returns">Returns vs books</Link>. The year then shows here.</p>
        </CardContent></Card>
      )}
    </div>
  )
}
