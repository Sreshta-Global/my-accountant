import { useQuery } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileDrop } from '@/components/FileDrop'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { companyLine, useAuth, useNoBooks } from '@/lib/auth'
import type { DepositAccountT, LedgerT, ProfileT, ZohoBankT, ZohoConnT } from '@/lib/types'

type Slot = 'statement' | 'invoices' | 'bills'

export function NewBankingPage() {
  const none = useNoBooks()
  const { client, org, can, me } = useAuth()
  const nav = useNavigate()
  const q = client ? `?client_id=${client.id}` : ''
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', client?.id], queryFn: () => api(`/api/profiles${q}`), enabled: !!client })
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', org?.id], queryFn: () => api(`/api/admin/orgs/${org!.id}/deposit-accounts`), enabled: !!org })
  const { data: ledgers = [] } = useQuery<LedgerT[]>({ queryKey: ['ledgers', org?.id], queryFn: () => api(`/api/admin/orgs/${org!.id}/ledger-accounts`), enabled: !!org })
  const [files, setFiles] = useState<Record<Slot, File | null>>({ statement: null, invoices: null, bills: null })
  const [prof, setProf] = useState<Partial<Record<Slot, number>>>({})
  const [bank, setBank] = useState<number | null>(null)
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const { data: conn } = useQuery<ZohoConnT>({ queryKey: ['zoho', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/zoho`), enabled: !!org })
  const live = conn?.status === 'connected'
  const [mode, setMode] = useState<'zoho' | 'files' | null>(null)
  const from = mode ?? (live ? 'zoho' : 'files')

  const ordered = (ps: ProfileT[], first: string) => [...ps].sort((a, b) => Number(!!b.client_id) - Number(!!a.client_id) || Number(b.key === first) - Number(a.key === first))
  const choices: Record<Slot, ProfileT[]> = {
    statement: ordered(profiles.filter((p) => p.kind === 'bank'), none ? 'bank_statement' : 'zoho_bank_transactions'),
    invoices: ordered(profiles.filter((p) => p.kind === 'ledger' && !p.config.amount_columns), 'zoho_open_invoices'),
    bills: ordered(profiles.filter((p) => p.kind === 'zoho_bills'), 'zoho_open_bills'),
  }
  const pick = (k: Slot) => prof[k] ?? choices[k][0]?.id
  const banks = accounts.filter((a) => a.is_active)
  const month = new Date().toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
  const bankName = banks.find((b) => b.id === bank)?.name
  const ready = files.statement && pick('statement') && bank

  async function submit() {
    if (!client || !org || !ready) return
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      const order: Slot[] = (['statement', 'invoices', 'bills'] as Slot[]).filter((k) => files[k])
      order.forEach((k) => form.append('files', files[k]!))
      const ups = await api<any[]>(`/api/clients/${client.id}/uploads`, { form })
      const id = (k: Slot) => (files[k] ? ups[order.indexOf(k)].id : null)
      const s = await api(`/api/clients/${client.id}/bank-sessions`, {
        body: {
          name: name || `${bankName} ${month}`, org_id: org.id, bank_account_id: bank,
          statement_upload_id: id('statement'), statement_profile_id: pick('statement'),
          invoices_upload_id: id('invoices'), invoices_profile_id: files.invoices ? pick('invoices') : null,
          bills_upload_id: id('bills'), bills_profile_id: files.bills ? pick('bills') : null,
        },
      })
      nav(`/banking/${s.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  if (from === 'zoho' && client && org) return <FromZoho clientId={client.id} orgId={org.id} title={companyLine(client, org)} onFiles={() => setMode('files')} />

  const slots: [Slot, string, string][] = [
    ['statement', none ? 'Bank statement' : 'Uncategorized bank lines', none ? 'The bank’s own statement, in Excel or CSV' : 'Zoho Books › Banking › the account › Uncategorized › Export (or the bank’s own statement)'],
    ['invoices', 'Open invoices (optional)', none ? 'Unpaid sales invoices, to match money in' : 'Zoho Books › Invoices, filtered to unpaid, Export. Credits are matched to these.'],
    ['bills', 'Open bills (optional)', none ? 'Unpaid bills, to match money out' : 'Zoho Books › Bills, filtered to unpaid, Export. Debits are matched to these.'],
  ]

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New banking session</h1>
        <p className="text-sm text-muted-foreground">{companyLine(client, org)}
          {live && <> · <button className="cursor-pointer text-primary hover:underline" onClick={() => setMode('zoho')}>read straight from Zoho instead</button></>}</p>
      </div>
      <Card>
        <CardHeader><CardTitle>{none ? '1. Bank account' : '1. Bank account in Zoho'}</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div>
            <Label hint="required">Which account are these lines from?</Label>
            <Select value={bank ?? ''} onChange={(e) => setBank(Number(e.target.value))} aria-label="Bank account" className={!bank ? 'border-danger' : ''}>
              <option value="" disabled>Choose the account…</option>
              {banks.map((a) => <option key={a.id} value={a.id}>{a.name}{a.account_type ? ` (${a.account_type})` : ''}</option>)}
            </Select>
            <p className="mt-1.5 text-xs text-muted-foreground">Used as Deposit To and Paid Through on every sheet. {none ? '' : 'A wrong choice posts to the wrong ledger.'}</p>
            {banks.length === 0 && (
              <p className="mt-1.5 flex items-center gap-1 text-xs text-danger"><AlertTriangle className="h-3.5 w-3.5" /> No accounts for this org yet.
                {me?.user.role !== 'member' ? <Link to="/connect" className="underline">Add them in Connect</Link> : ' Ask a firm admin.'}</p>
            )}
          </div>
          <div>
            <Label>Name</Label>
            <Input value={name} placeholder={`${bankName ?? 'Bank'} ${month}`} onChange={(e) => setName(e.target.value)} />
            {ledgers.length === 0 && (
              <p className="mt-1.5 flex items-center gap-1 text-xs text-warning"><AlertTriangle className="h-3.5 w-3.5" />
                No chart of accounts yet, so lines can be matched but not mapped to ledgers.
                {me?.user.role !== 'member' && <Link to="/connect" className="underline">Upload it in Connect</Link>}</p>
            )}
          </div>
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>2. Files</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-3">
          {slots.map(([k, label, hint]) => (
            <div key={k} className="space-y-2">
              <FileDrop label={label} hint={hint} file={files[k]} onFile={(f) => setFiles({ ...files, [k]: f })} />
              <Select value={pick(k) ?? ''} onChange={(e) => setProf({ ...prof, [k]: Number(e.target.value) })} aria-label={`${label} layout`}>
                {choices[k].map((p) => <option key={p.id} value={p.id}>{p.client_id ? `${client?.name}: ` : ''}{p.name}</option>)}
              </Select>
            </div>
          ))}
        </CardContent>
      </Card>
      {err && <p className="text-sm text-danger">{err}</p>}
      <div className="flex justify-end">
        <Button disabled={busy || !ready || !can('banking:prepare')} onClick={submit}>{busy ? 'Uploading…' : 'Read and match'}</Button>
      </div>
    </div>
  )
}

function FromZoho({ clientId, orgId, title, onFiles }: { clientId: number; orgId: number; title: string; onFiles: () => void }) {
  const { can, me } = useAuth()
  const nav = useNavigate()
  const { data: banks = [], isLoading, error } = useQuery<ZohoBankT[]>({ queryKey: ['zoho-banks', orgId], queryFn: () => api(`/api/orgs/${orgId}/zoho/bank-accounts`) })
  const [pick, setPick] = useState<string>('all')
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const b = banks.find((x) => x.zoho_account_id === pick)
  const all = pick === 'all'
  const synced = banks.filter((x) => x.bank_account_id)
  async function start() {
    if (!all && !b?.bank_account_id) return
    setBusy(true)
    setErr('')
    try {
      const s = await api(`/api/clients/${clientId}/bank-sessions/zoho`, { body: { org_id: orgId, bank_account_id: all ? null : b!.bank_account_id, name: name || null } })
      nav(`/banking/${s.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New banking session from Zoho</h1>
        <p className="text-sm text-muted-foreground">{title} · <button className="cursor-pointer text-primary hover:underline" onClick={onFiles}>upload exported files instead</button></p>
      </div>
      <Card>
        <CardHeader><CardTitle>Which bank account?</CardTitle><span className="text-xs text-muted-foreground">The uncategorized lines, and all open invoices and bills, are read from Zoho now. Receipts are matched to invoices and payments to bills; the rest are suggested from how Zoho booked the same payee before (the last 12 months, read once a week), with salaries on their own tab.</span></CardHeader>
        <CardContent className="space-y-2">
          {isLoading && <p className="text-sm text-muted-foreground">Asking Zoho…</p>}
          {error && <p className="text-sm text-danger">{(error as Error).message}</p>}
          {!isLoading && !error && (
            <label className={`flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 text-sm ${all ? 'border-primary bg-primary/5' : 'border-border'}`}>
              <input type="radio" name="bank" checked={all} disabled={!synced.length} onChange={() => setPick('all')} />
              <span className="font-medium">All bank accounts</span>
              <span className="text-xs text-muted-foreground">fetch all: every account in one screen, each line keeps its own account</span>
              <span className="ml-auto text-xs">{synced.reduce((t, x) => t + (x.uncategorized ?? 0), 0)} uncategorized</span>
            </label>
          )}
          {banks.map((x) => (
            <label key={x.zoho_account_id} className={`flex cursor-pointer items-center gap-3 rounded-md border px-3 py-2 text-sm ${pick === x.zoho_account_id ? 'border-primary bg-primary/5' : 'border-border'}`}>
              <input type="radio" name="bank" checked={pick === x.zoho_account_id} disabled={!x.bank_account_id} onChange={() => setPick(x.zoho_account_id)} />
              <span className="font-medium">{x.name}</span>
              <span className="text-xs text-muted-foreground">{x.account_type?.replace('_', ' ')}</span>
              <span className="ml-auto text-xs">{x.uncategorized ?? 0} uncategorized</span>
              {x.balance !== null && <span className="w-32 text-right text-xs tabular-nums text-muted-foreground">balance {Number(x.balance).toLocaleString('en-IN', { minimumFractionDigits: 2 })}</span>}
              {!x.bank_account_id && <span className="text-xs text-danger">not synced yet</span>}
            </label>
          ))}
          {banks.some((x) => !x.bank_account_id) && (
            <p className="flex items-center gap-1 text-xs text-warning"><AlertTriangle className="h-3.5 w-3.5" /> Some accounts are new in Zoho.
              {me?.user.role !== 'member' ? <Link to="/connect" className="underline">Run Sync from Zoho in Connect</Link> : ' Ask a firm admin to run Sync from Zoho.'}</p>
          )}
          <div className="max-w-sm pt-2"><Label>Name</Label><Input value={name} placeholder={all ? 'All bank accounts · from Zoho' : b ? `${b.name} · from Zoho` : ''} onChange={(e) => setName(e.target.value)} /></div>
        </CardContent>
      </Card>
      {err && <p className="text-sm text-danger">{err}</p>}
      <div className="flex justify-end">
        <Button disabled={busy || (all ? !synced.length : !b?.bank_account_id) || !can('banking:prepare')} onClick={start}>{busy ? 'Starting…' : 'Read from Zoho and match'}</Button>
      </div>
    </div>
  )
}
