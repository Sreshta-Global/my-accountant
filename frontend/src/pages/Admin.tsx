import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ZohoAdmin } from '@/components/Zoho'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { CoaPreviewT, DepositAccountT, ProfileT } from '@/lib/types'

const ACTIONS = ['view', 'prepare', 'approve', 'post']
const MODS = [['reco', 'Reco'], ['banking', 'Banking'], ['bills', 'Bills'], ['sales', 'Sales'], ['compliance', 'Audit'], ['statements', 'Financial statements'], ['fixed_assets', 'Fixed assets']] as const
const ZOHO_BACK: Record<string, string> = {
  connected: 'Signed in to Zoho. Link each Zoho organization below to a company in the app; nothing is linked until you click Link.',
}

export function AdminPage() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: users = [] } = useQuery<any[]>({ queryKey: ['users'], queryFn: () => api('/api/admin/users') })
  const { data: clients = [] } = useQuery<any[]>({ queryKey: ['clients'], queryFn: () => api('/api/admin/clients') })
  const done = (m: string) => () => { setMsg(m); qc.invalidateQueries(); }
  const fail = (e: Error) => setMsg(e.message)
  const [params, setParams] = useSearchParams()
  useEffect(() => {
    const z = params.get('zoho')
    if (!z) return
    setMsg(z === 'error' ? `Zoho: ${params.get('msg') ?? 'sign-in failed'}`
      : z === 'same' ? `Zoho signed in the account already connected here (${params.get('account') ?? ''}), not a new one: your browser was still signed in to it. To add another Zoho ID, sign out at accounts.zoho.com (or use a private window), then Add another Zoho account again.`
      : ZOHO_BACK[z] ?? '')
    setParams({}, { replace: true })
  }, [params, setParams])

  const [firm, setFirm] = useState({ name: me?.firm.name ?? '', logo_url: me?.firm.logo_url ?? '', primary_color: me?.firm.primary_color ?? '#1F4E79' })
  const saveFirm = useMutation({ mutationFn: () => api('/api/admin/firm', { method: 'PATCH', body: firm }), onSuccess: done('Firm branding saved.'), onError: fail })
  const [nu, setNu] = useState({ name: '', email: '', password: '', role: 'member' })
  const addUser = useMutation({ mutationFn: () => api('/api/admin/users', { body: nu }), onSuccess: done('User added.'), onError: fail })
  const [nc, setNc] = useState({ name: '', gstin: '', pan: '', state: '', org_name: '', org_id: '' })
  const addClient = useMutation({
    mutationFn: async () => {
      const c = await api('/api/admin/clients', { body: { name: nc.name, gstin: nc.gstin || null, pan: nc.pan || null, state: nc.state || null } })
      if (nc.org_name) await api(`/api/admin/clients/${c.id}/orgs`, { body: { name: nc.org_name, external_org_id: nc.org_id || null } })
    },
    onSuccess: done('Client added.'),
    onError: fail,
  })
  const setGrants = useMutation({
    mutationFn: ({ uid, cid, perms }: { uid: number; cid: number; perms: string[] }) => api(`/api/admin/users/${uid}/grants`, { method: 'PUT', body: { client_id: cid, permissions: perms } }),
    onSuccess: done('Permissions updated.'),
    onError: fail,
  })

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <h1 className="text-xl font-semibold">Admin</h1>
      {msg && <p className="text-sm">{msg}</p>}

      <Card>
        <CardHeader><CardTitle>Firm branding</CardTitle><span className="text-xs text-muted-foreground">Shown on the login page, top bar and exports</span></CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-4">
          <div className="md:col-span-2"><Label>Firm name</Label><Input value={firm.name} onChange={(e) => setFirm({ ...firm, name: e.target.value })} /></div>
          <div><Label>Logo URL</Label><Input value={firm.logo_url} onChange={(e) => setFirm({ ...firm, logo_url: e.target.value })} /></div>
          <div><Label>Brand colour</Label><Input type="color" className="p-1" value={firm.primary_color} onChange={(e) => setFirm({ ...firm, primary_color: e.target.value })} /></div>
          <div className="md:col-span-4 flex items-center justify-between text-xs text-muted-foreground">
            <span>Login link for your team: {window.location.origin}/login?firm={me?.firm.slug}</span>
            <Button size="sm" onClick={() => saveFirm.mutate()}>Save</Button>
          </div>
        </CardContent>
      </Card>

      <ZohoAdmin onMsg={setMsg} />

      <Card>
        <CardHeader><CardTitle>Users and permissions</CardTitle><span className="text-xs text-muted-foreground">Firm admins have every permission. For members, tick what they may do per client.</span></CardHeader>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">User</th><th className="px-4 py-2 font-medium">Role</th>{clients.flatMap((c) => MODS.map(([m, label]) => <th key={`${c.id}-${m}`} className="px-4 py-2 font-medium">{c.name} · {label}</th>))}</tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-t border-border">
                  <td className="px-4 py-2">{u.name}<div className="text-xs text-muted-foreground">{u.email}</div></td>
                  <td className="px-4 py-2"><Badge tone={u.role === 'firm_admin' ? 'info' : 'neutral'}>{u.role === 'firm_admin' ? 'Firm admin' : 'Member'}</Badge></td>
                  {clients.flatMap((c) => MODS.map(([mod]) => {
                    const have = u.grants.filter((g: any) => g.client_id === c.id).map((g: any) => `${g.module}:${g.action}`)
                    return (
                      <td key={`${c.id}-${mod}`} className="px-4 py-2">
                        {u.role === 'firm_admin' ? <span className="text-xs text-muted-foreground">all</span> : (
                          <div className="flex flex-wrap gap-2">
                            {ACTIONS.map((a) => {
                              const p = `${mod}:${a}`
                              return (
                                <label key={a} className="flex items-center gap-1 text-xs capitalize">
                                  <input type="checkbox" checked={have.includes(p)} onChange={(e) => setGrants.mutate({ uid: u.id, cid: c.id, perms: e.target.checked ? [...have, p] : have.filter((x: string) => x !== p) })} />
                                  {a}
                                </label>
                              )
                            })}
                          </div>
                        )}
                      </td>
                    )
                  }))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <CardContent className="grid gap-3 border-t border-border md:grid-cols-5">
          <div><Label>Name</Label><Input value={nu.name} onChange={(e) => setNu({ ...nu, name: e.target.value })} /></div>
          <div><Label>Email</Label><Input value={nu.email} onChange={(e) => setNu({ ...nu, email: e.target.value })} /></div>
          <div><Label>Temporary password</Label><Input type="password" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} /></div>
          <div><Label>Role</Label><Select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}><option value="member">Member</option><option value="firm_admin">Firm admin</option></Select></div>
          <div className="flex items-end"><Button className="w-full" onClick={() => addUser.mutate()} disabled={!nu.email || !nu.password}>Add user</Button></div>
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Clients and Zoho orgs</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          {clients.map((c) => (
            <div key={c.id} className="text-sm">
              <span className="font-medium">{c.name}</span>
              <ClientGstin client={c} onMsg={setMsg} />
              <div className="text-xs text-muted-foreground">{c.orgs.map((o: any) => `${o.name} (${o.provider} ${o.external_org_id ?? ''})`).join(', ')}</div>
              <DeleteClient client={c} onMsg={setMsg} />
            </div>
          ))}
          <div className="grid gap-3 border-t border-border pt-3 md:grid-cols-6">
            <div className="md:col-span-2"><Label>Client name</Label><Input value={nc.name} onChange={(e) => setNc({ ...nc, name: e.target.value })} /></div>
            <div><Label>GSTIN</Label><Input value={nc.gstin} onChange={(e) => setNc({ ...nc, gstin: e.target.value })} /></div>
            <div><Label>Zoho org name</Label><Input value={nc.org_name} onChange={(e) => setNc({ ...nc, org_name: e.target.value })} /></div>
            <div><Label>Zoho org ID</Label><Input value={nc.org_id} onChange={(e) => setNc({ ...nc, org_id: e.target.value })} /></div>
            <div className="flex items-end"><Button className="w-full" onClick={() => addClient.mutate()} disabled={!nc.name}>Add client</Button></div>
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle>Deposit To accounts</CardTitle>
          <span className="text-xs text-muted-foreground">Upload the org's Chart of Accounts from Zoho (Accountant › Chart of Accounts › Export) so names match Zoho exactly. Every reconciliation must pick one of these.</span>
        </CardHeader>
        <CardContent className="space-y-5">
          {clients.flatMap((c) => c.orgs.map((o: any) => <OrgDeposits key={o.id} clientId={c.id} clientName={c.name} org={o} onMsg={setMsg} />))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader>
          <CardTitle className="shrink-0">File layouts</CardTitle>
          <span className="text-xs text-muted-foreground">Layouts mapped from a client's own billing sheets and statements (Map columns on New reconciliation). Each is used for that client only. To change a layout's columns, add one of its files on New reconciliation and press Change columns.</span>
        </CardHeader>
        <CardContent className="space-y-4">
          {clients.map((c) => <ClientLayouts key={c.id} client={c} onMsg={setMsg} />)}
        </CardContent>
      </Card>
    </div>
  )
}

