import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { FirmLogos } from '@/components/FirmLogos'
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Badge } from '@/components/ui/badge'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { ProfileT } from '@/lib/types'

// Staff get one access level per client, applied to every module (Connect and Admin stay with firm admins).
const STAFF_MODULES = ['reco', 'banking', 'bills', 'sales', 'compliance', 'statements', 'fixed_assets']
type Level = 'none' | 'prepare' | 'full' | 'custom'
const LEVELS: [Level, string][] = [['none', 'No access'], ['prepare', 'Prepare'], ['full', 'Prepare, approve and post']]
const LEVEL_ACTIONS: Record<string, string[]> = { none: [], prepare: ['view', 'prepare'], full: ['view', 'prepare', 'approve', 'post'] }
const permsFor = (lv: Level) => STAFF_MODULES.flatMap((m) => (LEVEL_ACTIONS[lv] ?? []).map((a) => `${m}:${a}`))
function accessLevel(have: string[]): Level {
  const h = [...new Set(have.filter((p) => !p.startsWith('payroll:')))].sort().join(',')
  for (const lv of ['none', 'prepare', 'full'] as Level[]) if (permsFor(lv).sort().join(',') === h) return lv
  return 'custom'
}

/** Payroll is given on its own, on top of the access to the company. */
type Pay = 'none' | 'prepare' | 'full'
const PAY: [Pay, string][] = [['none', 'No payroll'], ['prepare', 'Payroll: prepare'], ['full', 'Payroll: approve, post']]
const payLevel = (have: string[]): Pay => (have.includes('payroll:approve') ? 'full' : have.includes('payroll:view') ? 'prepare' : 'none')

