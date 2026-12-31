import { useMutation, useQuery } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { PageTabs } from '@/components/PageTabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { AREA, STATUS, ago, dmy, left, type NoticeList, type NoticeRow } from '@/lib/drafting'
import { cn } from '@/lib/utils'

const AREAS: Record<string, string> = { gst: 'gst', 'income-tax': 'income_tax', roc: 'roc' }

/** The client's notices from the work tracker, with how far each reply is. */
export function NoticesPage() {
  const { client, me } = useAuth()
  const { area } = useParams()
  const navigate = useNavigate()
  const [closed, setClosed] = useState(false)
  const { data, error, isFetching, refetch } = useQuery<NoticeList>({
    queryKey: ['notices', client?.id], queryFn: () => api(`/api/drafting/notices?client_id=${client!.id}`), enabled: !!client, refetchInterval: 60_000,
  })
  const start = useMutation({ mutationFn: (n: NoticeRow) => api<{ id: number }>(`/api/drafting/notices/${n.id}/start`, { method: 'POST' }), onSuccess: (r) => navigate(`/drafting/notices/draft/${r.id}`) })
  if (!client) return <p className="text-sm text-muted-foreground">Choose a client first.</p>
  const mine = (data?.notices ?? []).filter((n) => !area || n.area === AREAS[area])
  const done = mine.filter((n) => n.status === 'completed').length
  const rows = mine.filter((n) => closed || n.status !== 'completed')
  const canStart = client.permissions.some((p) => p.endsWith(':prepare'))
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Notice replies</h1>
          <p className="text-sm text-muted-foreground">Notices of this client, as recorded in Work Tracker.</p>
        </div>
        {data?.updated_at && (
          <button type="button" onClick={() => refetch()} className="flex cursor-pointer items-center gap-2 text-sm text-muted-foreground hover:text-foreground">
            <RefreshCw className={cn('h-4 w-4', isFetching && 'animate-spin')} /> {ago(data.updated_at)}
          </button>
        )}
      </div>
      <PageTabs />
      {(error || start.error) && <p role="alert" className="text-sm text-danger">{(error ?? start.error)!.message}</p>}
      {data && !data.connected && (
        <Card><CardContent className="text-sm">Work Tracker is not connected yet, so its notices can't come here. {me?.user.role !== 'member' ? <Link className="text-primary underline" to="/connect">Connect it</Link> : 'A firm admin can connect it.'}</CardContent></Card>
      )}
      {data?.connected && !rows.length && (
        <Card><CardContent className="space-y-1 p-6 text-sm"><p className="font-medium">No open notices{area ? ' here' : ''}</p>
          <p className="text-muted-foreground">Record a notice of {client.name} in Work Tracker, with its file. It comes here within a minute. The client must have the same PAN in both.</p></CardContent></Card>
      )}
      {!!rows.length && (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="text-left text-muted-foreground"><tr className="border-b border-border [&>th]:px-4 [&>th]:py-2.5 [&>th]:font-medium"><th>Notice</th><th className="hidden md:table-cell">Period</th><th>Reply due</th><th className="hidden sm:table-cell">Reply</th><th className="hidden lg:table-cell">Handled by</th><th /></tr></thead>
            <tbody>
              {rows.map((n) => {
                const l = left(n.due_on), waits = n.status === 'open_reply_pending'
                return (
                  <tr key={n.id} className="border-b border-border last:border-0 [&>td]:px-4 [&>td]:py-3 [&>td]:align-top">
                    <td><span className="block font-medium">{n.name}</span><span className="text-xs text-muted-foreground">{AREA[n.area]}, {n.files === 1 ? '1 file' : `${n.files} files`}</span></td>
                    <td className="hidden md:table-cell">{n.period}</td>
                    <td className="whitespace-nowrap">{dmy(n.due_on)}<span className={cn('block text-xs', waits && l.soon ? 'text-danger' : 'text-muted-foreground')}>{waits ? l.text : n.status === 'completed' ? 'Closed' : 'Reply given'}</span></td>
                    <td className="hidden sm:table-cell">{n.draft ? <Badge tone={STATUS[n.draft].tone}>{STATUS[n.draft].label}</Badge> : <Badge>Not started</Badge>}</td>
                    <td className="hidden lg:table-cell">{n.handler ?? 'Nobody yet'}</td>
                    <td className="text-right">
                      {n.draft_id ? <Button variant="outline" onClick={() => navigate(`/drafting/notices/draft/${n.draft_id}`)}>Open</Button>
                        : canStart && <Button variant="outline" disabled={start.isPending} onClick={() => start.mutate(n)}>Start draft</Button>}
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </Card>
      )}
      {done > 0 && <button type="button" className="cursor-pointer text-sm text-primary hover:underline" onClick={() => setClosed(!closed)}>{closed ? 'Hide closed notices' : `Show ${done} closed`}</button>}
    </div>
  )
}

/** The button on a notice in the work tracker ends here: it opens that notice's draft, and starts one where there is none. */
export function OpenNotice({ notice }: { notice: number }) {
  const { setClientOrg } = useAuth()
  const navigate = useNavigate()
  const [problem, setProblem] = useState('')
  useEffect(() => {
    let on = true
    const go = async () => {
      const f = await api<{ client_id: number; notice_id: number; draft_id: number | null }>(`/api/drafting/find?notice=${notice}`)
      const id = f.draft_id ?? (await api<{ id: number }>(`/api/drafting/notices/${f.notice_id}/start`, { method: 'POST' })).id
      if (!on) return
      setClientOrg(f.client_id)
      navigate(`/drafting/notices/draft/${id}`, { replace: true })
    }
    go().catch((e: Error) => on && setProblem(e.message))
    return () => { on = false }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [notice])
  if (!problem) return <p className="text-sm text-muted-foreground">Opening the notice…</p>
  return <Card className="mx-auto max-w-lg"><CardContent className="space-y-3 p-6 text-sm"><p className="font-medium">{problem}</p><Link className="text-primary underline" to="/drafting/notices">See the notices here</Link></CardContent></Card>
}