function OrgDeposits({ clientId, clientName, org, onMsg }: { clientId: number; clientName: string; org: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', org.id], queryFn: () => api(`/api/admin/orgs/${org.id}/deposit-accounts`) })
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', clientId], queryFn: () => api(`/api/profiles?client_id=${clientId}`) })
  const statements = profiles.filter((p) => p.kind === 'statement' || p.kind === 'bank')
  const [name, setName] = useState('')
  const [def, setDef] = useState('')
  const refresh = (m: string) => () => { onMsg(m); qc.invalidateQueries({ queryKey: ['deposit', org.id] }) }
  const add = useMutation({
    mutationFn: () => api(`/api/admin/orgs/${org.id}/deposit-accounts`, { body: { name, default_profile_id: def ? Number(def) : null } }),
    onSuccess: () => { setName(''); setDef(''); refresh('Deposit account added.')() },
    onError: (e: Error) => onMsg(e.message),
  })
  const patch = useMutation({
    mutationFn: ({ id, body }: { id: number; body: any }) => api(`/api/admin/deposit-accounts/${id}`, { method: 'PATCH', body }),
    onSuccess: refresh('Deposit account updated.'),
    onError: (e: Error) => onMsg(e.message),
  })
  const pname = (id: number | null) => statements.find((p) => p.id === id)?.name
  const [coa, setCoa] = useState<CoaPreviewT | null>(null)
  const [picked, setPicked] = useState<string[]>([])
  const fileRef = useRef<HTMLInputElement>(null)
  const preview = useMutation({
    mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api<CoaPreviewT>(`/api/admin/orgs/${org.id}/deposit-accounts/chart-of-accounts`, { form }) },
    onSuccess: (p) => { setCoa(p); setPicked(p.accounts.filter((a) => a.suggested).map((a) => a.name)); onMsg('') },
    onError: (e: Error) => onMsg(e.message),
  })
  const importCoa = useMutation({
    mutationFn: () => api<{ added: string[]; updated: string[] }>(`/api/admin/orgs/${org.id}/deposit-accounts/import`, { body: { upload_id: coa!.upload_id, names: picked } }),
    onSuccess: (r) => { setCoa(null); setPicked([]); refresh(`${r.added.length} account${r.added.length === 1 ? '' : 's'} added from the Chart of Accounts${r.updated.length ? `, ${r.updated.length} already listed linked to Zoho` : ''}.`)() },
    onError: (e: Error) => onMsg(e.message),
  })
  return (
    <div className="space-y-2">
      <div className="text-sm font-medium">{clientName} <span className="font-normal text-muted-foreground">· {org.name}</span></div>
      {accounts.length === 0 && <p className="text-xs text-danger">None yet. Reconciliations for this org cannot start until one is added.</p>}
      {accounts.map((a) => (
        <div key={a.id} className="flex flex-wrap items-center gap-3 text-sm">
          <span className="w-60 truncate"><Badge tone={a.is_active ? 'info' : 'neutral'}>{a.name}</Badge></span>
          <span className="w-32 text-xs text-muted-foreground">{a.account_type ?? 'typed by hand'}{a.external_account_id ? ' · in Zoho' : ''}</span>
          <Select className="h-8 w-72 text-xs" value={a.default_profile_id ?? ''} onChange={(e) => patch.mutate({ id: a.id, body: { default_profile_id: e.target.value ? Number(e.target.value) : null } })}>
            <option value="">No default statement</option>
            {statements.map((p) => <option key={p.id} value={p.id}>Default for: {p.name}</option>)}
          </Select>
          <Input className="h-8 w-48 text-xs" defaultValue={a.invoice_ref_regex ?? ''} placeholder="Invoice series (optional)" aria-label="Invoice series pattern"
            title="Only invoices whose number fits this pattern are matched to payments into this account, e.g. ^INV-D for one outlet's series. Leave empty to allow every invoice."
            onBlur={(e) => { const v = e.target.value.trim(); if (v !== (a.invoice_ref_regex ?? '')) patch.mutate({ id: a.id, body: { invoice_ref_regex: v } }) }} />
          <button className="text-xs text-muted-foreground hover:text-foreground cursor-pointer" onClick={() => patch.mutate({ id: a.id, body: { is_active: !a.is_active } })}>
            {a.is_active ? 'Deactivate' : 'Reactivate'}
          </button>
          {a.default_profile_id && <span className="sr-only">{pname(a.default_profile_id)}</span>}
        </div>
      ))}
      {coa && (
        <div className="rounded-lg border border-border">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-border px-3 py-2 text-xs">
            <span>From <span className="font-medium">{coa.filename}</span>. Tick the accounts payments can be deposited to. Bank, cash and payment clearing accounts are ticked for you; check the rest. Only bank, cash, payment clearing, credit card and other current asset accounts are shown.</span>
            <span className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => setCoa(null)}>Cancel</Button>
              <Button size="sm" disabled={(picked.length === 0 && !coa.accounts.some((a) => a.already_listed)) || importCoa.isPending} onClick={() => importCoa.mutate()}>{picked.length ? `Add ${picked.length} account${picked.length === 1 ? '' : 's'}` : 'Link listed accounts'}</Button>
            </span>
          </div>
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
              <tr><th className="w-8 px-3 py-1.5"></th><th className="px-3 py-1.5 font-medium">Account</th><th className="px-3 py-1.5 font-medium">Type in Zoho</th><th className="px-3 py-1.5 font-medium">Status</th></tr>
            </thead>
            <tbody>
              {coa.accounts.map((a) => (
                <tr key={a.name} className="border-t border-border">
                  <td className="px-3 py-1.5">
                    <input type="checkbox" aria-label={a.name} disabled={a.already_listed} checked={a.already_listed || picked.includes(a.name)} onChange={(e) => setPicked(e.target.checked ? [...picked, a.name] : picked.filter((n) => n !== a.name))} />
                  </td>
                  <td className="px-3 py-1.5">{a.name}{a.parent && <span className="ml-1 text-xs text-muted-foreground">under {a.parent}</span>}</td>
                  <td className="px-3 py-1.5 text-xs">{a.account_type}</td>
                  <td className="px-3 py-1.5 text-xs">
                    {a.already_listed ? <Badge tone="info">Already listed, will be linked to Zoho</Badge> : !a.active_in_zoho ? <Badge tone="medium">Inactive in Zoho</Badge> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <input ref={fileRef} type="file" accept=".csv,.xlsx" className="hidden" aria-label="Chart of Accounts file" onChange={(e) => { const f = e.target.files?.[0]; if (f) preview.mutate(f); e.target.value = '' }} />
        <Button size="sm" variant="outline" disabled={preview.isPending} onClick={() => fileRef.current?.click()}>{preview.isPending ? 'Reading…' : 'Fill from Zoho Chart of Accounts'}</Button>
        <span className="self-center text-xs text-muted-foreground">or add one by hand:</span>
        <Input className="h-8 w-56" placeholder="e.g. Paytm - TBDS" value={name} onChange={(e) => setName(e.target.value)} />
        <Select className="h-8 w-72 text-xs" value={def} onChange={(e) => setDef(e.target.value)}>
          <option value="">No default statement</option>
          {statements.map((p) => <option key={p.id} value={p.id}>Default for: {p.name}</option>)}
        </Select>
        <Button size="sm" disabled={!name.trim()} onClick={() => add.mutate()}>Add account</Button>
      </div>
    </div>
  )
}

const TABLE_LABEL: Record<string, string> = {
  ledger_accounts: 'chart of accounts entries', vendors: 'vendors', deposit_accounts: 'Deposit To accounts', reco_sessions: 'reconciliations',
  records: 'statement lines', matches: 'matches', bank_sessions: 'banking sessions', bank_lines: 'bank lines', bill_batches: 'bill batches',
  bills: 'bills', uploads: 'uploaded files', bill_memory: 'remembered bill choices', bank_rules: 'bank rules', source_profiles: 'file layouts',
  rule_sets: 'matching rule sets', grants: 'user permissions', export_batches: 'export sheets', bank_exports: 'banking sheets', bill_exports: 'bill sheets',
}

function DeleteClient({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const [open, setOpen] = useState(false)
  const [typed, setTyped] = useState('')
  const { data: p } = useQuery<any>({ queryKey: ['delete-preview', client.id], queryFn: () => api(`/api/admin/clients/${client.id}/delete-preview`), enabled: open })
  const del = useMutation({
    mutationFn: () => api(`/api/admin/clients/${client.id}/delete`, { body: { confirm_name: typed } }),
    onSuccess: (r: any) => {
      onMsg(`${client.name} was deleted from the app (${r.files} file${r.files === 1 ? '' : 's'} removed). Nothing in Zoho changed.`)
      setOpen(false)
      setTyped('')
      qc.invalidateQueries()
    },
    onError: (e: Error) => onMsg(e.message),
  })
  if (!open) return <Button variant="danger" size="sm" className="mt-1" onClick={() => setOpen(true)}>Delete…</Button>
  const counts = Object.entries(p?.counts ?? {}).filter(([t]) => TABLE_LABEL[t])
  const ok = typed.trim().toLowerCase() === client.name.trim().toLowerCase()
  return (
    <div className="mt-2 space-y-2 rounded-md border border-danger/40 bg-danger/5 p-3">
      <p className="font-medium text-danger">Delete {client.name} from the app?</p>
      <p className="text-xs">This removes the company{p?.orgs?.length ? ` and ${p.orgs.join(', ')}` : ''} and everything kept for it in the app. It can't be undone. Nothing in Zoho is changed, and the audit trail is kept.</p>
      {!p ? <p className="text-xs text-muted-foreground">Checking what it holds…</p> : (
        <>
          {counts.length > 0 && <ul className="list-disc pl-5 text-xs">{counts.map(([t, n]) => <li key={t}>{String(n)} {TABLE_LABEL[t]}</li>)}</ul>}
          {p.blockers.length > 0
            ? <p className="text-xs text-danger">Can't delete yet: {p.blockers.join(' ')}</p>
            : (
              <div className="flex flex-wrap items-end gap-2">
                <div className="min-w-64 flex-1"><Label>Type the company's name to confirm</Label><Input value={typed} onChange={(e) => setTyped(e.target.value)} placeholder={client.name} /></div>
                <Button variant="danger" disabled={!ok || del.isPending} onClick={() => del.mutate()}>{del.isPending ? 'Deleting…' : 'Delete permanently'}</Button>
              </div>
            )}
        </>
      )}
      <Button variant="ghost" size="sm" onClick={() => { setOpen(false); setTyped('') }}>Cancel</Button>
    </div>
  )
}

/** The company's own GSTIN, changeable here (firm admin). Saving checks every bill under review again. */
function ClientGstin({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const [edit, setEdit] = useState(false)
  const [g, setG] = useState('')
  const [sure, setSure] = useState(false)
  const value = g.toUpperCase().trim()
  const save = useMutation({
    mutationFn: () => api(`/api/clients/${client.id}/gstin`, { method: 'PUT', body: { gstin: value } }),
    onSuccess: (r: any) => {
      onMsg(`${client.name}: GSTIN changed to ${r.gstin}. ${r.rechecked} bill${r.rechecked === 1 ? '' : 's'} under review checked again.`)
      setEdit(false); setSure(false)
      qc.invalidateQueries({ queryKey: ['admin-clients'] }); qc.invalidateQueries({ queryKey: ['clients'] })
      qc.invalidateQueries({ queryKey: ['company-gstin'] }); qc.invalidateQueries({ queryKey: ['bill-review'] })
    },
    onError: (e: Error) => { onMsg(e.message); setSure(false) },
  })
  if (!edit)
    return (
      <span className="ml-2 text-xs text-muted-foreground">
        {client.gstin ? <>GSTIN <span className="font-mono">{client.gstin}</span></> : 'No GSTIN'}
        <button className="ml-1.5 cursor-pointer text-primary hover:underline" onClick={() => { setG(client.gstin ?? ''); setEdit(true) }}>change</button>
      </span>
    )
  return (
    <span className="ml-2 inline-flex flex-wrap items-center gap-1.5 text-xs">
      <Input className="h-7 w-48 font-mono text-xs" value={g} autoFocus aria-label="Company GSTIN" onChange={(e) => { setG(e.target.value); setSure(false) }} />
      {sure ? (
        <>
          <span>Change {client.name}'s GSTIN from {client.gstin ?? 'blank'} to <span className="font-mono">{value}</span>? Bills under review are checked again.</span>
          <Button size="sm" disabled={save.isPending} onClick={() => save.mutate()}>Yes, change it</Button>
        </>
      ) : (
        <Button size="sm" disabled={value.length !== 15 || value === client.gstin} onClick={() => setSure(true)}>Save</Button>
      )}
      <Button size="sm" variant="outline" onClick={() => { setEdit(false); setSure(false) }}>Cancel</Button>
    </span>
  )
}

function ClientLayouts({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', client.id], queryFn: () => api(`/api/profiles?client_id=${client.id}`) })
  const [names, setNames] = useState<Record<number, string>>({})
  const mine = profiles.filter((p) => p.client_id === client.id && ['ledger', 'statement'].includes(p.kind))
  const refresh = () => qc.invalidateQueries({ queryKey: ['profiles', client.id] })
  const rename = useMutation({
    mutationFn: (p: ProfileT) => api(`/api/profiles/${p.id}`, { method: 'PUT', body: { name: names[p.id].trim(), kind: p.kind, config: p.config, client_id: p.client_id } }),
    onSuccess: () => { refresh(); onMsg('Layout renamed.') },
    onError: (e: Error) => onMsg(e.message),
  })
  const remove = useMutation({
    mutationFn: (p: ProfileT) => api(`/api/profiles/${p.id}`, { method: 'DELETE' }),
    onSuccess: () => { refresh(); onMsg('Layout deleted.') },
    onError: (e: Error) => onMsg(e.message),
  })
  if (!mine.length) return null
  return (
    <div>
      <div className="mb-1 text-sm font-medium">{client.name}</div>
      <table className="w-full text-xs">
        <tbody>
          {mine.map((p) => {
            const m = p.config?.mapping
            const cols = m ? [...Object.values<string>(m.columns), ...Object.entries<string>(m.mode_columns ?? {}).map(([c, mode]) => `${c} → ${mode}`)].join(', ') : 'set up by the app for this client'
            return (
              <tr key={p.id} className="border-t border-border align-middle">
                <td className="w-72 py-1.5 pr-2">
                  <Input className="h-8 text-xs" value={names[p.id] ?? p.name} onChange={(e) => setNames({ ...names, [p.id]: e.target.value })} />
                </td>
                <td className="w-32 pr-2 text-muted-foreground">{p.kind === 'ledger' ? 'Billing sheet' : 'Payment statement'}</td>
                <td className="pr-2 text-muted-foreground">{cols}</td>
                <td className="w-44 whitespace-nowrap text-right">
                  <Button size="sm" variant="outline" disabled={!names[p.id]?.trim() || names[p.id] === p.name} onClick={() => rename.mutate(p)}>Rename</Button>{' '}
                  {m && <Button size="sm" variant="danger" onClick={() => { if (window.confirm(`Delete the layout "${p.name}"?`)) remove.mutate(p) }}>Delete</Button>}
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}
