import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Columns3, Download, FolderOpen, Loader2, Trash2, UploadCloud } from 'lucide-react'
import { useMemo, useRef, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Link, useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { MapColumns, type LayoutKind } from '@/components/MapColumns'
import { api, download } from '@/lib/api'
import { companyLine, useAuth, useNoBooks } from '@/lib/auth'
import type { DepositAccountT, DetectT, ProfileT, RuleSetT } from '@/lib/types'
import { cn } from '@/lib/utils'

type Role = 'billing' | 'statement' | 'zoho' | 'ignore'
type Item = {
  key: string
  filename: string
  upload_id: number | null
  status: 'uploading' | 'reading' | 'ready' | 'failed'
  error?: string
  role: Role
  profile_id: number | null
  modes: string[] | null // null = not chosen yet (defaults apply)
  deposit_account_id: number | null
  fits: DetectT['fits']
  guessedModes: string[]
}

const TYPES = {
  A: {
    title: 'A. Billing sheet with collection modes',
    text: 'Each row has the invoice number and the amount collected by UPI, card, cash and so on. Each statement is matched against its own mode column.',
    leftLabel: 'Billing sheet',
    rulesKey: 'collections_vs_statement',
  },
  B: {
    title: 'B. Zoho open invoices with payment reference',
    text: 'POS invoices carry the UPI transaction ID or the card’s last digits. Download open invoices from Zoho. Matched on the reference first, then amount.',
    leftLabel: 'Zoho open invoices',
    rulesKey: 'open_invoices_by_reference',
  },
} as const

const OK = /\.(xlsx|csv|zip)$/i
const KIND_ROLE: Record<string, Role> = { ledger: 'billing', statement: 'statement', zoho_invoices: 'zoho' }

export function NewRecoPage() {
  const none = useNoBooks()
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
  const [items, setItems] = useState<Item[]>([])
  const [rulesSel, setRulesSel] = useState<number | null>(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const folderRef = useRef<HTMLInputElement>(null)
  const qc = useQueryClient()
  const [mapping, setMapping] = useState<Item | null>(null)
  const t = TYPES[type]
  const active = accounts.filter((a) => a.is_active)

  // Client-specific settings first, then the generic built-ins.
  const byKind = (k: string) => profiles.filter((p) => p.kind === k).sort((a, b) => Number(!!b.client_id) - Number(!!a.client_id))
  const leftChoices = type === 'A' ? byKind('ledger').filter((p) => p.config.amount_columns) : byKind('ledger').filter((p) => !p.config.amount_columns)
  const choicesFor = (role: Role) => (role === 'billing' ? leftChoices : role === 'statement' ? byKind('statement') : role === 'zoho' ? byKind('zoho_invoices') : [])
  const ruleChoices = [...rulesets].sort((a, b) => Number(!!b.client_id) - Number(!!a.client_id))
  const rules = rulesSel ?? (type === 'A' ? ruleChoices.find((r) => r.client_id) ?? ruleChoices.find((r) => r.key === t.rulesKey) : ruleChoices.find((r) => r.key === t.rulesKey))?.id
  const rs = rulesets.find((r) => r.id === rules)

  const billing = items.find((i) => i.role === 'billing')
  const leftProfile = profiles.find((p) => p.id === (billing?.profile_id ?? leftChoices[0]?.id))
  const availableModes = useMemo(() => [...new Set(Object.values<string>(leftProfile?.config.amount_columns ?? {}))], [leftProfile])
  const recordable: string[] = rs?.config.recordable_modes ?? ['Cash']
  const ruleModes: string[] | null = rs?.config.left_modes ?? null
  const modesOf = (i: Item) => {
    if (i.modes) return i.modes
    const g = i.guessedModes.filter((m) => availableModes.includes(m))
    if (g.length) return g
    return availableModes.filter((m) => (ruleModes ? ruleModes.includes(m) : !recordable.includes(m)))
  }

  // The file's layout, when it is one this client mapped (so Map columns opens it to change).
  const editable = (i: Item) => {
    const p = profiles.find((x) => x.id === i.profile_id)
    return p && p.client_id && p.config?.mapping && i.role !== 'ignore' ? p : null
  }
  const patch = (key: string, p: Partial<Item>) => setItems((xs) => xs.map((x) => (x.key === key ? { ...x, ...p } : x)))
  // A folder of daily statements: setting one sets every statement of the same layout and modes that is still open.
  const sameKind = (a: Item, b: Item) => b.role === 'statement' && b.profile_id === a.profile_id && modesOf(b).join() === modesOf(a).join()
  const setStatement = (it: Item, p: Partial<Item>) => setItems((xs) => xs.map((x) => {
    if (x.key === it.key) return { ...x, ...p }
    if (!sameKind(it, x)) return x
    if ('deposit_account_id' in p && x.deposit_account_id && x.deposit_account_id !== it.deposit_account_id) return x
    return { ...x, ...p }
  }))

  async function addFiles(fs: File[]) {
    if (!client) return
    const files = fs.filter((f) => OK.test(f.name) && !f.name.startsWith('.') && !f.name.startsWith('~$'))
    if (!files.length) { setErr('No .xlsx, .csv or .zip files in what you added.'); return }
    setErr('')
    const stamp = Date.now()
    const fresh: Item[] = files.map((f, k) => ({
      key: `${stamp}-${k}`, filename: f.name, upload_id: null, status: 'uploading', role: 'ignore', profile_id: null,
      modes: null, deposit_account_id: null, fits: [], guessedModes: [],
    }))
    const isFresh = (x: Item) => fresh.some((f) => f.key === x.key)
    setItems((xs) => [...xs, ...fresh])
    const form = new FormData()
    files.forEach((f) => form.append('files', f))
    let ups: { id: number; filename: string }[]
    try {
      ups = await api<any[]>(`/api/clients/${client.id}/uploads`, { form })
    } catch (e: any) {
      setItems((xs) => xs.map((x) => (isFresh(x) ? { ...x, status: 'failed', error: e.message } : x)))
      return
    }
    // A zip becomes several uploads: one row per upload.
    setItems((xs) => [
      ...xs.filter((x) => !isFresh(x)),
      ...ups.map((u) => ({ ...fresh[0], key: `u${u.id}`, filename: u.filename, upload_id: u.id, status: 'reading' as const })),
    ])
    await Promise.all(ups.map((u) => detect(u.id)))
  }

  async function detect(uploadId: number, mapped?: { profileId: number; kind: LayoutKind }) {
    if (!client) return
    try {
      const d = await api<DetectT>(`/api/clients/${client.id}/uploads/${uploadId}/detect`, { method: 'POST' })
      setItems((xs) => {
        const others = xs.filter((x) => x.key !== `u${uploadId}`)
        let role: Role = d.role ?? 'ignore'
        if (role === 'billing' && others.some((x) => x.role === 'billing')) role = 'statement'
        if (role === 'zoho' && (type === 'B' || others.some((x) => x.role === 'zoho'))) role = 'ignore'
        if (mapped) role = mapped.kind // the layout just mapped for this file says what it is
        const fit = mapped ? d.fits.find((f) => f.profile_id === mapped.profileId)
          : d.fits.find((f) => choicesFor(role).some((p) => p.id === f.profile_id)) ?? d.fits.find((f) => KIND_ROLE[f.kind] === role) // a layout saved a moment ago
        return xs.map((x) => (x.key === `u${uploadId}` ? {
          ...x, status: d.fits.length ? 'ready' : 'failed', error: d.fits.length ? undefined : 'No saved layout reads this file',
          role: d.fits.length ? role : 'ignore', profile_id: fit?.profile_id ?? choicesFor(role)[0]?.id ?? null, fits: d.fits,
          guessedModes: d.modes, deposit_account_id: x.deposit_account_id ?? d.deposit_account_id,
        } : x))
      })
    } catch (e: any) {
      patch(`u${uploadId}`, { status: 'failed', error: e.message })
    }
  }

  async function mapped(it: Item, profileId: number, kind: LayoutKind) {
    setMapping(null)
    await qc.invalidateQueries({ queryKey: ['profiles', client?.id] })
    patch(it.key, { status: 'reading', error: undefined })
    // Other files that no layout read may be the same layout (a folder of daily statements): read them again too.
    const again = items.filter((x) => x.key !== it.key && x.upload_id && x.status === 'failed')
    await Promise.all([detect(it.upload_id!, { profileId, kind }), ...again.map((x) => detect(x.upload_id!))])
  }

  const { getRootProps, getInputProps, isDragActive } = useDropzone({ multiple: true, noClick: true, onDrop: (fs) => addFiles(fs) })

  const statements = items.filter((i) => i.role === 'statement')
  const zoho = items.find((i) => i.role === 'zoho')
  const problems: string[] = []
  if (items.some((i) => i.status === 'uploading' || i.status === 'reading')) problems.push('Reading the files…')
  if (items.filter((i) => i.role === 'billing').length !== 1) problems.push(`Mark one file as the ${t.leftLabel.toLowerCase()}`)
  if (!statements.length) problems.push('Mark at least one file as a payment statement')
  if (items.filter((i) => i.role === 'zoho').length > 1) problems.push('Only one Zoho invoice export')
  for (const st of statements) {
    if (!st.profile_id) problems.push(`${st.filename}: choose its layout`)
    if (!st.deposit_account_id) problems.push(`${st.filename}: choose its Deposit To account`)
    if (type === 'A' && modesOf(st).length === 0) problems.push(`${st.filename}: choose its payment mode`)
  }
  if (!rules) problems.push('Choose the rule set')
  const covered = new Set(statements.flatMap((s) => modesOf(s)))
  const toRecord = type === 'A' ? availableModes.filter((m) => recordable.includes(m) && !covered.has(m)) : []

  async function submit() {
    if (!client || !org || problems.length || !billing) return
    setErr('')
    setBusy(true)
    try {
      const s = await api(`/api/clients/${client.id}/reco-sessions`, {
        body: {
          name, org_id: org.id, input_type: type, ruleset_id: rules,
          left_upload_id: billing.upload_id, left_profile_id: billing.profile_id,
          zoho_upload_id: type === 'A' && zoho ? zoho.upload_id : null, zoho_profile_id: type === 'A' && zoho ? zoho.profile_id : null,
          statements: statements.map((st) => ({
            upload_id: st.upload_id, profile_id: st.profile_id, deposit_account_id: st.deposit_account_id,
            modes: type === 'A' ? modesOf(st) : null,
          })),
        },
      })
      nav(`/reco/${s.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  const roleLabel: Record<Role, string> = { billing: t.leftLabel, statement: 'Payment statement', zoho: 'Zoho invoice export', ignore: 'Leave out' }
  const roles: Role[] = type === 'A' ? ['billing', 'statement', 'zoho', 'ignore'] : ['billing', 'statement', 'ignore']

  return (
    <div className="mx-auto max-w-5xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New reconciliation</h1>
        <p className="text-sm text-muted-foreground">{companyLine(client, org)}</p>
      </div>

      <Card>
        <CardHeader><CardTitle>1. What does the invoice side look like?</CardTitle></CardHeader>
        <CardContent className="grid gap-3 md:grid-cols-2">
          {(['A', 'B'] as const).map((k) => (
            <button
              key={k}
              onClick={() => { setType(k); setRulesSel(null); setItems((xs) => xs.map((x) => (x.role === 'zoho' && k === 'B' ? { ...x, role: 'ignore' } : x))) }}
              className={cn('rounded-lg border p-3 text-left transition-colors cursor-pointer', type === k ? 'border-primary bg-primary/5 ring-1 ring-primary' : 'border-border hover:bg-muted')}
            >
              <div className="text-sm font-medium">{TYPES[k].title}</div>
              <div className="mt-1 text-xs text-muted-foreground">{TYPES[k].text}</div>
            </button>
          ))}
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <div>
            <CardTitle>2. Files</CardTitle>
            <p className="mt-0.5 text-xs text-muted-foreground">
              Add the {t.leftLabel.toLowerCase()} and every statement together: UPI, card and the rest{type === 'A' ? none ? '' : ', plus the Zoho invoice export if you have it' : ''}. Drop files or a whole folder.
              {' '}A client's own layout can be mapped once with <b>Map columns</b>, or the client can fill in a template.
            </p>
          </div>
          <div className="flex shrink-0 flex-wrap gap-2">
            {type === 'A' && (
              <Button variant="outline" size="sm" onClick={() => download('/api/reco-templates/billing', 'Billing sheet template.xlsx').catch((e) => setErr(e.message))}>
                <Download className="h-3.5 w-3.5" /> Billing sheet template
              </Button>
            )}
            <Button variant="outline" size="sm" onClick={() => download('/api/reco-templates/statement', 'Payment statement template.xlsx').catch((e) => setErr(e.message))}>
              <Download className="h-3.5 w-3.5" /> Statement template
            </Button>
            <Button variant="outline" size="sm" title="Razorpay's Payments export: upload it as it comes" onClick={() => download('/api/reco-templates/razorpay', 'Razorpay payments template.xlsx').catch((e) => setErr(e.message))}>
              <Download className="h-3.5 w-3.5" /> Razorpay payments
            </Button>
          </div>
        </CardHeader>
        <CardContent className="space-y-3">
          <div {...getRootProps()} className={cn('flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed px-4 py-6 text-center', isDragActive ? 'border-primary bg-primary/5' : 'border-border')}>
            <input {...getInputProps()} />
            <UploadCloud className="h-6 w-6 text-muted-foreground" />
            <div className="text-sm">Drop files or a folder here</div>
            <div className="flex gap-2">
              <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs hover:bg-muted">
                <UploadCloud className="h-3.5 w-3.5" /> Choose files
                <input type="file" multiple accept=".xlsx,.csv,.zip" className="hidden" onChange={(e) => { addFiles([...(e.target.files ?? [])]); e.target.value = '' }} />
              </label>
              <button type="button" className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-xs hover:bg-muted" onClick={() => folderRef.current?.click()}>
                <FolderOpen className="h-3.5 w-3.5" /> Choose a folder
              </button>
              <input ref={folderRef} type="file" multiple className="hidden" {...({ webkitdirectory: '', directory: '' } as any)} onChange={(e) => { addFiles([...(e.target.files ?? [])]); e.target.value = '' }} />
            </div>
          </div>

          {items.length > 0 && (
            <div className="overflow-x-auto rounded-lg border border-border">
              <table className="w-full text-sm">
                <thead className="bg-muted/60 text-left text-xs text-muted-foreground">
                  <tr>
                    <th className="px-3 py-2 font-medium">File</th>
                    <th className="px-3 py-2 font-medium">What it is</th>
                    <th className="px-3 py-2 font-medium">Layout</th>
                    <th className="px-3 py-2 font-medium">{type === 'A' ? 'Payment mode and Deposit To' : 'Deposit To'}</th>
                    <th className="w-8" />
                  </tr>
                </thead>
                <tbody>
                  {items.map((i) => {
                    const fit = i.fits.find((f) => f.profile_id === i.profile_id)
                    const mine = modesOf(i)
                    return (
                      <tr key={i.key} className="border-t border-border align-top">
                        <td className="max-w-56 px-3 py-2">
                          <div className="truncate font-medium" title={i.filename}>{i.filename}</div>
                          {i.status === 'uploading' || i.status === 'reading' ? (
                            <div className="flex items-center gap-1 text-xs text-muted-foreground"><Loader2 className="h-3 w-3 animate-spin" /> {i.status === 'uploading' ? 'Uploading' : 'Reading'}…</div>
                          ) : i.error ? <div className="text-xs text-danger">{i.error}</div> : fit ? <div className="text-xs text-muted-foreground">{fit.rows} lines read</div> : null}
                          {i.upload_id && (i.status === 'ready' || i.status === 'failed') && can('reco:prepare') && (
                            <button className="mt-0.5 inline-flex cursor-pointer items-center gap-1 whitespace-nowrap text-xs text-primary hover:underline" onClick={() => setMapping(i)}>
                              <Columns3 className="h-3 w-3" /> {i.status === 'failed' ? 'Map columns' : editable(i) ? 'Change columns' : 'Map columns'}
                            </button>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          <Select className="h-8 text-xs" value={i.role} disabled={i.status !== 'ready'} onChange={(e) => {
                            const role = e.target.value as Role
                            const f = i.fits.find((x) => choicesFor(role).some((p) => p.id === x.profile_id))
                            patch(i.key, { role, profile_id: f?.profile_id ?? choicesFor(role)[0]?.id ?? null })
                          }}>
                            {roles.map((r) => <option key={r} value={r}>{roleLabel[r]}</option>)}
                          </Select>
                        </td>
                        <td className="px-3 py-2">
                          {i.role !== 'ignore' && (
                            <Select className="h-8 text-xs" value={i.profile_id ?? ''} onChange={(e) => patch(i.key, { profile_id: Number(e.target.value) })}>
                              {choicesFor(i.role).map((p) => {
                                const f = i.fits.find((x) => x.profile_id === p.id)
                                return <option key={p.id} value={p.id}>{p.client_id ? `${client?.name}: ` : ''}{p.name}{f ? ` (${f.rows} lines)` : ' (does not read this file)'}</option>
                              })}
                            </Select>
                          )}
                        </td>
                        <td className="px-3 py-2">
                          {i.role === 'statement' && (
                            <div className="space-y-1.5">
                              {type === 'A' && (
                                <div className="flex flex-wrap gap-1.5">
                                  {availableModes.map((m) => (
                                    <label key={m} className={cn('flex cursor-pointer items-center rounded-full border px-2 py-0.5 text-xs', mine.includes(m) ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground')}>
                                      <input type="checkbox" className="sr-only" checked={mine.includes(m)} onChange={(e) => setStatement(i, { modes: e.target.checked ? [...mine, m] : mine.filter((x) => x !== m) })} />
                                      {m}
                                    </label>
                                  ))}
                                </div>
                              )}
                              <Select className={cn('h-8 text-xs', !i.deposit_account_id && 'border-danger')} value={i.deposit_account_id ?? ''} onChange={(e) => setStatement(i, { deposit_account_id: Number(e.target.value) })}>
                                <option value="" disabled>Deposit To…</option>
                                {active.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                              </Select>
                            </div>
                          )}
                        </td>
                        <td className="px-2 py-2">
                          <button className="cursor-pointer text-muted-foreground hover:text-danger" title="Remove" onClick={() => setItems((xs) => xs.filter((x) => x.key !== i.key))}><Trash2 className="h-4 w-4" /></button>
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )}
          {active.length === 0 && (
            <p className="flex items-center gap-1 text-xs text-danger">
              <AlertTriangle className="h-3.5 w-3.5" /> No Deposit To accounts for this org yet.
              {me?.user.role !== 'member' ? <Link to="/connect" className="underline">{none ? 'Add this company\'s accounts in Connect' : 'Sync from Zoho or upload the Chart of Accounts in Connect'}</Link> : ' Ask a firm admin to add them.'}
            </p>
          )}
          {type === 'A' && statements.length > 0 && (
            <p className="text-xs text-muted-foreground">
              Each statement is matched only against its own mode column of the billing sheet, and its payments go to its own Deposit To account. Setting the mode or Deposit To on one statement fills in the others of the same layout.
              {toRecord.length > 0 && ` ${toRecord.join(', ')} has no statement: after matching you'll see those receipts and can choose to record them.`}
            </p>
          )}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>3. Rules</CardTitle></CardHeader>
        <CardContent className="grid gap-4 md:grid-cols-2">
          <div>
            <Label>Rule set</Label>
            <Select value={rules ?? ''} onChange={(e) => setRulesSel(Number(e.target.value))}>
              {ruleChoices.map((r) => <option key={r.id} value={r.id}>{r.client_id ? `${client?.name}: ` : ''}{r.name}</option>)}
            </Select>
            {rs && (
              <p className="mt-1.5 text-xs text-muted-foreground">
                Dates T{fmtOff(rs.config.date_offset?.min ?? -3)} to T{fmtOff(rs.config.date_offset?.max ?? 3)}, amount tolerance ₹{rs.config.amount_tolerance?.abs ?? 15}
                {rs.config.reference_match?.enabled ? ', payment reference matched first (UPI ID exact, card on last 4 digits)' : ''}.
              </p>
            )}
          </div>
          <div>
            <Label>Name</Label>
            <Input value={name} onChange={(e) => setName(e.target.value)} />
          </div>
        </CardContent>
      </Card>
      {err && <p className="text-sm text-danger">{err}</p>}
      {mapping && client && mapping.upload_id && (
        <MapColumns
          clientId={client.id}
          uploadId={mapping.upload_id}
          filename={mapping.filename}
          kinds={type === 'A' ? ['billing', 'statement'] : ['statement']}
          initialKind={type === 'A' && (mapping.role === 'billing' || (mapping.role !== 'statement' && !items.some((x) => x.role === 'billing'))) ? 'billing' : 'statement'}
          editing={editable(mapping)}
          onClose={() => setMapping(null)}
          onSaved={(pid, kind) => mapped(mapping, pid, kind)}
        />
      )}
      <div className="flex items-center justify-end gap-3">
        {problems.length > 0 && items.length > 0 && <Badge tone="low">{problems[0]}</Badge>}
        <Button disabled={busy || problems.length > 0 || !can('reco:prepare')} onClick={submit}>{busy ? 'Starting…' : 'Run matching'}</Button>
      </div>
    </div>
  )
}

function fmtOff(n: number) {
  return n >= 0 ? `+${n}` : `${n}`
}
