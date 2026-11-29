import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { DepositAccountT, ProfileT } from '@/lib/types'

const ACTIONS = ['view', 'prepare', 'approve', 'post']

export function AdminPage() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: users = [] } = useQuery<any[]>({ queryKey: ['users'], queryFn: () => api('/api/admin/users') })
  const { data: clients = [] } = useQuery<any[]>({ queryKey: ['clients'], queryFn: () => api('/api/admin/clients') })
  const done = (m: string) => () => { setMsg(m); qc.invalidateQueries(); }
  const fail = (e: Error) => setMsg(e.message)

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

      <Card>
        <CardHeader><CardTitle>Users and permissions</CardTitle><span className="text-xs text-muted-foreground">Firm admins have every permission. For members, tick what they may do per client.</span></CardHeader>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">User</th><th className="px-4 py-2 font-medium">Role</th>{clients.map((c) => <th key={c.id} className="px-4 py-2 font-medium">{c.name} · Reco</th>)}</tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className="border-t border-border">
                  <td className="px-4 py-2">{u.name}<div className="text-xs text-muted-foreground">{u.email}</div></td>
                  <td className="px-4 py-2"><Badge tone={u.role === 'firm_admin' ? 'info' : 'neutral'}>{u.role === 'firm_admin' ? 'Firm admin' : 'Member'}</Badge></td>
                  {clients.map((c) => {
                    const have = u.grants.filter((g: any) => g.client_id === c.id).map((g: any) => `${g.module}:${g.action}`)
                    return (
                      <td key={c.id} className="px-4 py-2">
                        {u.role === 'firm_admin' ? <span className="text-xs text-muted-foreground">all</span> : (
                          <div className="flex flex-wrap gap-2">
                            {ACTIONS.map((a) => {
                              const p = `reco:${a}`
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
                  })}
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
              {c.gstin && <span className="ml-2 text-xs text-muted-foreground">GSTIN {c.gstin}</span>}
              <div className="text-xs text-muted-foreground">{c.orgs.map((o: any) => `${o.name} (${o.provider} ${o.external_org_id ?? ''})`).join(', ')}</div>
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
          <span className="text-xs text-muted-foreground">Type each name exactly as in Zoho. Every reconciliation must pick one of these.</span>
        </CardHeader>
        <CardContent className="space-y-5">
          {clients.flatMap((c) => c.orgs.map((o: any) => <OrgDeposits key={o.id} clientId={c.id} clientName={c.name} org={o} onMsg={setMsg} />))}
        </CardContent>
      </Card>
    </div>
  )
}

function OrgDeposits({ clientId, clientName, org, onMsg }: { clientId: number; clientName: string; org: any; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', org.id], queryFn: () => api(`/api/admin/orgs/${org.id}/deposit-accounts`) })
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', clientId], queryFn: () => api(`/api/profiles?client_id=${clientId}`) })
  const statements = profiles.filter((p) => p.kind === 'statement')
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
  return (
    <div className="space-y-2">
      <div className="text-sm font-medium">{clientName} <span className="font-normal text-muted-foreground">· {org.name}</span></div>
      {accounts.length === 0 && <p className="text-xs text-danger">None yet. Reconciliations for this org cannot start until one is added.</p>}
      {accounts.map((a) => (
        <div key={a.id} className="flex flex-wrap items-center gap-3 text-sm">
          <Badge tone={a.is_active ? 'info' : 'neutral'}>{a.name}</Badge>
          <Select className="h-8 w-72 text-xs" value={a.default_profile_id ?? ''} onChange={(e) => patch.mutate({ id: a.id, body: { default_profile_id: e.target.value ? Number(e.target.value) : null } })}>
            <option value="">No default statement</option>
            {statements.map((p) => <option key={p.id} value={p.id}>Default for: {p.name}</option>)}
          </Select>
          <button className="text-xs text-muted-foreground hover:text-foreground cursor-pointer" onClick={() => patch.mutate({ id: a.id, body: { is_active: !a.is_active } })}>
            {a.is_active ? 'Deactivate' : 'Reactivate'}
          </button>
          {a.default_profile_id && <span className="sr-only">{pname(a.default_profile_id)}</span>}
        </div>
      ))}
      <div className="flex flex-wrap gap-2">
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
