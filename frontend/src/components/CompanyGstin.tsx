import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'

type GstinT = { client_id: number; name: string; gstin: string | null; unregistered: boolean; can_edit: boolean
  hints: { gstin: string; source: string; warning?: string }[] }

/** A banner while the company's own GSTIN is blank: without it, bills made out to another company can't be caught. */
export function CompanyGstin({ orgId }: { orgId: number }) {
  const qc = useQueryClient()
  const { data } = useQuery<GstinT>({ queryKey: ['company-gstin', orgId], queryFn: () => api(`/api/orgs/${orgId}/company-gstin`) })
  const [g, setG] = useState<string | null>(null)
  const [ask, setAsk] = useState<false | 'gstin' | 'unreg'>(false)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  if (!data || data.gstin || data.unregistered) return null
  const value = (g ?? data.hints[0]?.gstin ?? '').toUpperCase().trim()
  async function save() {
    setBusy(true)
    setErr('')
    try {
      await api(`/api/clients/${data!.client_id}/gstin`, { method: 'PUT', body: ask === 'unreg' ? { unregistered: true } : { gstin: value } })
      setAsk(false)
      qc.invalidateQueries({ queryKey: ['company-gstin'] })
      qc.invalidateQueries({ queryKey: ['bill-review'] })
    } catch (e: any) {
      setErr(e.message)
      setAsk(false)
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="space-y-2 rounded-md border border-warning/50 bg-warning/10 px-3 py-2 text-sm">
      <div className="flex items-start gap-2 font-medium"><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        <span>{data.name} has no GSTIN entered. The app needs it to tell whether a bill is made out to this company, and holds every bill until it is entered.</span>
      </div>
      {data.hints.map((h) => (
        <div key={h.gstin} className="text-xs text-muted-foreground">Found <span className="font-mono">{h.gstin}</span> in the {h.source}{h.warning ? <span className="text-danger"> · {h.warning}</span> : ''}</div>
      ))}
      {data.can_edit ? (ask ? (
        <div className="flex flex-wrap items-center gap-2 text-xs">
          {ask === 'gstin'
            ? <span>Save <span className="font-mono">{value}</span> as {data.name}'s GSTIN? Every bill under review is then checked again.</span>
            : <span>Mark {data.name} as not registered under GST? Bills are then checked by its name, and their GST is booked as part of the cost (no input tax credit).</span>}
          <Button size="sm" variant="outline" disabled={busy} onClick={() => setAsk(false)}>Cancel</Button>
          <Button size="sm" disabled={busy} onClick={save}>Yes, save it</Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-2">
          <Input className="h-8 w-56 font-mono text-xs" placeholder="15-character GSTIN" value={g ?? value} aria-label="Company GSTIN"
            onChange={(e) => setG(e.target.value)} />
          <Button size="sm" disabled={value.length !== 15} onClick={() => setAsk('gstin')}>Save GSTIN</Button>
          <span className="text-xs text-muted-foreground">or</span>
          <Button size="sm" variant="outline" onClick={() => setAsk('unreg')}>Not registered under GST</Button>
        </div>
      )) : <div className="text-xs">Ask a firm admin to enter it (Admin › Clients, or here on the Bills page).</div>}
      {err && <div className="text-xs text-danger">{err}</div>}
    </div>
  )
}
