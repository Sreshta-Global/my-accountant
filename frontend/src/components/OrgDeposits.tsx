import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import type { CoaPreviewT, DepositAccountT, ProfileT } from '@/lib/types'

// Deposit To accounts of one org (Connect, under each company). own: a company without Zoho or Tally, whose list is kept only here.
export function OrgDeposits({ clientId, clientName, org, own = false, onMsg }: { clientId: number; clientName: string; org: any; own?: boolean; onMsg: (m: string) => void }) {
  const qc = useQueryClient()
  const tally = org?.provider === 'tally'
  const books = tally ? 'Tally' : 'Zoho'
  const saved = own ? 'already listed' : 'already listed linked to Zoho'
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', org.id], queryFn: () => api(`/api/admin/orgs/${org.id}/deposit-accounts`) })
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', clientId], queryFn: () => api(`/api/profiles?client_id=${clientId}`) })
  const statements = profiles.filter((p) => p.kind === 'statement' || p.kind === 'bank')
  const [name, setName] = useState('')
  const [def, setDef] = useState('')
  const refresh = (m: string) => () => { onMsg(m); qc.invalidateQueries({ queryKey: ['deposit', org.id] }); qc.invalidateQueries({ queryKey: ['ledgers', org.id] }) }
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
    onSuccess: (r) => { setCoa(null); setPicked([]); refresh(`${r.added.length} account${r.added.length === 1 ? '' : 's'} added from the Chart of Accounts${r.updated.length ? `, ${r.updated.length} ${saved}` : ''}.`)() },
    onError: (e: Error) => onMsg(e.message),
  })
  return (
    <div className="space-y-2">
      {clientName && <div className="text-sm font-medium">{clientName} <span className="font-normal text-muted-foreground">· {org.name}</span></div>}
      {own && (
        <ol className="list-decimal space-y-1 rounded-md bg-muted/40 py-2 pl-7 pr-3 text-xs text-muted-foreground">
          <li><button className="cursor-pointer text-primary hover:underline" onClick={() => download('/api/admin/chart-of-accounts/template', 'chart-of-accounts.xlsx').catch((e) => onMsg(e.message))}>Download our Excel list of accounts</button>. It already has the usual accounts.</li>
          <li>Change it for this company: rename the bank account, add or remove rows, and save it. A list from any other software also works if it has the columns Account Name and Account Type.</li>
          <li>Press Upload the list. The whole list is kept, and you tick the bank and cash accounts.</li>
        </ol>
      )}
      {accounts.length === 0 && <p className="text-xs text-danger">None yet. Reconciliation and banking for this company start once one is added.</p>}
      {accounts.map((a) => (
        <div key={a.id} className="flex flex-wrap items-center gap-3 text-sm">
          <span className="w-60 truncate"><Badge tone={a.is_active ? 'info' : 'neutral'}>{a.name}</Badge></span>
          <span className="w-32 text-xs text-muted-foreground">{a.account_type ?? 'typed by hand'}{a.external_account_id ? ` · in ${books}` : ''}</span>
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
              <tr><th className="w-8 px-3 py-1.5"></th><th className="px-3 py-1.5 font-medium">Account</th><th className="px-3 py-1.5 font-medium">{own ? 'Type' : 'Type in Zoho'}</th><th className="px-3 py-1.5 font-medium">Status</th></tr>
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
                    {a.already_listed ? <Badge tone="info">{own ? 'Already listed' : 'Already listed, will be linked to Zoho'}</Badge> : !a.active_in_zoho ? <Badge tone="medium">{own ? 'Inactive' : 'Inactive in Zoho'}</Badge> : null}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        <input ref={fileRef} type="file" accept=".csv,.xlsx" className="hidden" aria-label="Chart of Accounts file" onChange={(e) => { const f = e.target.files?.[0]; if (f) preview.mutate(f); e.target.value = '' }} />
        {tally ? <span className="self-center text-xs text-muted-foreground">Bank and cash ledgers come in with Sync from Tally. Or add one by hand:</span> : <>
        <Button size="sm" variant="outline" disabled={preview.isPending} onClick={() => fileRef.current?.click()}>{preview.isPending ? 'Reading…' : own ? 'Upload the list' : 'Fill from Zoho Chart of Accounts'}</Button>
        <span className="self-center text-xs text-muted-foreground">or add {own ? "a bank or cash account" : "one"} by hand:</span></>}
        <Input className="h-8 w-56" placeholder={tally || own ? "e.g. HDFC Bank" : "e.g. Paytm - TBDS"} value={name} onChange={(e) => setName(e.target.value)} />
        <Select className="h-8 w-72 text-xs" value={def} onChange={(e) => setDef(e.target.value)}>
          <option value="">No default statement</option>
          {statements.map((p) => <option key={p.id} value={p.id}>Default for: {p.name}</option>)}
        </Select>
        <Button size="sm" disabled={!name.trim()} onClick={() => add.mutate()}>Add account</Button>
      </div>
    </div>
  )
}

