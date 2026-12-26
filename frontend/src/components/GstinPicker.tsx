import { useQuery } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'

export type RegT = { gstin: string; state: string; location_id: string | null; location: string; main: boolean }

/** The company's GST registrations and the one picked on Audit › GST (kept per company in this browser). '*' = all of them. */
export function useGstin(orgId?: number) {
  const regs = useQuery<{ registrations: RegT[]; main: string }>({
    queryKey: ['gst-registrations', orgId], queryFn: () => api(`/api/orgs/${orgId}/gst-registrations`), enabled: !!orgId,
  })
  const key = `gstin:${orgId ?? ''}`
  const [g, setG] = useState(() => localStorage.getItem(key) || '')
  useEffect(() => { setG(localStorage.getItem(key) || '') }, [key])
  const list = regs.data?.registrations ?? []
  const ok = g === '*' || list.some((r) => r.gstin === g)
  const gstin = ok ? g : regs.data?.main || list[0]?.gstin || ''
  const set = (v: string) => { localStorage.setItem(key, v); setG(v) }
  return { gstin, set, list, several: list.length > 1 }
}

export function regLabel(list: RegT[], g: string) {
  if (g === '*') return 'All GSTINs'
  const r = list.find((x) => x.gstin === g)
  return r ? `${r.gstin} · ${r.state}${r.main ? ' (main)' : r.location ? ` · ${r.location}` : ''}` : g
}

/** Shown only when the company has more than one GSTIN. */
export function GstinSelect({ state, allowAll }: { state: ReturnType<typeof useGstin>; allowAll?: boolean }) {
  if (!state.several) return null
  return (
    <Select className="w-auto min-w-64" value={state.gstin} onChange={(e) => state.set(e.target.value)} aria-label="GSTIN">
      {state.list.map((r) => <option key={r.gstin} value={r.gstin}>{regLabel(state.list, r.gstin)}</option>)}
      {allowAll && <option value="*">All GSTINs added together</option>}
    </Select>
  )
}
