import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { BankSessionT } from '@/lib/types'
import { fmtDateTime, money } from '@/lib/utils'

export function BankingListPage() {
  const { client, can } = useAuth()
  const { data, isLoading } = useQuery<BankSessionT[]>({
    queryKey: ['bank-sessions', client?.id],
    queryFn: () => api(`/api/clients/${client!.id}/bank-sessions`),
    enabled: !!client,
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === 'running') ? 1500 : false),
  })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!can('banking:view')) return <p className="text-sm text-muted-foreground">You do not have Banking access for {client.name}. Ask a firm admin.</p>

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Banking</h1>
          <p className="text-sm text-muted-foreground">Uncategorized bank lines matched to open invoices and bills, the rest mapped to ledgers, for {client.name}.</p>
        </div>
        {can('banking:prepare') && <Link to="/banking/new"><Button><Plus className="h-4 w-4" /> New banking session</Button></Link>}
      </div>
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">Name</th>
              <th className="px-4 py-2 font-medium">Bank account</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 text-right font-medium">Lines</th>
              <th className="px-4 py-2 text-right font-medium">Matched</th>
              <th className="px-4 py-2 text-right font-medium">To map</th>
              <th className="px-4 py-2 text-right font-medium">Approved</th>
              <th className="px-4 py-2 font-medium">Created</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={8}>Loading…</td></tr>}
            {data?.length === 0 && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={8}>No banking sessions yet.</td></tr>}
            {data?.map((s) => (
              <tr key={s.id} className="border-t border-border hover:bg-muted/40">
                <td className="px-4 py-2.5 font-medium"><Link className="hover:underline" to={`/banking/${s.id}`}>{s.name}</Link>
                  <div className="text-xs font-normal text-muted-foreground">{s.files.statement}</div></td>
                <td className="px-4 py-2.5">{s.bank_account}</td>
                <td className="px-4 py-2.5">
                  {s.status === 'running' ? <Badge tone="info">Running {s.job?.progress ?? 0}%</Badge> : s.status === 'failed' ? <Badge tone="low">Failed</Badge> : <Badge tone="high">Ready</Badge>}
                </td>
                <td className="px-4 py-2.5 text-right tabular-nums">{s.stats?.lines ?? 0}
                  <div className="text-xs text-muted-foreground">in {money(s.stats?.credits)} · out {money(s.stats?.debits)}</div></td>
                <td className="px-4 py-2.5 text-right tabular-nums">{(s.stats?.matches_proposed ?? 0) + (s.stats?.matches_accepted ?? 0)}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{s.stats?.to_map ?? 0}</td>
                <td className="px-4 py-2.5 text-right tabular-nums">{s.stats?.approved ?? 0}</td>
                <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(s.created_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  )
}
