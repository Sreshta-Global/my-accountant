import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Landmark, Loader2, X } from 'lucide-react'
import { useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { useNavigate } from 'react-router-dom'
import { PostToZoho } from '@/components/Zoho'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { Tabs } from '@/components/ui/tabs'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { cn, money } from '@/lib/utils'

type FileCheckT = { upload_id?: number; filename: string; fits: boolean; message?: string; eco?: string; payouts?: number; net?: string; sale?: string; tcs?: string; tds?: string; kept?: string; from?: string; to?: string; unpaid?: number }
const OK = ['.csv', '.xlsx', '.xlsm', '.txt']

export function PayoutUpload({ clientId, orgId, canPrepare }: { clientId: number; orgId: number; canPrepare: boolean }) {
  const nav = useNavigate()
  const [checks, setChecks] = useState<FileCheckT[]>([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [name, setName] = useState('')
  async function add(files: File[]) {
    const good = files.filter((f) => OK.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.'))
    if (!good.length) { setErr('Upload the settlement reports as CSV or Excel (.xlsx).'); return }
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      good.forEach((f) => form.append('files', f))
      const r = await api<FileCheckT[]>(`/api/clients/${clientId}/payout-files`, { form })
      setChecks((c) => [...c, ...r])
    } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const dz = useDropzone({ multiple: true, onDrop: add })
  const ready = checks.filter((c) => c.fits && c.upload_id)
  async function read() {
    setBusy(true)
    setErr('')
    try {
      const b = await api<any>(`/api/clients/${clientId}/sales-batches/payout`, { body: { org_id: orgId, name, upload_ids: ready.map((c) => c.upload_id) } })
      nav(`/sales/${b.id}`)
    } catch (e: any) { setErr(e.message); setBusy(false) }
  }
  return (
    <Card>
      <CardHeader><CardTitle>Marketplace settlement reports</CardTitle></CardHeader>
      <CardContent className="space-y-4">
        <div {...dz.getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center',
          dz.isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
          <input {...dz.getInputProps()} aria-label="Settlement reports" />
          {busy ? <Loader2 className="h-7 w-7 animate-spin text-muted-foreground" /> : <Landmark className="h-7 w-7 text-muted-foreground" />}
          <div className="text-sm font-medium">Drop the settlement reports here, or click to pick them</div>
          <div className="text-xs text-muted-foreground">Amazon payments transaction report (electronic and COD), Flipkart settlement workbook, Myntra settlement workbook.</div>
        </div>
        {checks.length > 0 && (
          <div className="divide-y divide-border rounded-md border border-border">
            {checks.map((c, i) => (
              <div key={`${c.upload_id ?? c.filename}-${i}`} className="space-y-1 px-3 py-2 text-sm">
                <div className="flex items-center gap-2">
                  {c.fits ? <CheckCircle2 className="h-4 w-4 shrink-0 text-success" /> : <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />}
                  <span className="min-w-0 flex-1 truncate font-medium">{c.filename}</span>
                  {c.fits && <span className="text-xs text-muted-foreground">{c.eco} settlement</span>}
                  <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Remove ${c.filename}`} onClick={() => setChecks(checks.filter((_, j) => j !== i))}><X className="h-3.5 w-3.5" /></button>
                </div>
                {c.fits ? (
                  <div className="pl-6 text-xs text-muted-foreground">
                    {c.payouts} payouts, {money(c.net)} to the bank · {c.from} to {c.to} · sales {money(c.sale)}, kept by {c.eco} {money(c.kept)}, TCS {money(c.tcs)}, TDS {money(c.tds)}
                    {!!c.unpaid && <div className="text-[oklch(0.45_0.1_70)]">{c.unpaid} settlement{c.unpaid === 1 ? ' has' : 's have'} no bank transfer in the file (paid later, or kept against a negative balance).</div>}
                  </div>
                ) : <div className="pl-6 text-xs text-[oklch(0.45_0.1_70)]">{c.message}</div>}
              </div>
            ))}
          </div>
        )}
        <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
          <li>Each payout is booked as a receipt at the full sale value into the bank you pick, applied to its invoices, with TDS 194-O as tax withheld.</li>
          <li>Fees, ads and other charges are not booked as expenses. What the marketplace kept goes as a payment to it from the same bank, against its fee bills, or as an advance if the bill isn't in Zoho yet.</li>
          <li>TCS goes to the TCS receivable account by one journal per payout. The bank moves by exactly the payout.</li>
          <li>Read the matching sales reports first, so orders find their invoices. Orders without an invoice are kept as the customer's advance.</li>
        </ul>
        <div className="max-w-sm"><Label>Batch name</Label><Input value={name} placeholder="e.g. Amazon payouts Q1" onChange={(e) => setName(e.target.value)} /></div>
        {err && <p className="text-sm text-danger">{err}</p>}
        <div className="flex justify-end">
          <Button disabled={busy || !ready.length || !canPrepare} onClick={read}>{busy ? 'Working…' : `Read ${ready.length || ''} settlement report${ready.length === 1 ? '' : 's'}`}</Button>
        </div>
      </CardContent>
    </Card>
  )
}

type PayoutT = {
  n: number; eco: string; ref: string; date: string | null; net: string; sale: string; tcs: string; tds: string; kept: string; lines: number; file: string
  bank: { date: string | null; amount: string } | null; has_transfers: boolean; pays: { no: string; amount: string; tds: string; order: string }[]
  refunds: { no: string; amount: string; order: string }[]; not_invoiced: { order: string; amount: string; tds: string; refund?: boolean }[]
  others: [string, string][]; others_count: number; problems: string[]; posted_parts: string[]; confirmed: boolean; booked_in?: number
}
type PayoutsT = { batch: any; payouts: PayoutT[]; settings: Record<string, any>; accounts: { id: number; name: string; account_type: string | null }[]; vendors: { id: number; name: string; gstin: string | null }[]; ecos: string[] }

export function PayoutReview({ bid }: { bid: string }) {
  const { can } = useAuth()
  const qc = useQueryClient()
  const { data } = useQuery<PayoutsT>({ queryKey: ['payouts', bid], queryFn: () => api(`/api/sales-batches/${bid}/payouts`) })
  const [tab, setTab] = useState<'payouts' | 'zoho'>('payouts')
  const [open, setOpen] = useState<number | null>(null)
  const [msg, setMsg] = useState('')
  if (!data) return <p className="text-sm text-muted-foreground">Loading…</p>
  const st = data.batch.stats ?? {}
  const sum = (f: keyof PayoutT) => data.payouts.reduce((s, p) => s + Number(p[f] as string), 0)
  const refresh = () => { qc.invalidateQueries({ queryKey: ['payouts', bid] }); qc.invalidateQueries({ queryKey: ['payout-zoho', bid] }) }
  return (
    <div className="space-y-4">
      <div>
        <h1 className="text-xl font-semibold">{data.batch.name}</h1>
        <p className="text-sm text-muted-foreground">{data.batch.org_name} · {data.payouts.length} payouts · {(st.reports ?? []).map((r: any) => r.file).join(', ')}</p>
      </div>
      <div className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {([['To the bank', sum('net')], ['Sales received (gross)', sum('sale')], ['Kept by the marketplace', sum('kept')], ['TCS', sum('tcs')], ['TDS 194-O', sum('tds')]] as const).map(([l, v]) => (
          <Card key={l}><CardContent className="p-3"><div className="text-xs text-muted-foreground">{l}</div><div className="text-lg font-semibold tabular-nums">{money(v)}</div></CardContent></Card>
        ))}
      </div>
      <PayoutSettings data={data} clientId={data.batch.client_id} orgId={data.batch.org_id} canEdit={can('sales:prepare')} onSaved={() => { setMsg('Saved.'); refresh() }} />
      {msg && <div className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm">{msg}</div>}
      <Tabs<'payouts' | 'zoho'> value={tab} onChange={setTab} items={[{ value: 'payouts', label: 'Payouts', count: data.payouts.length }, { value: 'zoho', label: 'Post to Zoho' }]} />
      {tab === 'zoho' ? (
        <PostToZoho previewUrl={`/api/sales-batches/${bid}/payout-preview`} postUrl={`/api/sales-batches/${bid}/payout-post`} queryKey={['payout-zoho', bid]}
          canPost={can('sales:post')} onPosted={refresh}
          intro="Per payout: the receipt (applied to its invoices, TDS withheld), refunds of credit notes, the TCS journal, then the payment to the marketplace for what it kept, applied to its open bills." />
      ) : (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className="border-b border-border text-left text-xs text-muted-foreground">
              <th className="px-3 py-2">Marketplace</th><th className="px-3 py-2">Date</th><th className="px-3 py-2">Payout</th><th className="px-3 py-2 text-right">To bank</th>
              <th className="px-3 py-2 text-right">Gross</th><th className="px-3 py-2 text-right">Kept</th><th className="px-3 py-2 text-right">TCS</th><th className="px-3 py-2 text-right">TDS</th>
              <th className="px-3 py-2">Invoices</th><th className="px-3 py-2">Status</th></tr></thead>
            <tbody>
              {data.payouts.map((p) => (
                <PayoutRow key={p.n} p={p} open={open === p.n} onToggle={() => setOpen(open === p.n ? null : p.n)} bid={bid} canConfirm={can('sales:approve')} onChange={refresh} />
              ))}
            </tbody>
          </table>
        </Card>
      )}
    </div>
  )
}

function PayoutRow({ p, open, onToggle, bid, canConfirm, onChange }: { p: PayoutT; open: boolean; onToggle: () => void; bid: string; canConfirm: boolean; onChange: () => void }) {
  const posted = p.posted_parts.length > 0
  const noTransfer = p.has_transfers && !p.bank
  return (
    <>
      <tr className="cursor-pointer border-b border-border hover:bg-muted/40" onClick={onToggle}>
        <td className="px-3 py-1.5">{p.eco}</td><td className="px-3 py-1.5 tabular-nums">{p.date ?? '—'}</td>
        <td className="max-w-48 truncate px-3 py-1.5 font-mono text-xs">{p.ref}</td>
        <td className="px-3 py-1.5 text-right tabular-nums">{money(p.net)}</td><td className="px-3 py-1.5 text-right tabular-nums">{money(p.sale)}</td>
        <td className="px-3 py-1.5 text-right tabular-nums">{money(p.kept)}</td><td className="px-3 py-1.5 text-right tabular-nums">{money(p.tcs)}</td>
        <td className="px-3 py-1.5 text-right tabular-nums">{money(p.tds)}</td>
        <td className="px-3 py-1.5 text-xs">{p.pays.length} paid{p.refunds.length ? ` · ${p.refunds.length} refunds` : ''}{p.not_invoiced.length ? <span className="text-[oklch(0.45_0.1_70)]"> · {p.not_invoiced.length} not invoiced</span> : ''}</td>
        <td className="px-3 py-1.5 text-xs">{posted ? <span className="text-success">in Zoho ({p.posted_parts.length})</span> : p.problems.length ? <span className="text-[oklch(0.45_0.1_70)]">{p.problems.length} to sort</span> : <span className="text-success">ready</span>}</td>
      </tr>
      {open && (
        <tr className="border-b border-border bg-muted/20"><td colSpan={10} className="space-y-2 px-4 py-3 text-xs">
          {p.problems.map((x) => <div key={x} className="flex items-start gap-1 text-[oklch(0.45_0.1_70)]"><AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />{x}</div>)}
          {p.bank && <div>Bank transfer in the file: {money(p.bank.amount)} on {p.bank.date}</div>}
          {noTransfer && canConfirm && (
            <label className="flex items-center gap-2"><input type="checkbox" checked={p.confirmed} onChange={async (e) => {
              await api(`/api/sales-batches/${bid}/payouts/confirm`, { body: { payouts: [p.n], confirmed: e.target.checked } }); onChange()
            }} /> I checked the bank: post this payout anyway</label>
          )}
          <div className="grid gap-3 md:grid-cols-3">
            <div><div className="font-medium">Invoices paid ({p.pays.length})</div>{p.pays.slice(0, 60).map((x, i) => <div key={i} className="flex justify-between gap-2"><span className="font-mono">{x.no}</span><span className="tabular-nums">{money(x.amount)}{Number(x.tds) ? ` · TDS ${x.tds}` : ''}</span></div>)}{p.pays.length > 60 && <div>and {p.pays.length - 60} more</div>}</div>
            <div><div className="font-medium">Not invoiced in the app ({p.not_invoiced.length})</div>{p.not_invoiced.slice(0, 40).map((x, i) => <div key={i} className="flex justify-between gap-2"><span className="truncate font-mono">{x.order}</span><span className="tabular-nums">{money(x.amount)}</span></div>)}
              {p.not_invoiced.length > 0 && <div className="mt-1 text-muted-foreground">Kept on the receipt as the customer's advance; read the sales report of their month and it is knocked off later.</div>}</div>
            <div><div className="font-medium">Charges and credits not tied to an order ({p.others_count})</div>{p.others.slice(0, 30).map(([n, a], i) => <div key={i} className="flex justify-between gap-2"><span className="truncate">{n}</span><span className="tabular-nums">{money(a)}</span></div>)}
              {p.refunds.length > 0 && <><div className="mt-2 font-medium">Credit notes refunded</div>{p.refunds.map((x, i) => <div key={i} className="flex justify-between"><span className="font-mono">{x.no}</span><span>{money(x.amount)}</span></div>)}</>}</div>
          </div>
        </td></tr>
      )}
    </>
  )
}

function PayoutSettings({ data, clientId, orgId, canEdit, onSaved }: { data: PayoutsT; clientId: number; orgId: number; canEdit: boolean; onSaved: () => void }) {
  const init = () => ({ ecos: Object.fromEntries(data.ecos.map((e) => [e, { bank_id: data.settings[e]?.bank_id ?? null, vendor_id: data.settings[e]?.vendor_id ?? null }])), tcs_account_id: data.settings.tcs_account_id ?? null })
  const [f, setF] = useState(init)
  const [err, setErr] = useState('')
  const banks = data.accounts.filter((a) => /bank|cash|payment clearing/i.test(a.account_type ?? ''))
  const assets = data.accounts.filter((a) => /asset|tax/i.test(a.account_type ?? '') || /tcs/i.test(a.name))
  const missing = data.ecos.some((e) => !f.ecos[e]?.bank_id || !f.ecos[e]?.vendor_id) || !f.tcs_account_id
  return (
    <Card>
      <CardContent className="space-y-3 p-4">
        <div className="text-sm font-medium">Where each payout is booked{missing && <span className="ml-2 text-xs font-normal text-[oklch(0.45_0.1_70)]">pick these once; they are saved for the client</span>}</div>
        <fieldset disabled={!canEdit} className="grid gap-3 md:grid-cols-3">
          {data.ecos.map((e) => (
            <div key={e} className="space-y-1">
              <Label hint="from the Chart of Accounts">{e} pays into</Label>
              <Select value={f.ecos[e]?.bank_id ?? ''} onChange={(ev) => setF({ ...f, ecos: { ...f.ecos, [e]: { ...f.ecos[e], bank_id: Number(ev.target.value) || null } } })}>
                <option value="">Pick the bank account…</option>{banks.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </Select>
              <Label hint="its fee bills are paid from the same bank">{e} as a vendor</Label>
              <Select value={f.ecos[e]?.vendor_id ?? ''} onChange={(ev) => setF({ ...f, ecos: { ...f.ecos, [e]: { ...f.ecos[e], vendor_id: Number(ev.target.value) || null } } })}>
                <option value="">Pick the vendor…</option>{data.vendors.map((v) => <option key={v.id} value={v.id}>{v.name}{v.gstin ? ` · ${v.gstin}` : ''}</option>)}
              </Select>
            </div>
          ))}
          <div className="space-y-1">
            <Label hint="from the Chart of Accounts">TCS receivable account</Label>
            <Select value={f.tcs_account_id ?? ''} onChange={(ev) => setF({ ...f, tcs_account_id: Number(ev.target.value) || null })}>
              <option value="">Pick the account…</option>{(assets.length ? assets : data.accounts).map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </Select>
          </div>
        </fieldset>
        {err && <p className="text-sm text-danger">{err}</p>}
        {canEdit && <Button size="sm" onClick={async () => {
          setErr('')
          try { await api(`/api/clients/${clientId}/payout-settings?org_id=${orgId}`, { method: 'PUT', body: f }); onSaved() } catch (e: any) { setErr(e.message) }
        }}>Save</Button>}
      </CardContent>
    </Card>
  )
}
