import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { OrgDeposits } from '@/components/OrgDeposits'
import { ZohoAdmin } from '@/components/Zoho'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api } from '@/lib/api'

type Tab = 'zoho' | 'tally' | 'none'
type OrgRow = { id: number; name: string; provider: string; external_org_id: string | null; zoho_linked?: boolean; zoho_org_name?: string | null }
type ClientRow = { id: number; name: string; gstin: string | null; orgs: OrgRow[] }

const ZOHO_BACK: Record<string, string> = {
  connected: 'Signed in to Zoho. Connect each company to its Zoho organization below; nothing is linked until you click Link.',
}

// Where each company keeps its books: Zoho (linked to a Zoho organization), Tally, or not connected yet.
export function bookOf(c: ClientRow): Tab {
  if (c.orgs.some((o) => o.zoho_linked)) return 'zoho'
  if (c.orgs.some((o) => o.provider === 'tally')) return 'tally'
  return 'none'
}

export function ConnectPage() {
  const [params, setParams] = useSearchParams()
  const [tab, setTab] = useState<Tab>((params.get('tab') as Tab) || 'zoho')
  const [msg, setMsg] = useState('')
  const [linkFor, setLinkFor] = useState<{ client_id: number; org_id?: number; name: string } | null>(null)
  const [justSignedIn, setJustSignedIn] = useState(false)
  const { data: clients = [] } = useQuery<ClientRow[]>({ queryKey: ['clients'], queryFn: () => api('/api/admin/clients') })

  useEffect(() => {
    const z = params.get('zoho')
    if (!z) return
    setTab('zoho')
    if (z === 'connected') setJustSignedIn(true)
    setMsg(z === 'error' ? `Zoho: ${params.get('msg') ?? 'sign-in failed'}`
      : z === 'same' ? `Zoho signed in the account already connected here (${params.get('account') ?? ''}), not a new one: your browser was still signed in to it. To add another Zoho ID, sign out at accounts.zoho.com (or use a private window), then Add another Zoho account again.`
      : ZOHO_BACK[z] ?? '')
    setParams({}, { replace: true })
  }, [params, setParams])

  const count = (t: Tab) => clients.filter((c) => bookOf(c) === t).length
  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">Connect</h1>
        <p className="text-sm text-muted-foreground">Where each company keeps its books. A company is on Zoho or on Tally, and is listed under that tab with its settings.</p>
      </div>
      {msg && <p className="text-sm">{msg}</p>}
      <Tabs<Tab> value={tab} onChange={(t) => { setTab(t); setMsg(''); setLinkFor(null) }} items={[
        { value: 'zoho', label: 'Zoho connect', count: count('zoho') },
        { value: 'tally', label: 'Tally connect', count: count('tally') },
        { value: 'none', label: 'Not connected', count: count('none') },
      ]} />
      {tab === 'zoho' && <ZohoAdmin onMsg={setMsg} linkFor={linkFor} openUnlinked={justSignedIn} onLinkDone={() => setLinkFor(null)} />}
      {tab === 'tally' && <TallyConnect clients={clients.filter((c) => bookOf(c) === 'tally')} unconnected={clients.filter((c) => bookOf(c) === 'none')} onMsg={setMsg} />}
      {tab === 'none' && <NotConnected clients={clients.filter((c) => bookOf(c) === 'none')} onZoho={(c) => { setLinkFor({ client_id: c.id, org_id: c.orgs.find((o) => o.provider !== 'tally')?.id, name: c.name }); setMsg(''); setTab('zoho') }} onMsg={setMsg} />}
    </div>
  )
}

function TallyConnect({ clients, unconnected, onMsg }: { clients: ClientRow[]; unconnected: ClientRow[]; onMsg: (m: string) => void }) {
  const [adding, setAdding] = useState(false)
  const setTally = useSetTally(onMsg)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Tally connect</CardTitle>
        <span className="text-xs text-muted-foreground">Companies whose books are in Tally. Tally has no online sign-in: a small Tally connector installed beside Tally will send and receive entries. Until it is ready, use the file uploads (Tally exports) in each module.</span>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-dashed border-border p-3 text-sm">
          <span className="font-medium">Tally connector</span><Badge tone="neutral">Coming soon</Badge>
          <span className="text-xs text-muted-foreground">Download, connector key and connection status will appear here.</span>
        </div>
        <div className="space-y-2">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="text-muted-foreground">{adding ? 'Pick the company whose books are in Tally' : `${unconnected.length} companies not connected yet are hidden.`}</span>
            <Button className="ml-auto" size="sm" variant="outline" disabled={!adding && unconnected.length === 0} onClick={() => setAdding(!adding)}>{adding ? 'Hide' : 'Connect a company'}</Button>
          </div>
          {adding && (
            <div className="divide-y divide-border rounded-lg border border-border">
              {unconnected.map((c) => (
                <div key={c.id} className="flex flex-wrap items-center gap-2 px-3 py-2 text-sm">
                  <span className="font-medium">{c.name}</span>
                  <span className="text-xs text-muted-foreground">{c.gstin ? `GSTIN ${c.gstin}` : 'No GSTIN entered'}</span>
                  <Button className="ml-auto" size="sm" disabled={setTally.isPending} onClick={() => setTally.mutate(c, { onSuccess: () => setAdding(false) })}>Set as Tally</Button>
                </div>
              ))}
            </div>
          )}
          <p className="text-xs text-muted-foreground">Once the Tally connector is installed, Tally companies it finds that are not linked yet will also stay hidden here and appear only while you connect a company.</p>
        </div>
        {clients.length === 0 && <p className="text-sm text-muted-foreground">No company is set as Tally yet.</p>}
        <div className="divide-y divide-border rounded-lg border border-border">
          {clients.flatMap((c) => c.orgs.filter((o) => o.provider === 'tally').map((o) => <TallyRow key={o.id} client={c} org={o} onMsg={onMsg} />))}
        </div>
      </CardContent>
    </Card>
  )
}

