import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ExternalLink, Plus, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { TONE, type RegRow } from '@/lib/registration'
import { cn } from '@/lib/utils'

export const Problem = ({ e }: { e: Error | null | undefined }) => (e ? <p role="alert" className="text-sm text-danger">{e.message}</p> : null)

export function Dialog({ title, close, wide, children }: { title: string; close: () => void; wide?: boolean; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} onClose={close} aria-label={title} className={cn('m-auto rounded-lg border border-border bg-card p-0 text-foreground shadow-xl backdrop:bg-foreground/30', wide ? 'w-[min(56rem,calc(100vw-2rem))]' : 'w-[min(34rem,calc(100vw-2rem))]')}>
      <div className="flex items-center justify-between border-b border-border px-5 py-3"><h2 className="font-semibold">{title}</h2><button type="button" aria-label="Close" onClick={() => ref.current?.close()} className="cursor-pointer p-1 text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button></div>
      <div className="p-5">{children}</div>
    </dialog>
  )
}

/** The two parts of the page. The rules are for firm admins. */
export function RegTabs({ at }: { at: 'list' | 'rules' }) {
  const { me } = useAuth()
  if (!me || me.user.role === 'member') return null
  return (
    <nav aria-label="Parts of this page" className="flex gap-1 border-b border-border">
      {([['list', '/gst/registration', 'Registrations'], ['rules', '/gst/registration/rules', 'Document rules']] as const).map(([k, to, label]) => (
        <Link key={k} to={to} aria-current={at === k ? 'page' : undefined} className={cn('-mb-px border-b-2 px-3 py-2 text-sm font-medium', at === k ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{label}</Link>
      ))}
    </nav>
  )
}

const FROM: Record<RegRow['source'], string> = { staff: '', client: 'Started by the client', tracker: 'From Work Tracker' }

export function RegistrationsPage() {
  const [making, setMaking] = useState(false)
  const [all, setAll] = useState(false)
  const [drop, setDrop] = useState<RegRow | null>(null)
  const { data, error } = useQuery<RegRow[]>({ queryKey: ['registrations'], queryFn: () => api('/api/registrations'), refetchInterval: 30_000 })
  const over = (r: RegRow) => r.stage === 'closed' || (r.stage === 'done' && r.next === 'Finished')
  const rows = data?.filter((r) => all || !over(r)) ?? []
  const hidden = data?.filter(over).length ?? 0
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div><h1 className="text-xl font-semibold">Registration</h1><p className="text-sm text-muted-foreground">GST registrations of all your clients. New ones come from Work Tracker or the client.</p></div>
        <Button onClick={() => setMaking(true)}><Plus className="h-4 w-4" /> New registration</Button>
      </div>
      <RegTabs at="list" />
      <Problem e={error} />
      {data && !data.length && <Card><CardContent className="space-y-1 p-8 text-center"><p className="font-medium">No GST registration yet</p><p className="text-sm text-muted-foreground">Press New registration, or add a registration of the type GST Registration in Work Tracker.</p></CardContent></Card>}
      {!!rows.length && (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:whitespace-nowrap [&>th]:px-4 [&>th]:py-2.5 [&>th]:font-medium"><th>Client</th><th>Type</th><th>Now</th><th>Next step</th><th>Handled by</th><th>Needed by</th><th><span className="sr-only">Open</span></th></tr></thead>
            <tbody className="divide-y divide-border">
              {rows.map((r) => (
                <tr key={r.id} className="hover:bg-muted/40 [&>td]:px-4 [&>td]:py-3 [&>td]:align-top">
                  <td><Link to={`/gst/registration/${r.id}`} className="font-medium hover:underline">{r.client}</Link><span className="block text-xs text-muted-foreground">{[r.about, FROM[r.source]].filter(Boolean).join('. ')}</span></td>
                  <td>{r.type ?? <span className="text-muted-foreground">Not chosen yet</span>}</td>
                  <td><Badge tone={TONE[r.stage]} className="whitespace-nowrap">{r.now}</Badge></td>
                  <td>{r.next}</td>
                  <td>{r.handler ?? <span className="text-muted-foreground">Nobody yet</span>}</td>
                  <td className="whitespace-nowrap">{r.needed_by ? dmy(r.needed_by) : ''}</td>
                  <td><div className="flex items-center justify-end"><Link to={`/gst/registration/${r.id}`}><Button size="sm" variant="outline" tabIndex={-1}>Open</Button></Link>{r.can_delete && <Button size="sm" variant="ghost" className="ml-1 text-muted-foreground hover:text-danger" title="Delete" aria-label={`Delete the registration of ${r.client}`} onClick={() => setDrop(r)}><Trash2 className="h-4 w-4" /></Button>}</div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {hidden > 0 && <button type="button" className="cursor-pointer text-sm text-primary hover:underline" onClick={() => setAll(!all)}>{all ? 'Hide the finished ones' : `Show ${hidden} finished`}</button>}
      {making && <NewReg close={() => setMaking(false)} />}
      {drop && <DeleteReg r={drop} close={() => setDrop(null)} />}
    </div>
  )
}

/** For good. The work tracker keeps its own registration, which a person deletes there. */
export function DeleteReg({ r, close, done }: { r: Pick<RegRow, 'id' | 'client' | 'arn' | 'tracker_url'>; close: () => void; done?: () => void }) {
  const qc = useQueryClient()
  const go = useMutation({ mutationFn: () => api(`/api/registrations/${r.id}`, { method: 'DELETE' }), onSuccess: async () => { done?.(); await qc.invalidateQueries({ queryKey: ['registrations'] }); close() } })
  return (
    <Dialog title="Delete this registration?" close={close}>
      <div className="space-y-4 text-sm">
        <p><b className="font-medium">{r.client}.</b> Its answers, checklist, letters and the documents uploaded here are deleted for good. The client does not see it in their login any more.</p>
        {r.arn && <p className="text-danger">The application is already filed. Deleting it here changes nothing on the GST portal.</p>}
        {r.tracker_url && <p>It is not deleted in Work Tracker. If it is still there, <a href={r.tracker_url} target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">open it in Work Tracker</a> and delete it there too.</p>}
        <Problem e={go.error} />
        <div className="flex gap-2"><Button variant="danger" disabled={go.isPending} onClick={() => go.mutate()}>Delete</Button><Button variant="ghost" onClick={close}>Cancel</Button></div>
      </div>
    </Dialog>
  )
}

function NewReg({ close }: { close: () => void }) {
  const { me, client } = useAuth()
  const nav = useNavigate()
  const [id, setId] = useState(client?.id ?? 0)
  const [by, setBy] = useState('')
  const go = useMutation({ mutationFn: () => api<{ id: number }>('/api/registrations', { body: { client_id: id, needed_by: by || null } }), onSuccess: (r) => nav(`/gst/registration/${r.id}`) })
  return (
    <Dialog title="New GST registration" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <div><Label>Client</Label><Select aria-label="Client" value={id} onChange={(e) => setId(Number(e.target.value))}><option value={0}>Choose the client</option>{me?.clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select><p className="mt-1 text-xs text-muted-foreground">A new client is added first, under Clients.</p></div>
        <div><Label hint="optional">Needed by</Label><Input type="date" aria-label="Needed by" value={by} onChange={(e) => setBy(e.target.value)} /></div>
        <Problem e={go.error} />
        <Button type="submit" disabled={!id || go.isPending}>Start</Button>
      </form>
    </Dialog>
  )
}

/** The link of the work tracker's button: /open#registration=5. */
export function OpenRegistration({ tracker }: { tracker: number }) {
  const nav = useNavigate()
  const { data, error } = useQuery<{ id: number }>({ queryKey: ['find-registration', tracker], queryFn: () => api(`/api/registrations/find?tracker=${tracker}`), retry: false })
  useEffect(() => { if (data) nav(`/gst/registration/${data.id}`, { replace: true }) }, [data, nav])
  return error ? <Card className="mx-auto max-w-lg"><CardContent className="space-y-3 p-6 text-sm"><p>{error.message}</p><Link className="text-primary underline" to="/gst/registration">See all registrations</Link></CardContent></Card> : <p className="text-sm text-muted-foreground">Opening…</p>
}

export const PortalLink = ({ children = 'Open the GST portal' }: { children?: ReactNode }) => (
  <a href="https://reg.gst.gov.in/registration/" target="_blank" rel="noopener noreferrer"><Button>{children} <ExternalLink className="h-4 w-4" /></Button></a>
)
