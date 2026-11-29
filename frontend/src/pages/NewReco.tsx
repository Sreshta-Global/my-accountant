import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { FileDrop } from '@/components/FileDrop'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'

type Profile = { id: number; key: string; name: string; kind: string }
type RuleSetT = { id: number; key: string; name: string; config: any }

export function NewRecoPage() {
  const { client, org } = useAuth()
  const nav = useNavigate()
  const { data: profiles = [] } = useQuery<Profile[]>({ queryKey: ['profiles'], queryFn: () => api('/api/profiles') })
  const { data: rulesets = [] } = useQuery<RuleSetT[]>({ queryKey: ['rulesets'], queryFn: () => api('/api/rulesets') })
  const month = new Date().toLocaleDateString('en-IN', { month: 'short', year: 'numeric' })
  const [name, setName] = useState(`${month} Paytm TBDS`)
  const [files, setFiles] = useState<{ left: File | null; right: File | null; zoho: File | null }>({ left: null, right: null, zoho: null })
  const [prof, setProf] = useState<{ left?: number; right?: number; zoho?: number; rules?: number }>({})
  const [depositTo, setDepositTo] = useState('Paytm - TBDS')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const byKind = (k: string) => profiles.filter((p) => p.kind === k)
  const pick = (k: string, preferred: string) => byKind(k).find((p) => p.key === preferred)?.id ?? byKind(k)[0]?.id
  const left = prof.left ?? pick('ledger', 'horizon_daily_billing')
  const right = prof.right ?? pick('statement', 'paytm_settlement')
  const zoho = prof.zoho ?? pick('zoho_invoices', 'zoho_invoice_export')
  const rules = prof.rules ?? (rulesets.find((r) => r.key === 'horizon_paytm') ?? rulesets[0])?.id

  async function submit() {
    if (!client || !org || !files.left || !files.right || !left || !right || !rules) return
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      form.append('files', files.left)
      form.append('files', files.right)
      if (files.zoho) form.append('files', files.zoho)
      const ups = await api<any[]>(`/api/clients/${client.id}/uploads`, { form })
      const s = await api(`/api/clients/${client.id}/reco-sessions`, {
        body: {
          name, org_id: org.id,
          left_upload_id: ups[0].id, left_profile_id: left,
          right_upload_id: ups[1].id, right_profile_id: right,
          zoho_upload_id: files.zoho ? ups[2].id : null, zoho_profile_id: files.zoho ? zoho : null,
          ruleset_id: rules, deposit_to: depositTo || null,
        },
      })
      nav(`/reco/${s.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  const rs = rulesets.find((r) => r.id === rules)
  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New reconciliation</h1>
        <p className="text-sm text-muted-foreground">{client?.name} · {org?.name}</p>
      </div>
      <Card>
        <CardHeader><CardTitle>1. Files</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-3">
          {([
            ['left', 'What should be paid', 'Daily Billing sheet', 'ledger'],
            ['right', 'What arrived', 'Paytm or bank statement', 'statement'],
            ['zoho', 'Zoho invoice export', 'Optional: skips paid invoices', 'zoho_invoices'],
          ] as const).map(([k, label, hint, kind]) => (
            <div key={k} className="space-y-2">
              <FileDrop label={label} hint={hint} file={files[k]} onFile={(f) => setFiles({ ...files, [k]: f })} />
              <Select value={(k === 'left' ? left : k === 'right' ? right : zoho) ?? ''} onChange={(e) => setProf({ ...prof, [k]: Number(e.target.value) })} aria-label={`${label} layout`}>
                {byKind(kind).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
              </Select>
            </div>
          ))}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>2. Rules</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div>
            <Label>Rule set</Label>
            <Select value={rules ?? ''} onChange={(e) => setProf({ ...prof, rules: Number(e.target.value) })}>
              {rulesets.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}
            </Select>
            {rs && (
              <p className="mt-2 text-xs text-muted-foreground">
                Date window T{fmtOff(rs.config.date_offset?.min ?? -3)} to T{fmtOff(rs.config.date_offset?.max ?? 3)} (prefers T{fmtOff(rs.config.date_offset?.preferred ?? 0)}),
                amount tolerance ₹{rs.config.amount_tolerance?.abs ?? 15}, splits up to {rs.config.splits?.max_parts ?? 3} receipts
                {rs.config.left_modes ? `, modes: ${rs.config.left_modes.join(', ')}` : ''}.
              </p>
            )}
          </div>
          <div className="space-y-3">
            <div>
              <Label>Name</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <Label hint="Zoho account the payments go to">Deposit to</Label>
              <Input value={depositTo} onChange={(e) => setDepositTo(e.target.value)} />
            </div>
          </div>
        </CardContent>
      </Card>
      {err && <p className="text-sm text-danger">{err}</p>}
      <div className="flex justify-end">
        <Button disabled={busy || !files.left || !files.right} onClick={submit}>{busy ? 'Uploading…' : 'Run matching'}</Button>
      </div>
    </div>
  )
}

function fmtOff(n: number) {
  return n >= 0 ? `+${n}` : `${n}`
}
