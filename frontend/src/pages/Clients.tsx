import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { RefreshCw } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { ClientGstin, DeleteClient } from '@/pages/Admin'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { PersonT } from '@/lib/messages'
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
    onSuccess: () => { setNc({ name: '', gstin: '' }); setMsg('Client added. You can start its work now. Connect Zoho or Tally under Connect only if this client uses it.'); qc.invalidateQueries() },
    onError: (e: Error) => setMsg(e.message),
  })
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Clients</h1>
        <p className="text-sm text-muted-foreground">The companies you work on. Zoho or Tally is optional: a client without them is worked on from uploaded files. For one that is connected, Sync brings in the latest Chart of Accounts, bank accounts, vendors, taxes and TDS.</p>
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
                  <ReportingPartner client={fullOf(c.id)} onMsg={setMsg} />
                  <ClientGstin client={fullOf(c.id)} onMsg={setMsg} />
                  <ClientLogo client={fullOf(c.id)} onMsg={setMsg} />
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

/** The client's logo, printed on its payslips and on the letters made for it. */
function ClientLogo({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const pick = useRef<HTMLInputElement>(null)
  const { data: blob } = useQuery<Blob>({ queryKey: ['client-logo', client.id], queryFn: () => api(`/api/admin/clients/${client.id}/logo`), enabled: client.has_logo, staleTime: 300_000 })
  const [src, setSrc] = useState('')
  useEffect(() => {
    if (!blob || !client.has_logo) { setSrc(''); return }
    const u = URL.createObjectURL(blob)
    setSrc(u)
    return () => URL.revokeObjectURL(u)
  }, [blob, client.has_logo])
  const change = useMutation({
    mutationFn: (file: File | null) => {
      if (!file) return api(`/api/admin/clients/${client.id}/logo`, { method: 'DELETE' })
      const form = new FormData()
      form.append('file', file)
      return api(`/api/admin/clients/${client.id}/logo`, { form })
    },
    onSuccess: async (_, file) => { onMsg(`${client.name}: logo ${file ? 'saved. It now comes on its payslips and letters' : 'removed'}.`); await qc.invalidateQueries({ queryKey: ['clients'] }); void qc.invalidateQueries({ queryKey: ['client-logo', client.id] }) },
    onError: (e: Error) => onMsg(`${client.name}: ${e.message}`),
  })
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      Logo
      {src && <img src={src} alt={`Logo of ${client.name}`} className="h-10 max-w-40 rounded border border-border bg-white object-contain p-1" />}
      <input ref={pick} type="file" accept=".png,.jpg,.jpeg" className="hidden" aria-label={`Logo of ${client.name}, file`} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) change.mutate(f) }} />
      <button type="button" className="cursor-pointer text-primary hover:underline" disabled={change.isPending} onClick={() => pick.current?.click()}>{change.isPending ? 'Saving…' : client.has_logo ? 'change' : 'Add logo'}</button>
      {client.has_logo && !change.isPending && <button type="button" className="cursor-pointer text-primary hover:underline" onClick={() => { if (window.confirm(`Remove the logo of ${client.name}? Letters already given keep it.`)) change.mutate(null) }}>remove</button>}
      {!client.has_logo && <span>PNG or JPG, for its payslips and letters</span>}
    </div>
  )
}

