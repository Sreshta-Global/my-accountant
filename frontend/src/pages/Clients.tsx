import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { ClientGstin, DeleteClient } from '@/pages/Admin'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { ClientT, Org, ZohoConnT } from '@/lib/types'
import { fmtDateTime } from '@/lib/utils'

// Every company the user may open, with where its books are and a Sync button.
// Linking, unlinking and moving books stay under Connect (firm admins only).
export function ClientsPage() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const clients = me?.clients ?? []
  const isAdmin = !!me && me.user.role !== 'member'
  // Firm admins also change the GSTIN, add and delete clients here (staff can't, and the API refuses them).
  const { data: full = [] } = useQuery<any[]>({ queryKey: ['clients'], queryFn: () => api('/api/admin/clients'), enabled: isAdmin })
  const fullOf = (id: number) => full.find((x) => x.id === id)
  const [nc, setNc] = useState({ name: '', gstin: '' })
  const addClient = useMutation({
    mutationFn: () => api('/api/admin/clients', { body: { name: nc.name, gstin: nc.gstin || null } }),
    onSuccess: () => { setNc({ name: '', gstin: '' }); setMsg('Client added. Connect it to Zoho or Tally under Connect.'); qc.invalidateQueries() },
    onError: (e: Error) => setMsg(e.message),
  })
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Clients</h1>
        <p className="text-sm text-muted-foreground">The companies you work on and where their books are kept. Sync brings in the latest Chart of Accounts, bank accounts, vendors, taxes and TDS.</p>
      </div>
      {msg && <p className="text-sm">{msg}</p>}
      <Card>
        <CardHeader><CardTitle>Companies ({clients.length})</CardTitle></CardHeader>
        <CardContent className="divide-y divide-border p-0">
          {clients.length === 0 && <p className="p-4 text-sm text-muted-foreground">No company has been given to you yet. Ask a firm admin.</p>}
          {clients.map((c) => (
            <div key={c.id}>
              {(c.orgs.length ? c.orgs : [null]).map((o) => <ClientRow key={o?.id ?? 0} c={c} o={o} onMsg={setMsg} />)}
              {isAdmin && fullOf(c.id) && (
                <div className="space-y-1 px-4 pb-3 text-sm">
                  <ClientGstin client={fullOf(c.id)} onMsg={setMsg} />
                  <DeleteClient client={fullOf(c.id)} onMsg={setMsg} />
                </div>
              )}
            </div>
          ))}
          {isAdmin && (
            <div className="grid gap-3 p-4 md:grid-cols-6">
              <div className="md:col-span-3"><Label>Client name</Label><Input value={nc.name} onChange={(e) => setNc({ ...nc, name: e.target.value })} /></div>
              <div className="md:col-span-2"><Label>GSTIN</Label><Input value={nc.gstin} onChange={(e) => setNc({ ...nc, gstin: e.target.value })} /></div>
              <div className="flex items-end"><Button className="w-full" onClick={() => addClient.mutate()} disabled={!nc.name || addClient.isPending}>Add client</Button></div>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}

const canSync = (c: ClientT) => ['banking', 'bills', 'sales'].some((m) => c.permissions.includes(`${m}:prepare`))

function ClientRow({ c, o, onMsg }: { c: ClientT; o: Org | null; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const isTally = o?.provider === 'tally'
  const { data: st } = useQuery<ZohoConnT>({ queryKey: ['zoho', o?.id], queryFn: () => api(`/api/orgs/${o!.id}/zoho`), enabled: !!o && !isTally, retry: false })
  const sync = useMutation({
    mutationFn: () => api(`/api/orgs/${o!.id}/zoho/sync`, { method: 'POST' }),
    onSuccess: () => { onMsg(`${c.name}: synced from Zoho.`); qc.invalidateQueries({ queryKey: ['zoho', o!.id] }); qc.invalidateQueries({ queryKey: ['deposit', o!.id] }) },
    onError: (e: Error) => onMsg(`${c.name}: ${e.message}`),
  })
  const book = isTally ? 'tally' : st?.status && st.status !== 'not_linked' ? 'zoho' : 'none'
  const last = st?.last_sync?.at
  return (
    <div className="flex flex-wrap items-center gap-3 px-4 py-3 text-sm">
      <div className="min-w-60 flex-1">
        <div className="font-medium">{c.name}</div>
        <div className="text-xs text-muted-foreground">
          {book === 'zoho' && <>Zoho organization {st?.zoho_org_name ?? st?.zoho_org_id}{last ? ` · last synced ${fmtDateTime(last)}` : ' · never synced'}</>}
          {book === 'tally' && <>Tally company {o?.name}</>}
          {book === 'none' && 'Not connected to Zoho or Tally yet. A firm admin connects it under Connect.'}
        </div>
        {st?.status === 'signin_needed' && <div className="text-xs text-warning">The Zoho sign-in for this company has expired. A firm admin must sign in again under Connect.</div>}
      </div>
      {book === 'zoho' && <Badge tone="high">Zoho</Badge>}
      {book === 'tally' && <Badge tone="info">Tally</Badge>}
      {book === 'none' && <Badge>Not connected</Badge>}
      {book === 'zoho' && (
        <Button size="sm" variant="outline" disabled={!canSync(c) || st?.status !== 'connected' || sync.isPending} title={canSync(c) ? '' : 'You need Prepare access for this company'} onClick={() => sync.mutate()}>
          <RefreshCw className={sync.isPending ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} /> {sync.isPending ? 'Syncing…' : 'Sync from Zoho'}
        </Button>
      )}
      {book === 'tally' && <Button size="sm" variant="outline" disabled title="The Tally connector is not installed yet"><RefreshCw className="h-3.5 w-3.5" /> Sync from Tally</Button>}
    </div>
  )
}
