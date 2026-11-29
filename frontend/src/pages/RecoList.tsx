import { useQuery } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { SessionT } from '@/lib/types'
import { fmtDateTime, money } from '@/lib/utils'

export function RecoListPage() {
  const { client, can } = useAuth()
  const { data, isLoading } = useQuery<SessionT[]>({
    queryKey: ['sessions', client?.id],
    queryFn: () => api(`/api/clients/${client!.id}/reco-sessions`),
    enabled: !!client,
    refetchInterval: (q) => (q.state.data?.some((s) => s.status === 'running') ? 1500 : false),
  })
  if (!client) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Reconciliation</h1>
          <p className="text-sm text-muted-foreground">Match what should have been paid against what actually arrived, for {client.name}.</p>
        </div>
        {can('reco:prepare') && (
          <Link to="/reco/new"><Button><Plus className="h-4 w-4" /> New reconciliation</Button></Link>
        )}
      </div>
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr>
              <th className="px-4 py-2 font-medium">Name</th>
              <th className="px-4 py-2 font-medium">Files</th>
              <th className="px-4 py-2 font-medium">Status</th>
              <th className="px-4 py-2 text-right font-medium">To review</th>
              <th className="px-4 py-2 text-right font-medium">Accepted</th>
              <th className="px-4 py-2 text-right font-medium">Unmatched</th>
              <th className="px-4 py-2 font-medium">Created</th>
            </tr>
          </thead>
          <tbody>
            {isLoading && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={7}>Loading…</td></tr>}
            {data?.length === 0 && <tr><td className="px-4 py-6 text-muted-foreground" colSpan={7}>No reconciliations yet.</td></tr>}
            {data?.map((s) => {
              const p = s.stats?.proposed ?? {}
              const toReview = (p.high ?? 0) + (p.medium ?? 0) + (p.low ?? 0)
              return (
                <tr key={s.id} className="border-t border-border hover:bg-muted/40">
                  <td className="px-4 py-2.5 font-medium"><Link className="hover:underline" to={`/reco/${s.id}`}>{s.name}</Link></td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">{s.files.left}<br />{s.files.right}</td>
                  <td className="px-4 py-2.5">
                    {s.status === 'running' ? <Badge tone="info">Running {s.job?.progress ?? 0}%</Badge> : s.status === 'failed' ? <Badge tone="low">Failed</Badge> : <Badge tone="high">Ready</Badge>}
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{toReview}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{s.stats?.accepted ?? 0}<div className="text-xs text-muted-foreground">{money(s.stats?.accepted_amount)}</div></td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{(s.stats?.left_unmatched ?? 0)} / {(s.stats?.right_unmatched ?? 0)}</td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground">{fmtDateTime(s.created_at)}</td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </Card>
    </div>
  )
}
