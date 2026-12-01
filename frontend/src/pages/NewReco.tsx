import { useQuery } from '@tanstack/react-query'
import { AlertTriangle } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { FileDrop } from '@/components/FileDrop'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { DepositAccountT, ProfileT, RuleSetT } from '@/lib/types'
import { cn } from '@/lib/utils'

type Slot = 'left' | 'right' | 'zoho'
const TYPES = {
  A: {
    title: 'A. Billing sheet with collection modes',
    text: 'Each row has the invoice number and the amount collected by UPI, card, gateway, cash and so on. Matched on amount, date and name.',
    leftLabel: 'Billing sheet',
    leftHint: 'Invoice no., customer, amount per mode',
    profileKey: 'billing_sheet_modes',
    rulesKey: 'collections_vs_statement',
  },
  B: {
    title: 'B. Zoho open invoices with payment reference',
    text: 'POS invoices carry the UPI transaction ID or the card’s last digits. Download open invoices from Zoho. Matched on the reference first, then amount.',
    leftLabel: 'Zoho open invoices',
    leftHint: 'Export from Zoho Books › Invoices',
    profileKey: 'zoho_open_invoices',
    rulesKey: 'open_invoices_by_reference',
  },
} as const

export function NewRecoPage() {
  const { client, org, can, me } = useAuth()
  const nav = useNavigate()
  const q = client ? `?client_id=${client.id}` : ''
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', client?.id], queryFn: () => api(`/api/profiles${q}`), enabled: !!client })
  const { data: rulesets = [] } = useQuery<RuleSetT[]>({ queryKey: ['rulesets', client?.id], queryFn: () => api(`/api/rulesets${q}`), enabled: !!client })
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({
    queryKey: ['deposit', org?.id],
    queryFn: () => api(`/api/admin/orgs/${org!.id}/deposit-accounts`),
    enabled: !!org,
  })
  const month = new Date().toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
  const [type, setType] = useState<'A' | 'B'>('A')
  const [name, setName] = useState(`${month} reconciliation`)
  const [files, setFiles] = useState<Record<Slot, File | null>>({ left: null, right: null, zoho: null })
  const [prof, setProf] = useState<Partial<Record<Slot | 'rules' | 'deposit', number>>>({})
  const [modes, setModes] = useState<string[] | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const t = TYPES[type]

  // Client-specific settings first, then the generic built-ins.
  const byKind = (k: string) => profiles.filter((p) => p.kind === k).sort((a, b) => Number(!!b.client_id) - Number(!!a.client_id))
  const leftChoices = type === 'A' ? byKind('ledger').filter((p) => p.config.amount_columns) : byKind('ledger').filter((p) => !p.config.amount_columns)
  const left = prof.left ?? (leftChoices.find((p) => p.client_id) ?? leftChoices.find((p) => p.key === t.profileKey) ?? leftChoices[0])?.id
  const statementChoices = byKind('statement')
  // A client's own layout first, else the UPI / card / gateway settlement layout (not the Zoho bank export).
  const right = prof.right ?? (statementChoices.find((p) => p.client_id) ?? statementChoices.find((p) => p.key === 'payment_statement') ?? statementChoices[0])?.id
  const zoho = prof.zoho ?? byKind('zoho_invoices')[0]?.id
  const ruleChoices = [...rulesets].sort((a, b) => Number(!!b.client_id) - Number(!!a.client_id))
  const rules = prof.rules ?? (type === 'A' ? ruleChoices.find((r) => r.client_id) ?? ruleChoices.find((r) => r.key === t.rulesKey) : ruleChoices.find((r) => r.key === t.rulesKey))?.id
  const rs = rulesets.find((r) => r.id === rules)
  const active = accounts.filter((a) => a.is_active)
  const deposit = prof.deposit ?? active.find((a) => a.default_profile_id === right)?.id

  // Type A: payment modes available in the chosen billing layout, preset from the rule set.
  const leftProfile = profiles.find((p) => p.id === left)
  const availableModes = useMemo(() => [...new Set(Object.values<string>(leftProfile?.config.amount_columns ?? {}))], [leftProfile])
  const ruleModes: string[] | null = rs?.config.left_modes ?? null
  useEffect(() => setModes(null), [left, rules, type])
  const chosenModes = modes ?? availableModes.filter((m) => (ruleModes ? ruleModes.includes(m) : m !== 'Cash'))

  const ready = files.left && files.right && left && right && rules && deposit && (type === 'B' || chosenModes.length > 0)

  async function submit() {
    if (!client || !org || !ready) return
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      form.append('files', files.left!)
      form.append('files', files.right!)
      const withZoho = type === 'A' && files.zoho
      if (withZoho) form.append('files', files.zoho!)
      const ups = await api<any[]>(`/api/clients/${client.id}/uploads`, { form })
      const s = await api(`/api/clients/${client.id}/reco-sessions`, {
        body: {
          name, org_id: org.id, input_type: type,
          left_upload_id: ups[0].id, left_profile_id: left,
          right_upload_id: ups[1].id, right_profile_id: right,
          zoho_upload_id: withZoho ? ups[2].id : null, zoho_profile_id: withZoho ? zoho : null,
          ruleset_id: rules, deposit_account_id: deposit,
          left_modes: type === 'A' ? chosenModes : null,
        },
      })
      nav(`/reco/${s.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  const slots: [Slot, string, string, ProfileT[]][] = [
    ['left', t.leftLabel, t.leftHint, leftChoices],
    ['right', 'Payment statement', 'UPI, card or gateway settlement', statementChoices],
  ]
  if (type === 'A') slots.push(['zoho', 'Zoho invoice export', 'Optional: skips invoices already paid', byKind('zoho_invoices')])
  const slotValue = { left, right, zoho }

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New reconciliation</h1>
        <p className="text-sm text-muted-foreground">{client?.name} · {org?.name}</p>
      </div>

      <Card>
        <CardHeader><CardTitle>1. What does the invoice side look like?</CardTitle></CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2">
          {(['A', 'B'] as const).map((k) => (
            <button
              key={k}
              onClick={() => { setType(k); setProf({}); setFiles({ ...files, left: null, zoho: null }) }}
              className={cn('rounded-lg border p-3 text-left transition-colors cursor-pointer', type === k ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-border hover:bg-muted')}
            >
              <div className="text-sm font-medium">{TYPES[k].title}</div>
              <div className="mt-1 text-xs text-muted-foreground">{TYPES[k].text}</div>
            </button>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>2. Files</CardTitle></CardHeader>
        <CardContent className={cn('grid gap-4', slots.length === 3 ? 'md:grid-cols-3' : 'md:grid-cols-2')}>
          {slots.map(([k, label, hint, choices]) => (
            <div key={k} className="space-y-2">
              <FileDrop label={label} hint={hint} file={files[k]} onFile={(f) => setFiles({ ...files, [k]: f })} />
              <Select value={slotValue[k] ?? ''} onChange={(e) => setProf({ ...prof, [k]: Number(e.target.value) })} aria-label={`${label} layout`}>
                {choices.map((p) => <option key={p.id} value={p.id}>{p.client_id ? `${client?.name}: ` : ''}{p.name}</option>)}
              </Select>
            </div>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>3. Rules and Deposit To</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div className="space-y-3">
            <div>
              <Label>Rule set</Label>
              <Select value={rules ?? ''} onChange={(e) => setProf({ ...prof, rules: Number(e.target.value) })}>
                {ruleChoices.map((r) => <option key={r.id} value={r.id}>{r.client_id ? `${client?.name}: ` : ''}{r.name}</option>)}
              </Select>
              {rs && (
                <p className="mt-1.5 text-xs text-muted-foreground">
                  Dates T{fmtOff(rs.config.date_offset?.min ?? -3)} to T{fmtOff(rs.config.date_offset?.max ?? 3)}, amount tolerance ₹{rs.config.amount_tolerance?.abs ?? 15}
                  {rs.config.reference_match?.enabled ? ', payment reference matched first (UPI ID exact, card on last 4 digits)' : ''}.
                </p>
              )}
            </div>
            {type === 'A' && (
              <div>
                <Label>Payment modes that settle in this statement</Label>
                <div className="flex flex-wrap gap-2">
                  {availableModes.map((m) => (
                    <label key={m} className={cn('flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs', chosenModes.includes(m) ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground')}>
                      <input type="checkbox" className="sr-only" checked={chosenModes.includes(m)} onChange={(e) => setModes(e.target.checked ? [...chosenModes, m] : chosenModes.filter((x) => x !== m))} />
                      {m}
                    </label>
                  ))}
                </div>
                <p className="mt-1.5 text-xs text-muted-foreground">Legs in other modes (for example cash) are left out of this reconciliation.</p>
              </div>
            )}
          </div>
          <div className="space-y-3">
            <div>
              <Label hint="required">Deposit To account in Zoho</Label>
              <Select value={deposit ?? ''} onChange={(e) => setProf({ ...prof, deposit: Number(e.target.value) })} className={cn(!deposit && 'border-danger')}>
                <option value="" disabled>Choose the account…</option>
                {active.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </Select>
              {active.length === 0 ? (
                <p className="mt-1.5 flex items-center gap-1 text-xs text-danger">
                  <AlertTriangle className="h-3.5 w-3.5" /> No deposit accounts for this org yet.
                  {me?.user.role !== 'member' ? <Link to="/admin" className="underline">Add them in Admin</Link> : ' Ask a firm admin to add them.'}
                </p>
              ) : (
                <p className="mt-1.5 text-xs text-muted-foreground">Payments are recorded to this account. A wrong choice posts to the wrong ledger, so check it.</p>
              )}
            </div>
            <div>
              <Label>Name</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </div>
          </div>
        </CardContent>
      </Card>
      {err && <p className="text-sm text-danger">{err}</p>}
      <div className="flex justify-end">
        <Button disabled={busy || !ready || !can('reco:prepare')} onClick={submit}>{busy ? 'Uploading…' : 'Run matching'}</Button>
      </div>
    </div>
  )
}

function fmtOff(n: number) {
  return n >= 0 ? `+${n}` : `${n}`
}
