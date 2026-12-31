import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { MailboxConnect, WhatsAppConnect } from '@/components/Mail'
import { ReadyMessages } from '@/components/WhatsApp'
import { OrgDeposits } from '@/components/OrgDeposits'
import { ZohoAdmin } from '@/components/Zoho'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api, download } from '@/lib/api'
import { fmtDateTime } from '@/lib/utils'

type Tab = 'zoho' | 'tally' | 'none' | 'tracker' | 'mail' | 'whatsapp'
type OrgRow = { id: number; name: string; provider: string; external_org_id: string | null; zoho_linked?: boolean; zoho_org_name?: string | null }
type TallyCo = { name: string; guid?: string | null; books_from?: string | null; connector?: string }
type TallyConnT = { id: number; name: string; key_prefix: string; last_seen_at: string | null; online: boolean; status: any; companies: TallyCo[]; companies_at: string | null; companies_job: { status: string; error: string | null; at: string } | null; copies?: number }
type TallyOrgT = { org_id: number; tally_company: string | null; last_sync: any; pending: boolean; open_on?: string | null; post_ok?: boolean; waiting?: number }
type TallyOvT = { connectors: TallyConnT[]; companies: TallyCo[]; orgs: TallyOrgT[]; public_url: string }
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
        <p className="text-sm text-muted-foreground">Connect Zoho or Tally for the companies that use them. This is optional: the rest are worked on from uploaded files.</p>
      </div>
      {msg && <p className="text-sm">{msg}</p>}
      <Tabs<Tab> value={tab} onChange={(t) => { setTab(t); setMsg(''); setLinkFor(null) }} items={[
        { value: 'zoho', label: 'Zoho connect', count: count('zoho') },
        { value: 'tally', label: 'Tally connect', count: count('tally') },
        { value: 'none', label: 'Without Zoho or Tally', count: count('none') },
        { value: 'tracker', label: 'Work tracker' },
        { value: 'mail', label: 'Bills by email' },
        { value: 'whatsapp', label: 'WhatsApp' },
      ]} />
      {tab === 'zoho' && <ZohoAdmin onMsg={setMsg} linkFor={linkFor} openUnlinked={justSignedIn} onLinkDone={() => setLinkFor(null)} />}
      {tab === 'tally' && <TallyConnect clients={clients.filter((c) => bookOf(c) === 'tally')} unconnected={clients.filter((c) => bookOf(c) === 'none')} onMsg={setMsg} />}
      {tab === 'tracker' && <TrackerConnect />}
      {tab === 'mail' && <MailboxConnect />}
      {tab === 'whatsapp' && <><WhatsAppConnect /><ReadyMessages /></>}
      {tab === 'none' && <NotConnected clients={clients.filter((c) => bookOf(c) === 'none')} onZoho={(c) => { setLinkFor({ client_id: c.id, org_id: c.orgs.find((o) => o.provider !== 'tally')?.id, name: c.name }); setMsg(''); setTab('zoho') }} onMsg={setMsg} />}
    </div>
  )
}

function TallyConnect({ clients, unconnected, onMsg }: { clients: ClientRow[]; unconnected: ClientRow[]; onMsg: (m: string) => void }) {
  const [adding, setAdding] = useState(false)
  const setTally = useSetTally(onMsg)
  const { data: ov } = useQuery<TallyOvT>({ queryKey: ['tally-overview'], queryFn: () => api('/api/admin/tally'), refetchInterval: 10000 })
  return (
    <Card>
      <CardHeader>
        <CardTitle>Tally connect</CardTitle>
        <span className="text-xs text-muted-foreground">Companies whose books are in Tally (Tally.ERP 9 or any TallyPrime). A small Tally connector beside Tally reads from it (on the office server, and on each staff PC that opens password-protected companies: their work goes only to the PC where the company is open) over Tally's own XML link and calls this app over HTTPS. Nothing on your network is opened to the internet, and nothing is written into Tally.</span>
      </CardHeader>
      <CardContent className="space-y-4">
        <TallyConnectors ov={ov} onMsg={onMsg} />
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
        </div>
        {clients.length === 0 && <p className="text-sm text-muted-foreground">No company is set as Tally yet.</p>}
        <div className="divide-y divide-border rounded-lg border border-border">
          {clients.flatMap((c) => c.orgs.filter((o) => o.provider === 'tally').map((o) => <TallyRow key={o.id} client={c} org={o} ov={ov} onMsg={onMsg} />))}
        </div>
      </CardContent>
    </Card>
  )
}

