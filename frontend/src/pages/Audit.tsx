import { useQuery } from '@tanstack/react-query'
import { Fragment, useState } from 'react'
import { Card } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { fmtDateTime } from '@/lib/utils'

export function AuditPage() {
  const { client, me } = useAuth()
  const [action, setAction] = useState('')
  const [open, setOpen] = useState<number | null>(null)
  const isAdmin = me?.user.role !== 'member'
  const params = new URLSearchParams({ limit: '200' })
  if (!isAdmin && client) params.set('client_id', String(client.id))
  if (action) params.set('action', action)
  const { data } = useQuery<any>({ queryKey: ['audit', params.toString()], queryFn: () => api(`/api/audit?${params}`) })

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Audit log</h1>
          <p className="text-sm text-muted-foreground">Every sign-in, upload, match decision and export, with who did it and what changed. Entries cannot be edited or deleted.</p>
        </div>
        <Input className="w-56" placeholder="Filter by action, e.g. match." value={action} onChange={(e) => setAction(e.target.value)} />
      </div>
      <Card className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
            <tr><th className="px-4 py-2 font-medium">When</th><th className="px-4 py-2 font-medium">Who</th><th className="px-4 py-2 font-medium">Action</th><th className="px-4 py-2 font-medium">On</th></tr>
          </thead>
          <tbody>
            {data?.events.map((e: any) => (
              <Fragment key={e.id}>
                <tr className="cursor-pointer border-t border-border hover:bg-muted/40" onClick={() => setOpen(open === e.id ? null : e.id)}>
                  <td className="whitespace-nowrap px-4 py-2 text-xs text-muted-foreground">{fmtDateTime(e.at)}</td>
                  <td className="px-4 py-2 text-xs">{e.user ?? 'system'}</td>
                  <td className="px-4 py-2 font-mono text-xs">{e.action}</td>
                  <td className="px-4 py-2 text-xs text-muted-foreground">{e.entity_type} {e.entity_id}</td>
                </tr>
                {open === e.id && (
                  <tr className="bg-muted/30">
                    <td colSpan={4} className="px-4 py-2">
                      <pre className="max-h-64 overflow-auto whitespace-pre-wrap text-xs">{JSON.stringify({ before: e.before, after: e.after, ip: e.ip }, null, 2)}</pre>
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
        {data && <p className="px-4 py-2 text-xs text-muted-foreground">{data.total} events</p>}
      </Card>
    </div>
  )
}
