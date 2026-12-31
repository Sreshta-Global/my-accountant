import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus, Trash2, Users } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { api } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import type { BillBatchT, VendorT } from '@/lib/types'
import { CompanyGstin } from '@/components/CompanyGstin'
import { fmtDateTime, money } from '@/lib/utils'

export function BillsListPage() {
  const none = useNoBooks()
  const { client, org, can } = useAuth()
  const { data, isLoading } = useQuery<BillBatchT[]>({
    queryKey: ['bill-batches', client?.id],
    queryFn: () => api(`/api/clients/${client!.id}/bill-batches`),
    enabled: !!client && can('bills:view'),
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === 'running') ? 1500 : false),
  })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!can('bills:view')) return <p className="text-sm text-muted-foreground">You do not have Bills access for {client.name}. Ask a firm admin.</p>

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Bills</h1>
          <p className="text-sm text-muted-foreground">Purchase bills read from a folder, mapped to a vendor and account, {none ? 'then downloaded as Excel' : 'then sent to Zoho'}, for {client.name}.</p>
        </div>
        {can('bills:prepare') && <Link to="/bills/new"><Button><Plus className="h-4 w-4" /> New bills batch</Button></Link>}
      </div>
      {org && <CompanyGstin orgId={org.id} />}
      {org && <VendorList orgId={org.id} />}
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">Batch</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 text-right font-medium">Bills</th>
              <th className="px-4 py-2 text-right font-medium">Read well</th>
              <th className="px-4 py-2 text-right font-medium">To review</th>
              <th className="px-4 py-2 text-right font-medium">Approved</th>
              <th className="px-4 py-2 text-right font-medium">Total</th>
              <th className="px-4 py-2 font-medium">Created</th>
              <th className="px-2 py-2"></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={9}>Loading…</td></tr>}
            {data?.length === 0 && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={9}>No bills yet.</td></tr>}
            {data?.map((b) => (
              <tr key={b.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-2.5 font-medium"><Link className="hover:underline" to={`/bills/${b.id}`}>{b.name}</Link>
                  <div className="text-xs font-normal text-muted-foreground">{b.org_name}{b.source === 'gstr2b' ? ' · from GSTR-2B' : ''}</div></td>
                <td className="px-4 py-2.5">
                  {b.status === 'running' ? <Badge tone="info">Reading {b.job?.progress ?? 0}%</Badge> : b.status === 'failed' ? <Badge tone="low">Failed</Badge> : <Badge tone="high">Ready</Badge>}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums">{b.stats?.bills ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{b.source === 'gstr2b' ? '2B' : b.stats?.read_good ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{b.stats?.draft ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{(b.stats?.approved ?? 0) + (b.stats?.exported ?? 0)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{money(b.stats?.total)}</td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(b.created_at)}</td>
                <td className="px-2 py-2.5 text-right">{can('bills:prepare') && b.status !== 'running' && <DeleteBatch b={b} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

function VendorList({ orgId }: { orgId: number }) {
  const none = useNoBooks()
  const { can, org } = useAuth()
  const qc = useQueryClient()
  const input = useRef<HTMLInputElement>(null)
  const [msg, setMsg] = useState('')
  const { data: vendors = [] } = useQuery<VendorT[]>({ queryKey: ['vendors', orgId], queryFn: () => api(`/api/orgs/${orgId}/vendors`) })
  const active = vendors.filter((v) => v.is_active)
  async function upload(f: File) {
    setMsg('')
    const form = new FormData()
    form.append('file', f)
    try {
      const r = await api<any>(`/api/orgs/${orgId}/vendors/import`, { form })
      setMsg(`${r.added} added, ${r.updated} updated${r.deactivated ? `, ${r.deactivated} no longer in the list` : ''}. ${r.with_gstin} have a GSTIN.`)
      qc.invalidateQueries({ queryKey: ['vendors', orgId] })
    } catch (e: any) {
      setMsg(e.message)
    }
  }
  return (
    <Card>
      <CardContent className="flex flex-wrap items-center gap-3 p-4">
        <Users className="h-5 w-5 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium">Vendor list for {org?.name}: {active.length} vendors</div>
          <div className="text-xs text-muted-foreground">
            {active.length ? 'Bills are matched to these by GSTIN, then by name.' : none ? 'Optional: vendors can also be added from the bills as you review them.' : 'Upload it first: bills are matched to vendors by GSTIN.'}{none ? ' An Excel or CSV file with the columns Vendor name and GSTIN.' : ' From Zoho Books › Purchases › Vendors › Export.'}
          </div>
          {msg && <div className="mt-1 text-xs">{msg}</div>}
        </div>
        {can('bills:prepare') && (
          <>
            <input ref={input} type="file" accept=".csv,.xlsx" className="hidden" aria-label="Vendors file"
              onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = '' }} />
            <Button size="sm" variant={active.length ? 'outline' : 'default'} onClick={() => input.current?.click()}>
              {active.length ? 'Refresh vendor list' : 'Upload vendor list'}
            </Button>
          </>
        )}
      </CardContent>
    </Card>
  )
}

/** Delete a whole batch, after a confirm in the row. A batch with a bill already posted to Zoho is kept (the server says so). */
export function DeleteBatch({ b, onDone }: { b: BillBatchT; onDone?: () => void }) {
  const { client } = useAuth()
  const qc = useQueryClient()
  const [ask, setAsk] = useState(false)
  const [err, setErr] = useState('')
  const del = useMutation({
    mutationFn: () => api(`/api/bill-batches/${b.id}`, { method: 'DELETE' }),
    onSuccess: () => { setAsk(false); qc.invalidateQueries({ queryKey: ['bill-batches', client?.id] }); onDone?.() },
    onError: (e: Error) => setErr(e.message),
  })
  const n = b.stats?.bills ?? 0
  const sent = (b.stats?.exported ?? 0)
  if (!ask) return <Button size="sm" variant="ghost" aria-label={`Delete batch ${b.name}`} title="Delete batch" onClick={() => { setErr(''); setAsk(true) }}><Trash2 className="h-4 w-4" /></Button>
  return (
    <div className="flex flex-col items-end gap-1 text-xs">
      <span>Delete {b.name} with {n} bill{n === 1 ? '' : 's'} and their files?{sent ? ` ${sent} were in a downloaded Zoho sheet: delete them in Zoho too if you imported it.` : ''}</span>
      {err && <span className="text-destructive">{err}</span>}
      <span className="flex gap-1">
        <Button size="sm" variant="ghost" onClick={() => setAsk(false)}>Cancel</Button>
        <Button size="sm" variant="danger" disabled={del.isPending} onClick={() => del.mutate()}>Yes, delete</Button>
      </span>
    </div>
  )
}
