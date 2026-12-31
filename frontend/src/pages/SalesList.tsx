import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Download, Plus, Users } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { PageTabs } from '@/components/PageTabs'
import { Card, CardContent } from '@/components/ui/card'
import { api, download } from '@/lib/api'
import { useAuth, useNoBooks } from '@/lib/auth'
import type { CustomerT, SalesBatchT } from '@/lib/types'
import { fmtDateTime, money } from '@/lib/utils'

export function SalesListPage() {
  const none = useNoBooks()
  const { client, org, can } = useAuth()
  const { data, isLoading } = useQuery<SalesBatchT[]>({
    queryKey: ['sales-batches', client?.id],
    queryFn: () => api(`/api/clients/${client!.id}/sales-batches`),
    enabled: !!client && can('sales:view'),
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === 'running') ? 1500 : false),
  })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!can('sales:view')) return <p className="text-sm text-muted-foreground">You do not have Sales access for {client.name}. Ask a firm admin.</p>

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Sales</h1>
          <p className="text-sm text-muted-foreground">Sales invoices from GSTR-1 or a folder of invoices, mapped to a customer and income account, {none ? 'then downloaded as Excel' : 'then posted to Zoho'}, for {client.name}.</p>
        </div>
        <div className="flex gap-2">
          {can('sales:prepare') && <Link to="/sales/new"><Button><Plus className="h-4 w-4" /> New sales batch</Button></Link>}
        </div>
      </div>
      <PageTabs />
      {org && <CustomerCount orgId={org.id} />}
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">Batch</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 text-right font-medium">Invoices</th>
              <th className="px-4 py-2 text-right font-medium">To review</th>
              <th className="px-4 py-2 text-right font-medium">Approved</th>
              <th className="px-4 py-2 text-right font-medium">{none ? '' : 'In Zoho'}</th>
              <th className="px-4 py-2 text-right font-medium">Total</th>
              <th className="px-4 py-2 font-medium">Created</th>
              <th className="px-4 py-2 font-medium"><span className="sr-only">Excel</span></th>
            </tr>
          </thead>
          <tbody>
            {isLoading && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={9}>Loading…</td></tr>}
            {data?.length === 0 && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={9}>No sales yet.</td></tr>}
            {data?.map((b) => (
              <tr key={b.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-2.5 font-medium"><Link className="hover:underline" to={`/sales/${b.id}`}>{b.name}</Link>
                  <div className="text-xs font-normal text-muted-foreground">{b.org_name}{b.source === 'gstr1' ? ' · from GSTR-1' : b.source === 'eco' ? ` · ${b.stats?.marketplace ?? 'marketplace'} report` : b.source === 'proposal' ? ' · from a proposal' : ''}</div></td>
                <td className="px-4 py-2.5">
                  {b.status === 'running' ? <Badge tone="info">Reading {b.job?.progress ?? 0}%</Badge> : b.status === 'failed' ? <Badge tone="low">Failed</Badge> : <Badge tone="high">Ready</Badge>}
                  {b.locked && <Badge tone="info" className="ml-1">Locked</Badge>}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums">{b.stats?.invoices ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{b.stats?.draft ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{b.stats?.approved ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{none ? '' : (b.stats?.posted ?? 0) + (b.stats?.in_zoho ?? 0)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{money(b.stats?.total)}</td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(b.created_at)}</td>
                <td className="px-4 py-2.5">{b.status !== 'running' && (
                  <button className="inline-flex cursor-pointer items-center gap-1 text-xs text-primary hover:underline" title="Download as Excel"
                    onClick={() => download(`/api/sales-batches/${b.id}/excel`, `${b.name}.xlsx`)}><Download className="h-3.5 w-3.5" /> Excel</button>)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}

function CustomerCount({ orgId }: { orgId: number }) {
  const { org, can } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: customers = [] } = useQuery<CustomerT[]>({ queryKey: ['customers', orgId], queryFn: () => api(`/api/orgs/${orgId}/customers`) })
  const active = customers.filter((c) => c.is_active)
  const tally = org?.provider === 'tally'
  const books = tally ? 'Tally' : 'Zoho'
  const sync = useMutation({
    mutationFn: () => api<any>(tally ? `/api/orgs/${orgId}/tally/sync` : `/api/orgs/${orgId}/zoho/sync`, { method: 'POST' }),
    onSuccess: (r) => {
      if (tally) {
        setMsg('Asked the connector to read Tally. Customers (Sundry Debtors) come in within a minute while Tally is open with this company.')
        setTimeout(() => qc.invalidateQueries(), 20000)
        setTimeout(() => qc.invalidateQueries(), 60000)
        return
      }
      setMsg(`Synced: ${r.customers?.customers ?? 0} customers, ${r.accounts?.accounts ?? 0} accounts.`); qc.invalidateQueries()
    },
    onError: (e: Error) => setMsg(e.message),
  })
  return (
    <Card>
      <CardContent className="flex flex-wrap items-center gap-3 p-4">
        <Users className="h-5 w-5 text-muted-foreground" />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium">Customer list for {org?.name}: {active.length} customers</div>
          <div className="text-xs text-muted-foreground">
            {active.length ? 'Invoices are matched to these by GSTIN, then by name. ' : 'No customers yet. '}
            {tally ? 'The list comes from the ledgers under Sundry Debtors in Tally. Customers missing from Tally can be created from the review screen.'
              : 'The list comes from Zoho. Customers missing from Zoho can be created from the review screen.'}
          </div>
          {msg && <div className="mt-1 text-xs">{msg}</div>}
        </div>
        {can('sales:prepare') && <Button size="sm" variant={active.length ? 'outline' : 'default'} disabled={sync.isPending} onClick={() => sync.mutate()}>
          {sync.isPending ? 'Syncing…' : `Sync from ${books}`}</Button>}
      </CardContent>
    </Card>
  )
}