/** The one person who may open every Messages group about this client. */
function ReportingPartner({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const { data: people = [] } = useQuery<PersonT[]>({ queryKey: ['chat-people', client.id], queryFn: () => api(`/api/messages/people?client_id=${client.id}`) })
  const save = useMutation({
    mutationFn: (id: number | null) => api(`/api/admin/clients/${client.id}/partner`, { method: 'PUT', body: { user_id: id } }),
    onSuccess: () => { onMsg(`${client.name}: reporting partner saved.`); qc.invalidateQueries({ queryKey: ['clients'] }); qc.invalidateQueries({ queryKey: ['chat-people'] }) },
    onError: (e: Error) => onMsg(`${client.name}: ${e.message}`),
  })
  return (
    <label className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground" title="Can open every Messages group about this client">
      Reporting partner
      <Select className="h-8 w-48 text-xs text-foreground" value={client.partner_id ?? ''} disabled={save.isPending} onChange={(e) => save.mutate(e.target.value ? Number(e.target.value) : null)}>
        <option value="">Not chosen</option>
        {people.map((p) => <option key={p.id} value={p.id}>{p.name}{p.designation ? `, ${p.designation}` : ''}</option>)}
      </Select>
    </label>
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
          {book === 'tally' && <TallyLine o={o!} />}
          {book === 'none' && 'Worked on from uploaded files'}
        </div>
        {st?.status === 'signin_needed' && <div className="text-xs text-warning">The Zoho sign-in for this company has expired. A firm admin must sign in again under Connect.</div>}
      </div>
      {book === 'zoho' && <Badge tone="high">Zoho</Badge>}
      {book === 'tally' && <Badge tone="info">Tally</Badge>}
      {book === 'none' && <Badge>No Zoho or Tally</Badge>}
      {book === 'zoho' && (
        <Button size="sm" variant="outline" disabled={!canSync(c) || st?.status !== 'connected' || sync.isPending} title={canSync(c) ? '' : 'You need Prepare access for this company'} onClick={() => sync.mutate()}>
          <RefreshCw className={sync.isPending ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} /> {sync.isPending ? 'Syncing…' : 'Sync from Zoho'}
        </Button>
      )}
      {book === 'tally' && o && <TallySync c={c} o={o} onMsg={onMsg} />}
    </div>
  )
}

type TallyStT = { tally_company: string | null; last_sync: any; pending: boolean; connector: string | null; connector_online: boolean; tally_ok: boolean; company_open: boolean; open_on?: string | null; waiting?: number }

function useTally(o: Org) {
  return useQuery<TallyStT>({ queryKey: ['tally', o.id], queryFn: () => api(`/api/orgs/${o.id}/tally`), retry: false,
    refetchInterval: (q) => (q.state.data?.pending ? 4000 : false) })
}

function TallyLine({ o }: { o: Org }) {
  const { data: t } = useTally(o)
  if (!t) return <>Tally</>
  if (!t.tally_company) return <>Tally · not mapped to a Tally company yet (a firm admin maps it under Connect › Tally)</>
  const at = t.last_sync?.at
  return <>Tally company {t.tally_company}{at ? ` · last synced ${fmtDateTime(at)}` : ' · never synced'}{t.connector ? (t.connector_online ? (t.company_open ? (t.open_on ? ` · open on ${t.open_on}` : '') : ` · waiting: open it in Tally${t.waiting ? ` (${t.waiting} waiting)` : ''}`) : ' · connector offline') : ''}{t.last_sync?.error ? ` · last read failed: ${t.last_sync.error}` : ''}</>
}

function TallySync({ c, o, onMsg }: { c: ClientT; o: Org; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const { data: t } = useTally(o)
  const sync = useMutation({
    mutationFn: () => api(`/api/orgs/${o.id}/tally/sync`, { method: 'POST' }),
    onSuccess: () => { onMsg(`${c.name}: reading Tally. Ledgers come in within a minute while Tally is open.`); qc.invalidateQueries({ queryKey: ['tally', o.id] }) },
    onError: (e: Error) => onMsg(`${c.name}: ${e.message}`),
  })
  const busy = sync.isPending || !!t?.pending
  return (
    <Button size="sm" variant="outline" disabled={!canSync(c) || !t?.tally_company || busy} title={canSync(c) ? '' : 'You need Prepare access for this company'} onClick={() => sync.mutate()}>
      <RefreshCw className={busy ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} /> {busy ? 'Reading Tally…' : 'Sync from Tally'}
    </Button>
  )
}