function TallyConnectors({ ov, onMsg }: { ov?: TallyOvT; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const [name, setName] = useState('Office server')
  const [newKey, setNewKey] = useState<string | null>(null)
  const [adding, setAdding] = useState(false)
  const refresh = () => qc.invalidateQueries({ queryKey: ['tally-overview'] })
  const add = useMutation({ mutationFn: () => api<any>('/api/admin/tally/connectors', { body: { name } }), onSuccess: (r) => { setNewKey(r.key); setAdding(false); refresh() }, onError: (e: Error) => onMsg(e.message) })
  const revoke = useMutation({ mutationFn: (id: number) => api(`/api/admin/tally/connectors/${id}`, { method: 'DELETE' }), onSuccess: () => { onMsg('Connector key withdrawn: that connector can no longer reach the app.'); refresh() }, onError: (e: Error) => onMsg(e.message) })
  const reread = useMutation({ mutationFn: () => api('/api/admin/tally/companies/refresh', { method: 'POST' }), onSuccess: () => { onMsg('Asked the connector for the companies open in Tally; the list updates within a minute.'); refresh() } })
  const cs = ov?.connectors ?? []
  return (
    <div className="space-y-3 rounded-lg border border-border p-3">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Tally connector</span>
        {cs.length === 0 && <Badge tone="neutral">Not installed</Badge>}
        <span className="ml-auto flex flex-wrap gap-2">
          <Button size="sm" variant="outline" onClick={() => download('/api/admin/tally/connector.zip', 'MyAccountantTallyConnector.zip').catch((e) => onMsg(e.message))}>Download connector</Button>
          {cs.length > 0 && <Button size="sm" variant="outline" disabled={reread.isPending} onClick={() => reread.mutate()}>Read Tally companies again</Button>}
          <Button size="sm" onClick={() => { setAdding(true); setNewKey(null) }}>{cs.length ? 'Add another PC' : 'Add connector'}</Button>
        </span>
      </div>
      {adding && (
        <div className="flex flex-wrap items-end gap-2 rounded-md bg-muted/50 p-2 text-xs">
          <div className="min-w-56 flex-1"><Label hint="where it runs, e.g. Office server or Ravi's PC: one key per PC">Name</Label><Input className="h-8 text-xs" value={name} onChange={(e) => setName(e.target.value)} /></div>
          <Button size="sm" variant="outline" onClick={() => setAdding(false)}>Cancel</Button>
          <Button size="sm" disabled={!name.trim() || add.isPending} onClick={() => add.mutate()}>Create key</Button>
        </div>
      )}
      {newKey && <NewKey k={newKey} onDone={() => setNewKey(null)} />}
      {cs.map((c) => (
        <div key={c.id} className="flex flex-wrap items-center gap-2 rounded-md border border-border px-3 py-2 text-sm">
          <span className="font-medium">{c.name}</span>
          <Badge tone={c.online ? 'high' : 'neutral'}>{c.online ? 'Online' : 'Offline'}</Badge>
          {c.online && <Badge tone={c.status?.tally_ok ? 'high' : 'medium'}>{c.status?.tally_ok ? 'Tally reachable' : 'Tally not reachable'}</Badge>}
          <span className="text-xs text-muted-foreground">
            {c.last_seen_at ? `last heard ${fmtDateTime(c.last_seen_at)}` : 'not heard from yet (install it with the key)'}
            {c.status?.host ? ` · on ${c.status.host}` : ''}{c.status?.product ? ` · ${c.status.product}` : ''}
            {` · ${c.companies.length} compan${c.companies.length === 1 ? 'y' : 'ies'} open`} · key {c.key_prefix}…
          </span>
          {c.companies.length > 0 && <span className="basis-full text-xs text-muted-foreground">Open now: {c.companies.map((x) => x.name).join(', ')}</span>}
          {c.companies_job && ['queued', 'running'].includes(c.companies_job.status) && <span className="basis-full text-xs text-muted-foreground">Asking Tally for its open companies…</span>}
          {(c.copies ?? 0) > 1 && <span className="basis-full text-xs text-destructive">Two copies of this connector are checking in (an older one was left running). Restart the Tally PC, or run install.cmd from the latest download: it stops the old copy.</span>}
          {c.companies_job?.status === 'failed' && <span className="basis-full text-xs text-destructive">Reading the company list failed: {c.companies_job.error}</span>}
          {c.online && c.status?.tally_ok && c.companies_job?.status === 'done' && c.companies.length === 0 && <span className="basis-full text-xs text-warning">Tally answered but has no company open. Open (load) the companies in Tally, then press Read Tally companies again.</span>}
          {c.online && !c.status?.tally_ok && c.status?.tally_error && <span className="basis-full text-xs text-warning">Tally didn't answer at {c.status.tally_url}: open Tally with the companies loaded, and check Connectivity is set to Both / port 9000.</span>}
          <Button className="ml-auto" size="sm" variant="ghost" disabled={revoke.isPending} onClick={() => revoke.mutate(c.id)}>Withdraw key</Button>
        </div>
      ))}
    </div>
  )
}

function TallyRow({ client, org, ov, onMsg }: { client: ClientRow; org: OrgRow; ov?: TallyOvT; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const [showDeposits, setShowDeposits] = useState(false)
  const t = ov?.orgs.find((x) => x.org_id === org.id)
  const taken = new Set((ov?.orgs ?? []).filter((x) => x.org_id !== org.id && x.tally_company).map((x) => x.tally_company))
  const choices = (ov?.companies ?? []).filter((x) => !taken.has(x.name))
  const done = () => { qc.invalidateQueries({ queryKey: ['tally-overview'] }); qc.invalidateQueries({ queryKey: ['clients'] }); qc.invalidateQueries({ queryKey: ['me'] }) }
  const save = useMutation({
    mutationFn: (body: { provider?: string }) => api(`/api/admin/orgs/${org.id}/books`, { method: 'PUT', body }),
    onSuccess: () => { onMsg(`${client.name} is no longer set as Tally; link it to a Zoho organization under Zoho connect.`); done(); qc.invalidateQueries({ queryKey: ['zoho-overview'] }) },
    onError: (e: Error) => onMsg(e.message),
  })
  const map = useMutation({
    mutationFn: (company: string) => api(`/api/admin/orgs/${org.id}/tally-company`, { method: 'PUT', body: { company: company || null } }),
    onSuccess: (_r, company) => { onMsg(company ? `${client.name} mapped to Tally company ${company}. Press Sync from Tally to bring in its ledgers.` : `${client.name} unmapped.`); done() },
    onError: (e: Error) => onMsg(e.message),
  })
  const sync = useMutation({
    mutationFn: () => api(`/api/orgs/${org.id}/tally/sync`, { method: 'POST' }),
    onSuccess: () => { onMsg(`${client.name}: asked the connector to read Tally. Ledgers come in within a minute while Tally is open.`); done() },
    onError: (e: Error) => onMsg(e.message),
  })
  const last = t?.last_sync
  return (
    <div className="space-y-2 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-60">
          <div className="font-medium">{client.name}</div>
          <div className="text-xs text-muted-foreground">{client.gstin ? `GSTIN ${client.gstin}` : 'No GSTIN entered'}</div>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs text-muted-foreground">Company in Tally</span>
          <Select className="h-8 w-72 text-xs" value={t?.tally_company ?? ''} disabled={map.isPending} onChange={(e) => map.mutate(e.target.value)} aria-label={`Tally company for ${client.name}`}>
            <option value="">{choices.length ? 'Pick the company open in Tally…' : 'No Tally company found yet'}</option>
            {t?.tally_company && !choices.some((x) => x.name === t.tally_company) && <option value={t.tally_company}>{t.tally_company} (not open in Tally now)</option>}
            {choices.map((x) => <option key={x.name} value={x.name}>{x.name}{x.books_from ? ` (books from ${x.books_from})` : ''}</option>)}
          </Select>
        </div>
        <span className="ml-auto flex items-center gap-2">
          {t?.tally_company && <Button size="sm" disabled={sync.isPending || t.pending} onClick={() => sync.mutate()}>{t.pending ? (t.open_on ? 'Reading Tally…' : 'Waiting for Tally…') : 'Sync from Tally'}</Button>}
          <Button size="sm" variant="ghost" disabled={save.isPending} onClick={() => save.mutate({ provider: 'zoho' })}>Move to Zoho</Button>
        </span>
      </div>
      {t?.tally_company && (t.open_on
        ? <p className="text-xs text-muted-foreground">Open in Tally on {t.open_on} ✓{t.post_ok ? '' : ' · read only there: posting waits for a PC where posting is allowed'}{t.waiting ? ` · ${t.waiting} waiting` : ''}</p>
        : <p className="text-xs text-warning">Waiting: open {t.tally_company} in Tally (on the server or the PC of the person who works on it){t.waiting ? ` · ${t.waiting} waiting` : ''}.</p>)}
      {last?.error && <p className="text-xs text-warning">Last read failed: {last.error}</p>}
      {last?.at && <p className="text-xs text-muted-foreground">Synced {fmtDateTime(last.at)}: {last.accounts} ledgers ({last.added} new), {last.vendors ?? 0} suppliers, {last.deposit_accounts_added ?? 0} new bank/cash accounts.</p>}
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
    onSuccess: (_r, c) => { onMsg(`${c.name} is set as a Tally company: it is now under Tally connect.`); qc.invalidateQueries({ queryKey: ['clients'] }); qc.invalidateQueries({ queryKey: ['zoho-overview'] }); qc.invalidateQueries({ queryKey: ['me'] }) },
    onError: (e: Error) => onMsg(e.message),
  })
}

function NotConnected({ clients, onZoho, onMsg }: { clients: ClientRow[]; onZoho: (c: ClientRow) => void; onMsg: (m: string) => void }) {
  const setTally = useSetTally(onMsg)
  const [open, setOpen] = useState<number | null>(null)
  return (
    <Card>
      <CardHeader>
        <CardTitle>Without Zoho or Tally</CardTitle>
        <span className="text-xs text-muted-foreground">These work from uploaded files, so nothing has to be connected. For banking, bills, sales and reconciliation, press Accounts and add the company's list of accounts once. If a company starts using Zoho or Tally, connect it here at any time.</span>
      </CardHeader>
      <CardContent>
        {clients.length === 0 && <p className="text-sm text-muted-foreground">Every company is connected.</p>}
        <div className="divide-y divide-border">
          {clients.map((c) => (
            <div key={c.id} className="py-2.5 text-sm">
            <div className="flex flex-wrap items-center gap-2">
              <div className="min-w-60">
                <div className="font-medium">{c.name}</div>
                <div className="text-xs text-muted-foreground">{c.gstin ? `GSTIN ${c.gstin}` : 'No GSTIN entered'}{c.orgs.length && c.orgs.some((o) => o.name !== c.name) ? ` · ${c.orgs.map((o) => o.name).join(', ')}` : ''}</div>
              </div>
              <span className="ml-auto flex gap-2">
                {c.orgs.length > 0 && <Button size="sm" aria-expanded={open === c.id} onClick={() => setOpen(open === c.id ? null : c.id)}>{open === c.id ? 'Hide accounts' : 'Accounts'}</Button>}
                <Button size="sm" variant="outline" onClick={() => onZoho(c)}>Link to Zoho</Button>
                <Button size="sm" variant="outline" disabled={setTally.isPending} onClick={() => setTally.mutate(c)}>Set as Tally</Button>
              </span>
            </div>
            {open === c.id && c.orgs.map((o) => <div key={o.id} className="mt-2 rounded-md border border-border p-3"><OrgDeposits clientId={c.id} clientName="" org={o} own onMsg={onMsg} /></div>)}
            </div>
          ))}
        </div>
      </CardContent>
    </Card>
  )
}

// The key is masked: copy buttons put it (or the whole install command) on the clipboard without showing it,
// so it doesn't end up readable in a photo or screen share.
function NewKey({ k, onDone }: { k: string; onDone: () => void }) {
  const [show, setShow] = useState(false)
  const [copied, setCopied] = useState('')
  const cmd = `powershell -ExecutionPolicy Bypass -File .\\install.ps1 -Key ${k}`
  const copy = (text: string, what: string) => navigator.clipboard.writeText(text).then(() => setCopied(what), () => setShow(true))
  const masked = `${k.slice(0, 8)}${'•'.repeat(24)}`
  return (
    <div className="space-y-2 rounded-md border border-warning/50 bg-warning/5 p-3 text-xs">
      <p className="font-medium">Connector key, shown only now. Copy it before leaving this page, and keep it out of photos, chat and email.</p>
      <div className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 flex-1 select-all break-all rounded bg-card p-2 text-sm">{show ? k : masked}</code>
        <Button size="sm" onClick={() => copy(k, 'key')}>{copied === 'key' ? 'Key copied' : 'Copy key'}</Button>
        <Button size="sm" variant="ghost" onClick={() => setShow(!show)}>{show ? 'Hide' : 'Show'}</Button>
      </div>
      <p>On the PC with Tally: unzip <b>Download connector</b>, double-click <b>install.cmd</b>, click Yes, paste the key (right-click) and press Enter. Or, in Windows PowerShell opened as Administrator in that folder, paste the install command:</p>
      <div className="flex flex-wrap items-center gap-2">
        <code className="min-w-0 flex-1 break-all rounded bg-card p-2">powershell -ExecutionPolicy Bypass -File .\install.ps1 -Key {show ? k : masked}</code>
        <Button size="sm" variant="outline" onClick={() => copy(cmd, 'cmd')}>{copied === 'cmd' ? 'Command copied' : 'Copy install command'}</Button>
      </div>
      <p className="text-muted-foreground">If Tally runs on another office PC, add <code>-TallyUrl http://THAT-PC-IP:9000</code>. In Tally: F1 Help › Settings › Connectivity › "TallyPrime acts as" Both, port 9000 (Tally.ERP 9: F12 › Advanced Configuration).</p>
      <Button size="sm" variant="ghost" onClick={onDone}>I've copied it</Button>
    </div>
  )
}

type TrackerT = { connected: boolean; created_at: string | null; last_seen_at: string | null; clients: number }

/** The key the firm's work tracker sends compliance status with. Clients are switched on in the tracker, one at a time. */
function TrackerConnect() {
  const qc = useQueryClient()
  const { data } = useQuery<TrackerT>({ queryKey: ['tracker'], queryFn: () => api('/api/admin/tracker'), refetchInterval: 30000 })
  const [key, setKey] = useState('')
  const [copied, setCopied] = useState(false)
  const done = () => qc.invalidateQueries({ queryKey: ['tracker'] })
  const make = useMutation({ mutationFn: () => api('/api/admin/tracker/key', { method: 'POST' }), onSuccess: (r) => { setKey(r.key); setCopied(false); done() } })
  const drop = useMutation({ mutationFn: () => api('/api/admin/tracker/key', { method: 'DELETE' }), onSuccess: () => { setKey(''); done() } })
  const err = make.error ?? drop.error
  return (
    <Card>
      <CardHeader><CardTitle>Work tracker</CardTitle>{data?.connected && <Badge tone={data.last_seen_at ? 'high' : 'medium'}>{data.last_seen_at ? 'Connected' : 'Waiting for the tracker'}</Badge>}</CardHeader>
      <CardContent className="space-y-3 text-sm">
        <p>Shows your clients their compliance status from your work tracker, in their login here. The tracker sends the status only for clients you switch on there. Its remarks and saved passwords are not sent.</p>
        {data?.connected && <p className="text-muted-foreground">{data.last_seen_at ? `Last update ${fmtDateTime(data.last_seen_at)}. ` : ''}{data.clients} client{data.clients === 1 ? '' : 's'} connected.</p>}
        {key && (
          <div className="space-y-2 rounded-md border border-warning/50 bg-warning/10 p-3">
            <p className="font-medium">Copy this key now. It is shown only once.</p>
            <p>In Work Tracker, open Settings, paste it under My Accountant and press Connect. Don't send it to anyone.</p>
            <div className="flex flex-wrap gap-2"><Input readOnly type="password" aria-label="Key" value={key} className="max-w-sm" /><Button onClick={() => navigator.clipboard.writeText(key).then(() => setCopied(true))}>{copied ? 'Copied' : 'Copy key'}</Button></div>
          </div>
        )}
        {err && <p role="alert" className="text-danger">{(err as Error).message}</p>}
        <div className="flex gap-2">
          <Button variant={data?.connected ? 'outline' : 'default'} disabled={make.isPending} onClick={() => (!data?.connected || window.confirm('Make a new key? The present one stops working until you paste the new one in Work Tracker.')) && make.mutate()}>{data?.connected ? 'Make a new key' : 'Make the key'}</Button>
          {data?.connected && <Button variant="danger" disabled={drop.isPending} onClick={() => window.confirm('Withdraw the key? Clients keep seeing the last status, without updates.') && drop.mutate()}>Withdraw</Button>}
        </div>
      </CardContent>
    </Card>
  )
}
