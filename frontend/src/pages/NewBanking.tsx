import { useQuery } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileDrop } from '@/components/FileDrop'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { DepositAccountT, LedgerT, ProfileT } from '@/lib/types'

type Slot = 'statement' | 'invoices' | 'bills'

export function NewBankingPage() {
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

  const ordered = (ps: ProfileT[], first: string) => [...ps].sort((a, b) => Number(!!b.client_id) - Number(!!a.client_id) || Number(b.key === first) - Number(a.key === first))
  const choices: Record<Slot, ProfileT[]> = {
    statement: ordered(profiles.filter((p) => p.kind === 'bank'), 'zoho_bank_transactions'),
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

  const slots: [Slot, string, string][] = [
    ['statement', 'Uncategorized bank lines', 'Zoho Books › Banking › the account › Uncategorized › Export (or the bank’s own statement)'],
    ['invoices', 'Open invoices (optional)', 'Zoho Books › Invoices, filtered to unpaid, Export. Credits are matched to these.'],
    ['bills', 'Open bills (optional)', 'Zoho Books › Bills, filtered to unpaid, Export. Debits are matched to these.'],
  ]

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New banking session</h1>
        <p className="text-sm text-muted-foreground">{client?.name} · {org?.name}</p>
      </div>
      <Card>
        <CardHeader><CardTitle>1. Bank account in Zoho</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div>
            <Label hint="required">Which account are these lines from?</Label>
            <Select value={bank ?? ''} onChange={(e) => setBank(Number(e.target.value))} aria-label="Bank account" className={!bank ? 'border-danger' : ''}>
              <option value="" disabled>Choose the account…</option>
              {banks.map((a) => <option key={a.id} value={a.id}>{a.name}{a.account_type ? ` (${a.account_type})` : ''}</option>)}
            </Select>
            <p className="mt-1.5 text-xs text-muted-foreground">Used as Deposit To and Paid Through on every sheet. A wrong choice posts to the wrong ledger.</p>
            {banks.length === 0 && (
              <p className="mt-1.5 flex items-center gap-1 text-xs text-danger"><AlertTriangle className="h-3.5 w-3.5" /> No accounts for this org yet.
                {me?.user.role !== 'member' ? <Link to="/admin" className="underline">Add them in Admin</Link> : ' Ask a firm admin.'}</p>
            )}
          </div>
          <div>
            <Label>Name</Label>
            <Input value={name} placeholder={`${bankName ?? 'Bank'} ${month}`} onChange={(e) => setName(e.target.value)} />
            {ledgers.length === 0 && (
              <p className="mt-1.5 flex items-center gap-1 text-xs text-warning"><AlertTriangle className="h-3.5 w-3.5" />
                No chart of accounts yet, so lines can be matched but not mapped to ledgers.
                {me?.user.role !== 'member' && <Link to="/admin" className="underline">Upload it in Admin</Link>}</p>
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