function TallyRow({ client, org, onMsg }: { client: ClientRow; org: OrgRow; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState(org.name)
  const [showDeposits, setShowDeposits] = useState(false)
  const save = useMutation({
    mutationFn: (body: { provider?: string; name?: string }) => api(`/api/admin/orgs/${org.id}/books`, { method: 'PUT', body }),
    onSuccess: (_r, body) => { onMsg(body.provider === 'zoho' ? `${client.name} is no longer set as Tally; link it to a Zoho organization under Zoho connect.` : 'Saved.'); qc.invalidateQueries({ queryKey: ['clients'] }); qc.invalidateQueries({ queryKey: ['zoho-overview'] }) },
    onError: (e: Error) => onMsg(e.message),
  })
  return (
    <div className="space-y-2 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-60">
          <div className="font-medium">{client.name}</div>
          <div className="text-xs text-muted-foreground">{client.gstin ? `GSTIN ${client.gstin}` : 'No GSTIN entered'}</div>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">Company name in Tally</span>
          <Input className="h-8 w-64 text-xs" value={name} onChange={(e) => setName(e.target.value)} aria-label={`Tally company name for ${client.name}`} />
          <Button size="sm" variant="outline" disabled={!name.trim() || name.trim() === org.name || save.isPending} onClick={() => save.mutate({ name })}>Save</Button>
        </div>
        <span className="ml-auto flex items-center gap-2">
          <Badge tone="neutral">Connector not installed</Badge>
          <Button size="sm" variant="ghost" disabled={save.isPending} onClick={() => save.mutate({ provider: 'zoho' })}>Move to Zoho</Button>
        </span>
      </div>
      <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setShowDeposits(!showDeposits)}>{showDeposits ? 'Hide' : 'Show'} Deposit To accounts</button>
      {showDeposits && <div className="rounded-md border border-border p-3"><OrgDeposits clientId={client.id} clientName="" org={org} onMsg={onMsg} /></div>}
    </div>
  )
}

function useSetTally(onMsg: (m: string) => void) {
  const qc = useQueryClient()
  return useMutation({
    mutationFn: async (c: ClientRow) => {
      const o = c.orgs[0]
      if (o) await api(`/api/admin/orgs/${o.id}/books`, { method: 'PUT', body: { provider: 'tally' } })
      else await api(`/api/admin/clients/${c.id}/orgs`, { body: { name: c.name, provider: 'tally' } })
    },
    onSuccess: (_r, c) => { onMsg(`${c.name} is set as a Tally company: it is now under Tally connect.`); qc.invalidateQueries({ queryKey: ['clients'] }); qc.invalidateQueries({ queryKey: ['zoho-overview'] }) },
    onError: (e: Error) => onMsg(e.message),
  })
}

function NotConnected({ clients, onZoho, onMsg }: { clients: ClientRow[]; onZoho: (c: ClientRow) => void; onMsg: (m: string) => void }) {
  const setTally = useSetTally(onMsg)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Not connected</CardTitle>
        <span className="text-xs text-muted-foreground">Companies not linked to Zoho or set as Tally yet. Link to Zoho opens the Zoho organizations not linked yet, with this company already picked. Add new companies in Admin › Clients.</span>
      </CardHeader>
      <CardContent>
        {clients.length === 0 && <p className="text-sm text-muted-foreground">Every company is connected.</p>}
        <div className="divide-y divide-border">
          {clients.map((c) => (
            <div key={c.id} className="flex flex-wrap items-center gap-2 py-2.5 text-sm">
              <div className="min-w-60">
                <div className="font-medium">{c.name}</div>
                <div className="text-xs text-muted-foreground">{c.gstin ? `GSTIN ${c.gstin}` : 'No GSTIN entered'}{c.orgs.length ? ` · ${c.orgs.map((o) => o.name).join(', ')}` : ''}</div>
              </div>
              <span className="ml-auto flex gap-2">
                <Button size="sm" onClick={() => onZoho(c)}>Link to Zoho</Button>
                <Button size="sm" variant="outline" disabled={setTally.isPending} onClick={() => setTally.mutate(c)}>Set as Tally</Button>
              </span>
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}
