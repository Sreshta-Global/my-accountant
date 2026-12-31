import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, Plus, RefreshCw, Send, Unplug } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { ZohoAppT, ZohoCallsT, ZohoItemT, ZohoLoginT, ZohoOrgT, ZohoOverviewT, ZohoPreviewT, ZohoResultT } from '@/lib/types'
import { fmtDateTime, money } from '@/lib/utils'
import { OrgDeposits } from '@/components/OrgDeposits'

const DC_LABEL: Record<string, string> = {
  in: 'India (zoho.in)', com: 'US (zoho.com)', eu: 'Europe (zoho.eu)', au: 'Australia', jp: 'Japan', ca: 'Canada', sa: 'Saudi Arabia', uk: 'United Kingdom',
}

// ---- Connect › Zoho ----------------------------------------------------------------
// linkFor: a company being connected from the Not connected tab; the unlinked Zoho organizations open with it pre-picked.
export function ZohoAdmin({ onMsg, linkFor, openUnlinked, onLinkDone }: {
  onMsg: (m: string) => void; linkFor?: { client_id: number; org_id?: number; name: string } | null; openUnlinked?: boolean; onLinkDone?: () => void
}) {
  const qc = useQueryClient()
  const { data: app } = useQuery<ZohoAppT>({ queryKey: ['zoho-app'], queryFn: () => api('/api/admin/zoho-app') })
  const { data: ov } = useQuery<ZohoOverviewT>({ queryKey: ['zoho-overview'], queryFn: () => api('/api/admin/zoho') })
  const [f, setF] = useState({ data_center: 'in', client_id: '', client_secret: '' })
  const [note, setNote] = useState('')
  useEffect(() => { if (app) setF((x) => ({ ...x, data_center: app.data_center, client_id: app.client_id })) }, [app])
  const dirty = !!app && (f.data_center !== app.data_center || f.client_id.trim() !== app.client_id || !!f.client_secret)
  const setOv = (o: ZohoOverviewT) => { qc.setQueryData(['zoho-overview'], o); qc.invalidateQueries({ queryKey: ['zoho'] }); qc.invalidateQueries({ queryKey: ['clients'] }); qc.invalidateQueries({ queryKey: ['me'] }) }
  const save = useMutation({
    mutationFn: () => api('/api/admin/zoho-app', { method: 'PUT', body: { ...f, client_secret: f.client_secret || null, redirect_uri: app?.redirect_uri } }),
    onSuccess: () => { setF({ ...f, client_secret: '' }); setNote(`Saved. Sign-in will use ${DC_LABEL[f.data_center] ?? f.data_center}.`); qc.invalidateQueries({ queryKey: ['zoho-app'] }) },
    onError: (e: Error) => setNote(e.message),
  })
  const connect = useMutation({
    mutationFn: (body: { data_center?: string; login_id?: number; label?: string }) => api<{ url: string }>('/api/admin/zoho/connect', { body }),
    onSuccess: (r) => { window.location.href = r.url },
    onError: (e: Error) => onMsg(e.message),
  })
  const refresh = useMutation({ mutationFn: () => api<ZohoOverviewT>('/api/admin/zoho/organizations/refresh', { method: 'POST' }), onSuccess: setOv, onError: (e: Error) => onMsg(e.message) })
  const [adding, setAdding] = useState(false)
  const [showUnlinked, setShowUnlinked] = useState(!!openUnlinked || !!linkFor)
  useEffect(() => { if (openUnlinked || linkFor) setShowUnlinked(true) }, [openUnlinked, linkFor])
  const preset = linkFor ? (linkFor.org_id ? String(linkFor.org_id) : `c:${linkFor.client_id}`) : undefined
  const [add, setAdd] = useState({ data_center: '', label: '' })
  const console_ = f.data_center === 'com' ? 'https://api-console.zoho.com' : `https://api-console.zoho.${f.data_center === 'au' ? 'com.au' : f.data_center}`
  const logins = ov?.logins ?? []
  const canSignIn = !!app?.has_secret && !dirty
  return (
    <Card id="zoho">
      <CardHeader>
        <CardTitle>Zoho connect</CardTitle>
        <span className="text-xs text-muted-foreground">Sign in with each Zoho ID you use (they can be on different data centers). Every Zoho Books organization they can open is listed; you link each to a company in the app. Nothing is linked until you click Link.</span>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-3 rounded-lg border border-border p-3">
          <div className="text-sm font-medium">1. Your firm's Zoho API client <span className="font-normal text-muted-foreground">(once for the firm)</span>{app?.has_secret && <Badge tone="high" className="ml-2">Saved</Badge>}</div>
          <ol className="list-decimal space-y-0.5 pl-5 text-xs text-muted-foreground">
            <li>Open the <a className="text-primary underline" href={console_} target="_blank" rel="noreferrer">Zoho API Console</a>, signed in as a Zoho Books admin, and choose Add Client › Server-based Applications.</li>
            <li>Client Name: your firm's name. Homepage URL: <code className="text-foreground">{app?.homepage}</code></li>
            <li>Authorized Redirect URI: <code className="select-all text-foreground">{app?.redirect_uri}</code></li>
            <li>Create, then copy the Client ID and Client Secret into the boxes below. The secret is stored encrypted and is never shown again.</li>
          </ol>
          <div className="grid gap-3 md:grid-cols-4">
            <div><Label hint="where the client was created">Data center</Label>
              <Select value={f.data_center} onChange={(e) => setF({ ...f, data_center: e.target.value })}>
                {(app?.data_centers ?? ['in']).map((d) => <option key={d} value={d}>{DC_LABEL[d] ?? d}</option>)}
              </Select></div>
            <div><Label>Client ID</Label><Input value={f.client_id} onChange={(e) => setF({ ...f, client_id: e.target.value })} placeholder="1000.XXXX" /></div>
            <div><Label hint={app?.has_secret ? 'saved; type only to change' : 'required'}>Client Secret</Label>
              <Input type="password" autoComplete="off" value={f.client_secret} onChange={(e) => setF({ ...f, client_secret: e.target.value })} placeholder={app?.has_secret ? '••••••••' : ''} /></div>
            <div className="flex items-end"><Button className="w-full" variant={app?.has_secret && !dirty ? 'outline' : 'default'} disabled={!f.client_id.trim() || (!app?.has_secret && !f.client_secret) || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>
          </div>
          {dirty && <p className="text-xs text-warning">Not saved yet: click Save before signing in.</p>}
          {note && !dirty && <p className="text-xs text-success">{note}</p>}
          <p className="text-xs text-muted-foreground">To sign in with Zoho IDs on other data centers (say one on the US and one on India), open the client in the console › Settings and turn on those data centers under Multi-DC, using the same credentials.</p>
        </div>

        <div className="space-y-2 rounded-lg border border-border p-3">
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="font-medium">2. Zoho accounts</span>
            {logins.length === 0 && <Badge>Not signed in</Badge>}
            <span className="ml-auto flex gap-2">
              {logins.length > 0 && <Button size="sm" variant="outline" disabled={refresh.isPending} onClick={() => refresh.mutate()}><RefreshCw className={refresh.isPending ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} /> Refresh lists</Button>}
              <Button size="sm" variant={logins.length ? 'outline' : 'default'} disabled={!canSignIn} title={dirty ? 'Save the changes first' : app?.has_secret ? '' : 'Save the API client first'}
                onClick={() => { setAdd({ data_center: app?.data_center ?? 'in', label: '' }); setAdding(true) }}><Plus className="h-3.5 w-3.5" /> {logins.length ? 'Add another Zoho account' : 'Connect to Zoho'}</Button>
            </span>
          </div>
          {adding && (
            <div className="flex flex-wrap items-end gap-2 rounded-md bg-muted/50 p-2 text-xs">
              <div className="min-w-56 flex-1"><Label hint="your name for it, e.g. the Zoho email">Name</Label>
                <Input className="h-8 text-xs" value={add.label} onChange={(e) => setAdd({ ...add, label: e.target.value })} placeholder="sreshtaglobal (India)" /></div>
              <Button size="sm" variant="outline" onClick={() => setAdding(false)}>Cancel</Button>
              <Button size="sm" disabled={connect.isPending} onClick={() => connect.mutate({ data_center: add.data_center, label: add.label || undefined })}>Sign in at Zoho</Button>
              <p className="basis-full text-muted-foreground">Sign in on Zoho's page with the Zoho ID you want to add, whichever data center it is on: Zoho sends it to the right one (the API client needs Multi-DC turned on for it). Accounts already connected stay connected. If this browser is still signed in to Zoho with another ID, Zoho uses that one without asking: sign out at {app ? (DC_LABEL[app.data_center] ?? app.data_center) : 'Zoho'} accounts first, or use a private window.</p>
            </div>
          )}
          {logins.map((lg) => <ZohoLoginRow key={lg.id} lg={lg} ov={ov!} canSignIn={canSignIn} onConnect={(b) => connect.mutate(b)} onOv={setOv} onMsg={onMsg} />)}
        </div>

        {ov && ov.organizations.some((z) => z.linked) && (
          <div className="space-y-2">
            <div className="text-sm font-medium">3. Companies on Zoho <span className="font-normal text-muted-foreground">({ov.organizations.filter((z) => z.linked).length})</span></div>
            <div className="divide-y divide-border rounded-lg border border-border">
              {ov.organizations.filter((z) => z.linked).sort((a, b) => (a.linked!.client_name ?? '').localeCompare(b.linked!.client_name ?? ''))
                .map((z) => <ZohoOrgRow key={z.organization_id} z={z} ov={ov} onOv={setOv} onMsg={onMsg} />)}
            </div>
          </div>
        )}
        {ov && linkFor && !ov.organizations.some((z) => !z.linked) && <p className="text-sm text-warning">Every Zoho organization the signed-in accounts can see is already linked. To connect {linkFor.name}, sign in with the Zoho ID that has its organization (Add another Zoho account), then pick it.</p>}
        {ov && ov.organizations.some((z) => !z.linked) && (
          <div className="space-y-2">
            <div className="flex flex-wrap items-center gap-2 text-sm">
              {showUnlinked
                ? <span className="font-medium">{linkFor ? `Connecting ${linkFor.name}: pick its Zoho organization below and click Link` : 'Zoho organizations not linked yet'} <span className="font-normal text-muted-foreground">({ov.organizations.filter((z) => !z.linked).length})</span></span>
                : <span className="text-muted-foreground">{ov.organizations.filter((z) => !z.linked).length} Zoho organizations not linked to any company are hidden.</span>}
              <span className="ml-auto flex gap-2">
                {showUnlinked && linkFor && <Button size="sm" variant="ghost" onClick={() => { setShowUnlinked(false); onLinkDone?.() }}>Cancel</Button>}
                {!linkFor && <Button size="sm" variant="outline" onClick={() => setShowUnlinked(!showUnlinked)}>{showUnlinked ? 'Hide' : <><Plus className="h-3.5 w-3.5" /> Connect a company</>}</Button>}
              </span>
            </div>
            {showUnlinked && (
              <div className="divide-y divide-border rounded-lg border border-border">
                {ov.organizations.filter((z) => !z.linked).map((z) => <ZohoOrgRow key={`${z.organization_id}-${preset ?? ''}`} z={z} ov={ov} onOv={(o) => { setOv(o); if (linkFor && o.organizations.some((x) => x.linked && (x.linked.client_id === linkFor.client_id))) { setShowUnlinked(false); onLinkDone?.() } }} onMsg={onMsg} preset={preset} />)}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function ZohoLoginRow({ lg, ov, canSignIn, onConnect, onOv, onMsg }: {
  lg: ZohoLoginT; ov: ZohoOverviewT; canSignIn: boolean; onConnect: (b: { login_id: number }) => void; onOv: (o: ZohoOverviewT) => void; onMsg: (m: string) => void
}) {
  const [name, setName] = useState<string | null>(null)
  const [confirmOut, setConfirmOut] = useState(false)
  const rename = useMutation({ mutationFn: () => api<ZohoOverviewT>(`/api/admin/zoho/logins/${lg.id}`, { method: 'PUT', body: { label: name ?? '' } }),
    onSuccess: (o) => { setName(null); onOv(o) }, onError: (e: Error) => onMsg(e.message) })
  const signOut = useMutation({ mutationFn: () => api<ZohoOverviewT>(`/api/admin/zoho/logins/${lg.id}`, { method: 'DELETE' }),
    onSuccess: (o) => { onOv(o); onMsg(`Signed out of ${lg.label}. Its links are kept for when you sign in again; other accounts are untouched.`) }, onError: (e: Error) => onMsg(e.message) })
  const linked = ov.organizations.filter((z) => z.login_id === lg.id && z.linked).length
  return (
    <div className="space-y-1 rounded-md border border-border px-3 py-2">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        {name === null ? <span className="font-medium">{lg.label}</span>
          : <Input className="h-7 w-64 text-xs" value={name} autoFocus aria-label="Account name" onChange={(e) => setName(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') rename.mutate() }} />}
        {name === null ? <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setName(lg.label)}>rename</button>
          : <><Button size="sm" variant="outline" onClick={() => setName(null)}>Cancel</Button><Button size="sm" onClick={() => rename.mutate()}>Save</Button></>}
        {lg.data_center && <Badge>{DC_LABEL[lg.data_center] ?? lg.data_center}</Badge>}
        {lg.status === 'connected' ? <Badge tone="high">Signed in · {lg.organizations} organization{lg.organizations === 1 ? '' : 's'} · {linked} linked</Badge> : <Badge tone="low">Sign in again</Badge>}
        <span className="ml-auto flex items-center gap-2">
          <Button size="sm" variant="outline" disabled={!canSignIn} onClick={() => onConnect({ login_id: lg.id })}>Sign in again</Button>
          {confirmOut ? <span className="flex items-center gap-1 text-xs">Sign out of this account?
            <Button size="sm" variant="outline" onClick={() => setConfirmOut(false)}>Cancel</Button>
            <Button size="sm" variant="danger" disabled={signOut.isPending} onClick={() => signOut.mutate()}>Sign out</Button></span>
            : <Button size="sm" variant="danger" onClick={() => setConfirmOut(true)} title={`Sign out of ${lg.label}`}><Unplug className="h-3.5 w-3.5" /></Button>}
        </span>
      </div>
      {lg.missing_scopes?.length > 0 && <p className="flex items-center gap-1 text-xs text-[oklch(0.45_0.1_70)]"><AlertTriangle className="h-3.5 w-3.5" /> The app now also needs permission to {lg.missing_scopes.join(', ')}. Click Sign in again and Accept once; the links stay as they are.</p>}
      {lg.last_error && <p className="flex items-center gap-1 text-xs text-danger"><AlertTriangle className="h-3.5 w-3.5" /> {lg.last_error}</p>}
      {lg.status === 'connected' && lg.organizations === 0 && (
        <p className="flex items-start gap-1 rounded-md border border-warning/40 bg-warning/10 px-2 py-1.5 text-xs"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          This Zoho sign-in has no Zoho Books organizations. Sign in with the Zoho ID you use to open Books, on the data center your Books address shows (books.zoho.in is India, books.zoho.com is US).</p>
      )}
      <p className="text-xs text-muted-foreground">Signed in {fmtDateTime(lg.connected_at)}{lg.organizations_at ? ` · list read ${fmtDateTime(lg.organizations_at)}` : ''}</p>
    </div>
  )
}

function ZohoOrgRow({ z, ov, onOv, onMsg, preset }: { z: ZohoOrgT; ov: ZohoOverviewT; onOv: (o: ZohoOverviewT) => void; onMsg: (m: string) => void; preset?: string }) {
  const qc = useQueryClient()
  const free = ov.app_orgs.filter((o) => !o.zoho_org_id || o.zoho_org_id === z.organization_id)
    .filter((o) => !ov.organizations.some((x) => x.linked?.org_id === o.org_id))
  const [pick, setPick] = useState<string>(preset ?? (z.suggested_org_id ? String(z.suggested_org_id) : ''))
  const [confirmNew, setConfirmNew] = useState(false)
  const [sync, setSync] = useState<any>(null)
  const [showLog, setShowLog] = useState(false)
  const [showDeposits, setShowDeposits] = useState(false)
  const link = useMutation({
    mutationFn: (body: any) => api<ZohoOverviewT>('/api/admin/zoho/links', { body: { zoho_org_id: z.organization_id, ...body } }),
    onSuccess: (o, body) => { setConfirmNew(false); onOv(o); onMsg(body.new_client ? `${z.name} added as a new client and linked. Run Sync from Zoho next.` : `${z.name} linked. Run Sync from Zoho next.`) },
    onError: (e: Error) => onMsg(e.message),
  })
  const unlink = useMutation({
    mutationFn: () => api<ZohoOverviewT>(`/api/admin/zoho/links/${z.linked!.org_id}`, { method: 'DELETE' }),
    onSuccess: (o) => { onOv(o); onMsg(`${z.name} unlinked.`) },
    onError: (e: Error) => onMsg(e.message),
  })
  const doSync = useMutation({
    mutationFn: () => api(`/api/orgs/${z.linked!.org_id}/zoho/sync`, { method: 'POST' }),
    onSuccess: (r) => { setSync(r); onMsg(''); qc.invalidateQueries({ queryKey: ['zoho-overview'] }); qc.invalidateQueries({ queryKey: ['deposit', z.linked!.org_id] }) },
    onError: (e: Error) => onMsg(e.message),
  })
  const last = z.linked?.last_sync
  return (
    <div className="space-y-2 px-3 py-2.5 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <div className="min-w-60">
          <div className="font-medium">{z.name}</div>
          <div className="text-xs text-muted-foreground">Zoho org {z.organization_id}{z.gst_no ? ` · GSTIN ${z.gst_no}` : ''}{z.missing ? ' · no Zoho account signed in here sees it now' : ''}{ov.logins.length > 1 && z.login_id ? ` · via ${ov.logins.find((l) => l.id === z.login_id)?.label ?? 'a removed sign-in'}` : ''}</div>
        </div>
        <span className="ml-auto flex flex-wrap items-center gap-2">
          {z.linked ? (
            <>
              <Badge tone="high">Linked to {z.linked.client_name}{z.linked.org_name !== z.linked.client_name ? ` · ${z.linked.org_name}` : ''}</Badge>
              <Button size="sm" disabled={doSync.isPending || !!z.missing || ov.logins.find((l) => l.id === z.login_id)?.status !== 'connected'} onClick={() => doSync.mutate()}><RefreshCw className={doSync.isPending ? 'h-3.5 w-3.5 animate-spin' : 'h-3.5 w-3.5'} /> {doSync.isPending ? 'Syncing…' : 'Sync from Zoho'}</Button>
              <Button size="sm" variant="ghost" disabled={unlink.isPending} onClick={() => unlink.mutate()}>Unlink</Button>
            </>
          ) : confirmNew ? (
            <>
              <span className="text-xs">Add <span className="font-medium">{z.name}</span> as a new client{z.gst_no ? ` (GSTIN ${z.gst_no})` : ''} and link it?</span>
              <Button size="sm" variant="outline" onClick={() => setConfirmNew(false)}>Cancel</Button>
              <Button size="sm" disabled={link.isPending} onClick={() => link.mutate({ new_client: true })}><Plus className="h-3.5 w-3.5" /> Yes, add</Button>
            </>
          ) : (
            <>
              <Select className="h-8 w-72 text-xs" value={pick} onChange={(e) => setPick(e.target.value)} aria-label={`App company for ${z.name}`}>
                <option value="">Which company in the app is this?</option>
                {free.map((o) => <option key={o.org_id} value={o.org_id}>{o.client_name}{o.org_name !== o.client_name ? ` · ${o.org_name}` : ''}{o.org_id === z.suggested_org_id ? ' (looks like a match)' : ''}</option>)}
                {(ov.app_clients_without_org ?? []).map((c) => <option key={`c${c.client_id}`} value={`c:${c.client_id}`}>{c.client_name} (not connected yet)</option>)}
              </Select>
              <Button size="sm" disabled={!pick || link.isPending} onClick={() => link.mutate(pick.startsWith('c:') ? { client_id: Number(pick.slice(2)) } : { org_id: Number(pick) })}>Link</Button>
              <span className="text-xs text-muted-foreground">or</span>
              <Button size="sm" variant="outline" onClick={() => setConfirmNew(true)}><Plus className="h-3.5 w-3.5" /> Add as new client</Button>
            </>
          )}
        </span>
      </div>
      {sync && (
        <p className="text-xs"><Check className="mr-1 inline h-3.5 w-3.5 text-success" />
          {sync.accounts.accounts} accounts ({sync.accounts.added} new{sync.accounts.deactivated ? `, ${sync.accounts.deactivated} no longer in Zoho` : ''}) ·
          {' '}{sync.bank_accounts.bank_accounts} bank account{sync.bank_accounts.bank_accounts === 1 ? '' : 's'} ({sync.bank_accounts.added} new) ·
          {' '}{sync.vendors.vendors} vendors ({sync.vendors.added} new, {sync.vendors.with_gstin} with GSTIN)
        </p>
      )}
      {!sync && last?.at && <p className="text-xs text-muted-foreground">Last synced {fmtDateTime(last.at)}: {last.accounts?.accounts} accounts, {last.bank_accounts?.bank_accounts} bank accounts, {last.vendors?.vendors} vendors.</p>}
      {z.linked && <ZohoCalls orgId={z.linked.org_id} calls={z.linked.zoho_calls} onOv={onOv} onMsg={onMsg} />}
      {z.linked && (
        <div className="flex gap-4">
          <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setShowDeposits(!showDeposits)}>{showDeposits ? 'Hide' : 'Show'} Deposit To accounts</button>
          <button className="cursor-pointer text-xs text-primary hover:underline" onClick={() => setShowLog(!showLog)}>{showLog ? 'Hide' : 'Show'} what was sent to Zoho</button>
        </div>
      )}
      {showDeposits && z.linked && (
        <div className="rounded-md border border-border p-3">
          <p className="mb-2 text-xs text-muted-foreground">Accounts payments can be deposited to, for reconciliation and banking. Sync from Zoho fills them from the Chart of Accounts, or upload Zoho's Chart of Accounts export.</p>
          <OrgDeposits clientId={z.linked.client_id} clientName="" org={{ id: z.linked.org_id, name: z.linked.org_name }} onMsg={onMsg} />
        </div>
      )}
      {showLog && z.linked && <PostLog orgId={z.linked.org_id} />}
    </div>
  )
}

function PostLog({ orgId }: { orgId: number }) {
  const qc = useQueryClient()
  const { data = [] } = useQuery<any[]>({ queryKey: ['zoho-posts', orgId], queryFn: () => api(`/api/orgs/${orgId}/zoho/posts`) })
  const resolve = useMutation({
    mutationFn: ({ id, yes }: { id: number; yes: boolean }) => api(`/api/zoho-posts/${id}/resolve`, { body: { posted_in_zoho: yes } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['zoho-posts', orgId] }),
  })
  if (!data.length) return <p className="text-xs text-muted-foreground">Nothing sent yet.</p>
  return (
    <table className="w-full text-xs">
      <thead className="text-left text-muted-foreground"><tr><th className="py-1 font-medium">When</th><th className="font-medium">What</th><th className="font-medium">Status</th><th className="font-medium">Zoho id</th><th /></tr></thead>
      <tbody>
        {data.map((p) => (
          <tr key={p.id} className="border-t border-border">
            <td className="py-1">{fmtDateTime(p.created_at)}</td>
            <td>{p.entity_type.replace('_', ' ')} #{p.entity_id} · {p.action}</td>
            <td><Badge tone={p.status === 'posted' ? 'high' : p.status === 'failed' ? 'low' : 'medium'}>{p.status === 'posting' ? 'no answer from Zoho' : p.status}</Badge>
              {p.error && <div className="text-danger">{p.error}</div>}</td>
            <td>{p.zoho_id}</td>
            <td className="text-right">{p.status === 'posting' && (
              <span className="flex justify-end gap-1">
                <span className="self-center text-muted-foreground">Check Zoho. Is it there?</span>
                <Button size="sm" variant="outline" onClick={() => resolve.mutate({ id: p.id, yes: true })}>Yes</Button>
                <Button size="sm" variant="outline" onClick={() => resolve.mutate({ id: p.id, yes: false })}>No, allow again</Button>
              </span>
            )}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

// ---- Post to Zoho (banking sessions and bill batches) -----------------------------------
const ACTION_LABEL: Record<string, string> = {
  customerpayments: 'Customer payment', customerpayment: 'Customer payment', vendorpayments: 'Vendor payment', expense: 'Expense', bill: 'Bill',
  other_income: 'Other income', salary: 'Salary', transfer_fund: 'Transfer', owner_contribution: "Owner's contribution", owner_drawings: 'Drawings',
}

export function PostToZoho({ previewUrl, postUrl, queryKey, canPost, intro, onPosted, reopen }: {
  previewUrl: string; postUrl: string; queryKey: unknown[]; canPost: boolean; intro: string; onPosted: () => void
  reopen?: (item: ZohoItemT) => Promise<void>
}) {
  const qc = useQueryClient()
  const { data, isLoading, error } = useQuery<ZohoPreviewT>({ queryKey, queryFn: () => api(previewUrl) })
  const [sel, setSel] = useState<string[]>([])
  const [confirm, setConfirm] = useState<string[] | null>(null)
  const [results, setResults] = useState<ZohoResultT[]>([])
  const back = useMutation({
    mutationFn: (it: ZohoItemT) => reopen!(it),
    onSuccess: () => { qc.invalidateQueries({ queryKey }); onPosted() },
    onError: (e: Error) => setResults([{ ref: '', entity_type: '', entity_id: 0, action: '', label: '', amount: '0', problem: null, posted: null, attach: false, last_error: null, result: 'failed', message: e.message }]),
  })
  const post = useMutation({
    mutationFn: (refs: string[]) => api<{ results: ZohoResultT[] }>(postUrl, { body: { refs } }),
    onSuccess: (r) => { setResults(r.results); setSel([]); setConfirm(null); qc.invalidateQueries({ queryKey }); onPosted() },
    onError: (e: Error) => { setResults([{ ref: '', entity_type: '', entity_id: 0, action: '', label: '', amount: '0', problem: null, posted: null, attach: false, last_error: null, result: 'failed', message: e.message }]); setConfirm(null) },
  })
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>
  if (error) return <p className="text-sm text-danger">{(error as Error).message}</p>
  if (!data) return null
  if (data.error) return <p className="text-sm text-danger">{data.error}</p>
  const ready = data.items.filter((i) => !i.problem && !i.posted)
  const anyPosted = data.posted > 0
  const total = (refs: string[]) => data.items.filter((i) => refs.includes(i.ref)).reduce((s, i) => s + Number(i.amount), 0)
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">{intro} Each entry is sent once; the app keeps a record of every post with Zoho's id.</p>
      {!anyPosted && ready.length > 0 && (
        <p className="flex items-center gap-1 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-xs"><AlertTriangle className="h-3.5 w-3.5" />
          Nothing has been posted from here yet. Post one entry first and check it in Zoho before sending the rest.</p>
      )}
      {results.length > 0 && (
        <Card><CardContent className="space-y-1 p-3 text-sm">
          {results.map((r, k) => (
            <div key={r.ref || k} className={r.result === 'posted' ? '' : r.result === 'skipped' ? 'text-muted-foreground' : 'text-danger'}>
              {r.result === 'posted' ? <Check className="mr-1 inline h-3.5 w-3.5 text-success" /> : <AlertTriangle className="mr-1 inline h-3.5 w-3.5" />}
              {r.label && `${r.label}: `}{r.result === 'posted' ? `posted (Zoho id ${r.zoho_id ?? '?'})${r.attachment ? `, ${r.attachment}` : ''}` : r.message}
            </div>
          ))}
        </CardContent></Card>
      )}
      <Card className="divide-y divide-border">
        {data.items.length === 0 && <p className="p-6 text-sm text-muted-foreground">Nothing approved yet. Approve entries first; they appear here to post.</p>}
        {data.items.map((i) => {
          const can = !i.problem && !i.posted
          return (
            <label key={i.ref} className="grid cursor-pointer items-center gap-3 px-4 py-2 text-sm md:grid-cols-[24px_140px_minmax(0,1fr)_120px_minmax(0,1fr)_auto]">
              <input type="checkbox" disabled={!can || !canPost} checked={sel.includes(i.ref)} onChange={(e) => setSel(e.target.checked ? [...sel, i.ref] : sel.filter((x) => x !== i.ref))} aria-label={i.label} />
              <span><Badge tone="info">{ACTION_LABEL[i.action] ?? ACTION_LABEL[i.action.split(':')[0]] ?? i.action}</Badge></span>
              <span className="truncate">{i.label}{i.attach && <span className="ml-1 text-xs text-muted-foreground">+ file</span>}</span>
              <span className="text-right tabular-nums">{money(i.amount)}</span>
              <span className="text-xs">{i.posted ? <Badge tone={['posted', 'in_zoho'].includes(i.posted.status) ? 'high' : 'medium'}>{i.posted.status === 'in_zoho' ? 'Already in Zoho' : i.posted.status === 'posted' ? `In Zoho${i.posted.zoho_id ? ` · ${i.posted.zoho_id}` : ''}` : 'No answer from Zoho: check Connect › Zoho'}</Badge>
                : i.problem ? <span className="text-danger">{i.problem}</span>
                : i.last_error ? <span className="text-danger">Zoho refused it last time: {i.last_error}</span> : <span className="text-muted-foreground">Ready</span>}</span>
              <span>{reopen && !i.posted && (i.problem || i.last_error) && (
                <Button size="sm" variant="outline" disabled={back.isPending} onClick={(e) => { e.preventDefault(); back.mutate(i) }}>Back to review</Button>
              )}</span>
            </label>
          )
        })}
      </Card>
      {canPost ? (
        confirm ? (
          <div className="flex flex-wrap items-center justify-end gap-2 rounded-md border border-primary/30 bg-primary/5 px-3 py-2 text-sm">
            <span>Send {confirm.length} entr{confirm.length === 1 ? 'y' : 'ies'} totalling {money(total(confirm))} to Zoho Books? This can't be undone from here.</span>
            <Button size="sm" variant="outline" onClick={() => setConfirm(null)}>Cancel</Button>
            <Button size="sm" disabled={post.isPending} onClick={() => post.mutate(confirm)}><Send className="h-3.5 w-3.5" /> {post.isPending ? 'Posting…' : 'Yes, post'}</Button>
          </div>
        ) : (
          <div className="flex flex-wrap justify-end gap-2">
            {ready.length > 0 && <Button size="sm" variant="outline" onClick={() => setSel(sel.length === ready.length ? [] : ready.map((i) => i.ref))}>{sel.length === ready.length ? 'Clear' : 'Select all ready'}</Button>}
            {!anyPosted && ready.length > 0 && sel.length !== 1 && <Button size="sm" onClick={() => setConfirm([ready[0].ref])}>Post the first one only</Button>}
            <Button size="sm" disabled={!sel.length} onClick={() => setConfirm(sel)}><Send className="h-3.5 w-3.5" /> Post {sel.length || ''} selected</Button>
          </div>
        )
      ) : <p className="text-right text-xs text-muted-foreground">You need the post permission to send entries to Zoho.</p>}
    </div>
  )
}

/** The API calls a day on the company's Zoho plan: a reading run (GST audit, Returns vs books) uses up to 90% of it. */
function ZohoCalls({ orgId, calls, onOv, onMsg }: { orgId: number; calls?: ZohoCallsT; onOv: (o: ZohoOverviewT) => void; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const [v, setV] = useState(calls?.limit ? String(calls.limit) : '')
  const [edit, setEdit] = useState(false)
  const save = useMutation({
    mutationFn: () => api(`/api/admin/zoho/orgs/${orgId}/calls`, { method: 'PUT', body: { limit: v.trim() ? Number(v.replace(/[, ]/g, '')) : null } }),
    onSuccess: async () => { setEdit(false); onMsg(''); const o = await api<ZohoOverviewT>('/api/admin/zoho'); onOv(o); qc.invalidateQueries({ queryKey: ['zoho-overview'] }) },
    onError: (e: Error) => onMsg(e.message),
  })
  if (!calls) return null
  const n = (x: number) => x.toLocaleString('en-IN')
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
      {edit ? (
        <>
          <span>Zoho API calls a day on this company's plan</span>
          <Input className="h-7 w-28 text-xs" inputMode="numeric" value={v} onChange={(e) => setV(e.target.value)} placeholder="e.g. 20000" aria-label="Zoho API calls a day" />
          <Button size="sm" disabled={save.isPending} onClick={() => save.mutate()}>Save</Button>
          <Button size="sm" variant="ghost" onClick={() => setEdit(false)}>Cancel</Button>
          <span>Leave empty to stop each run at {n(calls.default_run)} calls. A run keeps {Math.round(calls.reserve * 100)}% of the day back for Zoho's screens, posting and other apps.</span>
        </>
      ) : (
        <>
          <span>Zoho API calls: {calls.limit ? `${n(calls.limit)} a day on the plan · ${n(calls.used_today)} used by the app today · a run can read up to ${n(calls.run_budget)} more now` : `allowance not set, so each GST audit run stops at ${n(calls.default_run)} calls · ${n(calls.used_today)} used by the app today`}</span>
          <button className="cursor-pointer text-primary hover:underline" onClick={() => { setV(calls.limit ? String(calls.limit) : ''); setEdit(true) }}>{calls.limit ? 'Change' : 'Set the daily allowance'}</button>
        </>
      )}
    </div>
  )
}