export function AdminPage() {
  const { me } = useAuth()
  const qc = useQueryClient()
  const [msg, setMsg] = useState('')
  const { data: users = [] } = useQuery<any[]>({ queryKey: ['users'], queryFn: () => api('/api/admin/users') })
  const { data: clients = [] } = useQuery<any[]>({ queryKey: ['clients'], queryFn: () => api('/api/admin/clients') })
  const done = (m: string) => () => { setMsg(m); qc.invalidateQueries(); }
  const fail = (e: Error) => setMsg(e.message)
  const [firm, setFirm] = useState({ name: me?.firm.name ?? '', logo_url: me?.firm.logo_url ?? '', primary_color: me?.firm.primary_color ?? '#1F4E79', tracker_url: me?.firm.tracker_url ?? '', sister_name: me?.firm.sister_name ?? '', sister_logo_url: me?.firm.sister_logo_url ?? '' })
  const saveFirm = useMutation({ mutationFn: () => api('/api/admin/firm', { method: 'PATCH', body: firm }), onSuccess: done('Firm settings saved.'), onError: fail })
  const [nu, setNu] = useState({ name: '', email: '', password: '', role: 'member' })
  const addUser = useMutation({ mutationFn: () => api('/api/admin/users', { body: nu }), onSuccess: done('User added.'), onError: fail })
  const setDesignation = useMutation({ mutationFn: ({ uid, d }: { uid: number; d: string }) => api(`/api/admin/users/${uid}`, { method: 'PATCH', body: { designation: d } }), onSuccess: done('Designation saved. It shows beside the name in Messages.'), onError: fail })
  const change = useMutation({
    mutationFn: ({ uid, body }: { uid: number; body: { role?: string; is_active?: boolean }; said: string }) => api(`/api/admin/users/${uid}`, { method: 'PATCH', body }),
    onSuccess: (_, v) => done(v.said)(), onError: fail,
  })
  const remove = useMutation({ mutationFn: ({ uid }: { uid: number; name: string }) => api(`/api/admin/users/${uid}`, { method: 'DELETE' }), onSuccess: (_, v) => done(`${v.name} deleted.`)(), onError: fail })
  const fromTracker = users.some((u) => u.from_tracker)
  const setGrants = useMutation({
    mutationFn: ({ uid, cid, perms }: { uid: number; cid: number; perms: string[] }) => api(`/api/admin/users/${uid}/grants`, { method: 'PUT', body: { client_id: cid, permissions: perms } }),
    onSuccess: done('Permissions updated.'),
    onError: fail,
  })
  const setPay = useMutation({
    mutationFn: ({ uid, cids, level }: { uid: number; cids: number[]; level: Pay }) => api(`/api/payroll/access/${uid}`, { method: 'PUT', body: { client_ids: cids, level } }),
    onSuccess: done('Payroll permission updated.'), onError: fail,
  })

  return (
    <div className="mx-auto max-w-6xl space-y-4">
      <h1 className="text-xl font-semibold">Admin</h1>
      {msg && <p className="text-sm">{msg}</p>}

      <Card>
        <CardHeader><CardTitle>Firm branding</CardTitle><span className="text-xs text-muted-foreground">Both logos show on the login page, the client login and the staff menu</span></CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-4">
          <div className="md:col-span-2"><Label>Firm name</Label><Input value={firm.name} onChange={(e) => setFirm({ ...firm, name: e.target.value })} /></div>
          <div><Label>Logo URL</Label><Input value={firm.logo_url} onChange={(e) => setFirm({ ...firm, logo_url: e.target.value })} /></div>
          <div><Label>Brand colour</Label><Input type="color" className="p-1" value={firm.primary_color} onChange={(e) => setFirm({ ...firm, primary_color: e.target.value })} /></div>
          <div className="md:col-span-2"><Label>Sister firm, shown beside yours</Label><Input aria-label="Sister firm" value={firm.sister_name} onChange={(e) => setFirm({ ...firm, sister_name: e.target.value })} /></div>
          <div className="md:col-span-2"><Label>Sister firm's logo URL</Label><Input aria-label="Sister firm's logo URL" value={firm.sister_logo_url} onChange={(e) => setFirm({ ...firm, sister_logo_url: e.target.value })} /></div>
          <div className="rounded-lg border border-border bg-white px-4 py-3 md:col-span-4"><p className="mb-2 text-xs text-muted-foreground">How your logos look together</p><FirmLogos firm={{ name: firm.name, logo_url: firm.logo_url || null, sister: firm.sister_name.trim() ? { name: firm.sister_name, logo_url: firm.sister_logo_url || null } : null }} /></div>
          <div className="md:col-span-2"><Label>Work tracker address</Label><Input value={firm.tracker_url} placeholder="https://tracker.example.com" onChange={(e) => setFirm({ ...firm, tracker_url: e.target.value })} /></div>
          <p className="text-xs text-muted-foreground md:col-span-2 md:self-end md:pb-2">Adds a Work Tracker button to everyone's menu. Leave it empty for no button.</p>
          <div className="md:col-span-4 flex items-center justify-between text-xs text-muted-foreground">
            <span>Login link for your team: {window.location.origin}/login?firm={me?.firm.slug}</span>
            <Button size="sm" onClick={() => saveFirm.mutate()}>Save</Button>
          </div>
        </CardContent>
      </Card>


      <Card>
        <CardHeader><CardTitle>Users and permissions</CardTitle><span className="text-xs text-muted-foreground">Staff can use every module for the clients given to them, but not Connect or Admin. Prepare: view and prepare entries, sync from Zoho/Tally. Prepare, approve and post: also approve and post to Zoho/Tally. Payroll is given on its own, because salaries are private. Firm admins have everything.</span></CardHeader>
        {msg && <p role="status" className="border-b border-border px-4 py-2 text-sm">{msg}</p>}
        {fromTracker && <p className="border-b border-border bg-primary/5 px-4 py-2 text-sm">Role and companies come from Work Tracker. To change them, open Work Tracker and go to Users. What isn't in Work Tracker is still set here.</p>}
        <datalist id="designations">{['Partner', 'Manager', 'Accountant', 'Article'].map((d) => <option key={d} value={d} />)}</datalist>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
              <tr><th className="px-4 py-2 font-medium">User</th><th className="px-4 py-2 font-medium">Designation</th><th className="px-4 py-2 font-medium">Role</th><th className="px-4 py-2 font-medium">Login</th><th className="px-4 py-2 font-medium">All clients</th>{clients.map((c) => <th key={c.id} className="px-4 py-2 font-medium">{c.name}</th>)}</tr>
            </thead>
            <tbody>
              {users.map((u) => {
                const held = (cid: number): string[] => u.grants.filter((g: any) => g.client_id === cid).map((g: any) => `${g.module}:${g.action}`)
                const opens = clients.filter((c) => held(c.id).some((p) => p.endsWith(':view') && !p.startsWith('payroll:')))
                const pays = opens.map((c) => payLevel(held(c.id)))
                const levelOf = (cid: number) => accessLevel(held(cid))
                const set = (cid: number, lv: Level) => setGrants.mutate({ uid: u.id, cid, perms: permsFor(lv) })
                const ruled = (c: any) => u.from_tracker && c.from_tracker
                const levels = clients.map((c) => levelOf(c.id))
                const allSame = levels.length > 0 && levels.every((l) => l === levels[0]) ? levels[0] : ''
                return (
                  <tr key={u.id} className={`border-t border-border ${u.is_active ? '' : 'bg-muted/40'}`}>
                    <td className="px-4 py-2">{u.name}<div className="text-xs text-muted-foreground">{u.email}</div></td>
                    <td className="px-4 py-2"><Input key={u.designation ?? ''} list="designations" className="h-8 w-36 text-xs" aria-label={`Designation of ${u.name}`} placeholder="Choose or type" defaultValue={u.designation ?? ''} maxLength={60}
                      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur() }} onBlur={(e) => { const d = e.target.value.trim(); if (d !== (u.designation ?? '')) setDesignation.mutate({ uid: u.id, d }) }} /></td>
                    <td className="px-4 py-2">{u.from_tracker || u.id === me?.user.id ? <Badge tone={u.role === 'firm_admin' ? 'info' : 'neutral'}>{u.role === 'firm_admin' ? 'Firm admin' : 'Staff'}</Badge> : (
                      <Select className="h-8 w-32 text-xs" value={u.role} aria-label={`Role of ${u.name}`} onChange={(e) => {
                        const role = e.target.value
                        if (window.confirm(role === 'firm_admin' ? `Make ${u.name} a firm admin? They will open every client, Connect and Admin.` : `Make ${u.name} staff? They will open only the clients given to them.`)) change.mutate({ uid: u.id, body: { role }, said: 'Role changed.' })
                      }}><option value="member">Staff</option><option value="firm_admin">Firm admin</option></Select>)}</td>
                    <td className="whitespace-nowrap px-4 py-2">
                      {!u.is_active && <div className="mb-1 text-xs font-medium text-danger">Switched off</div>}
                      {u.tracker_login && <div className="mb-1 text-xs">Signs in with Work Tracker</div>}
                      {u.id === me?.user.id ? <span className="text-xs text-muted-foreground">You</span> : (
                        <div className="flex gap-1.5">
                          {!u.from_tracker && !u.tracker_login && <Button size="sm" variant="outline" onClick={() => change.mutate({ uid: u.id, body: { is_active: !u.is_active }, said: u.is_active ? `${u.name} can no longer sign in. Their work is kept.` : `${u.name} can sign in again.` })}>{u.is_active ? 'Switch off' : 'Switch on'}</Button>}
                          <Button size="sm" variant="ghost" aria-label={`Delete ${u.name}`} onClick={() => { if (window.confirm(`Delete ${u.name}? This is only possible for someone who has done no work here, and it can't be undone.`)) remove.mutate({ uid: u.id, name: u.name }) }}>Delete</Button>
                        </div>
                      )}
                    </td>
                    {u.role === 'firm_admin' ? <td colSpan={clients.length + 1} className="px-4 py-2 text-xs text-muted-foreground">Every client and module, plus Connect and Admin</td> : (
                      <>
                        <td className="px-4 py-2">
                          <Select className="h-8 w-48 text-xs disabled:border-transparent disabled:bg-muted disabled:opacity-100" disabled={clients.every(ruled)} value={allSame} aria-label={`Access to all clients for ${u.name}`} onChange={(e) => { const lv = e.target.value as Level; if (lv) clients.forEach((c) => { if (!ruled(c) && levelOf(c.id) !== lv) set(c.id, lv) }) }}>
                            <option value="">{allSame ? '' : 'Mixed'}</option>
                            {LEVELS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                          </Select>
                          {opens.length > 0 && <Select className="mt-1 h-8 w-48 text-xs" aria-label={`Payroll of all clients for ${u.name}`} value={pays.every((p) => p === pays[0]) ? pays[0] : ''} onChange={(e) => setPay.mutate({ uid: u.id, cids: opens.map((c) => c.id), level: e.target.value as Pay })}>
                            <option value="" disabled>Payroll: mixed</option>{PAY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                          </Select>}
                        </td>
                        {clients.map((c) => {
                          const lv = levelOf(c.id)
                          return (
                            <td key={c.id} className="px-4 py-2">
                              <Select className="h-8 w-48 text-xs disabled:border-transparent disabled:bg-muted disabled:opacity-100" disabled={ruled(c)} title={ruled(c) ? 'Set in Work Tracker, under Users' : undefined} value={lv} aria-label={`${u.name} on ${c.name}`} onChange={(e) => set(c.id, e.target.value as Level)}>
                                {lv === 'custom' && <option value="custom">Custom (older ticks)</option>}
                                {LEVELS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                              </Select>
                              {opens.includes(c) && <Select className="mt-1 h-8 w-48 text-xs" aria-label={`Payroll of ${c.name} for ${u.name}`} value={payLevel(held(c.id))} onChange={(e) => setPay.mutate({ uid: u.id, cids: [c.id], level: e.target.value as Pay })}>
                                {PAY.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                              </Select>}
                            </td>
                          )
                        })}
                      </>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
        <CardContent className="grid gap-3 border-t border-border md:grid-cols-5">
          <div><Label>Name</Label><Input value={nu.name} onChange={(e) => setNu({ ...nu, name: e.target.value })} /></div>
          <div><Label>Email</Label><Input value={nu.email} onChange={(e) => setNu({ ...nu, email: e.target.value })} /></div>
          <div><Label>Temporary password</Label><Input type="password" value={nu.password} onChange={(e) => setNu({ ...nu, password: e.target.value })} /></div>
          <div><Label>Role</Label><Select value={nu.role} onChange={(e) => setNu({ ...nu, role: e.target.value })}><option value="member">Staff</option><option value="firm_admin">Firm admin</option></Select></div>
          <div className="flex items-end"><Button className="w-full" onClick={() => addUser.mutate()} disabled={!nu.email || !nu.password}>Add user</Button></div>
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

const TABLE_LABEL: Record<string, string> = {
  ledger_accounts: 'chart of accounts entries', vendors: 'vendors', deposit_accounts: 'Deposit To accounts', reco_sessions: 'reconciliations',
  records: 'statement lines', matches: 'matches', bank_sessions: 'banking sessions', bank_lines: 'bank lines', bill_batches: 'bill batches',
  bills: 'bills', uploads: 'uploaded files', bill_memory: 'remembered bill choices', bank_rules: 'bank rules', source_profiles: 'file layouts',
  rule_sets: 'matching rule sets', grants: 'user permissions', pay_employees: 'employees', pay_months: 'months of salary', export_batches: 'export sheets', bank_exports: 'banking sheets', bill_exports: 'bill sheets',
}

export function DeleteClient({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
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
export function ClientGstin({ client, onMsg }: { client: any; onMsg: (m: string) => void }) {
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
