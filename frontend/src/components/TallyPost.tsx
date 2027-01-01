import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Download, Send, Settings } from 'lucide-react'
import { useEffect, useMemo, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { money } from '@/lib/utils'

type Entry = { ledger: string; amount: string; bill_ref?: string; bill_type?: string }
type Item = {
  id: number | string; bill_id: number | string; label: string; amount: string; voucher_type: string; entries: Entry[]; problem: string | null; notes: string[]
  posted: { status: string; where: string; id: string | null; how?: string; at: string } | null; last_error: string | null
  waiting: { status: string } | null
}
type Preview = {
  company: string | null; connector: string | null; online: boolean; tally_ok: boolean; writes: boolean | null; connector_version: string | null
  company_open: boolean; open_on?: string | null; post_ok?: boolean; queued?: number; copies?: number; items: Item[]; ready: number; posted: number
}
const ROLE: Record<string, string> = {
  cgst: 'Input CGST', sgst: 'Input SGST / UTGST', igst: 'Input IGST', cess: 'Input Cess', tds: 'TDS deducted (payable)',
  round_off: 'Round off', discount: 'Discount after tax',
  out_cgst: 'Output CGST', out_sgst: 'Output SGST / UTGST', out_igst: 'Output IGST', out_cess: 'Output Cess',
}
const BILL_ROLES = ['cgst', 'sgst', 'igst', 'cess', 'tds', 'round_off', 'discount']
const SALES_ROLES = ['out_cgst', 'out_sgst', 'out_igst', 'out_cess', 'round_off']

/** Bills › Post to Tally: each approved bill as a Tally voucher, posted through the connector or downloaded as an import file. */
export function TallyPost({ bid, orgId, canPost, canPrepare, onPosted, kind = 'bills' }: { bid: string; orgId: number; canPost: boolean; canPrepare: boolean; onPosted: () => void; kind?: 'bills' | 'sales' | 'settlement' | 'payroll' }) {
  const sales = kind === 'sales'
  const settle = kind === 'settlement'
  const pay = kind === 'payroll'
  const base = pay ? `/api/payroll/months/${bid}` : settle ? `/api/eco-settlements/${bid}` : sales ? `/api/sales-batches/${bid}` : `/api/bill-batches/${bid}`
  const noun = settle || pay ? 'entries' : sales ? 'documents' : 'bills'
  const generic = sales || settle || pay
  const qc = useQueryClient()
  const [sel, setSel] = useState<Set<number | string>>(new Set())
  const [open, setOpen] = useState<number | string | null>(null)
  const [confirm, setConfirm] = useState(false)
  const [settings, setSettings] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const key = [`${kind}-tally`, bid]
  const { data, isLoading, error } = useQuery<Preview>({
    queryKey: key, queryFn: () => api(`${base}/tally-preview`),
    refetchInterval: (q) => (q.state.data?.items.some((i) => i.waiting) ? 3000 : false),
  })
  const ready = useMemo(() => data?.items.filter((i) => !i.problem && !i.posted && !i.waiting) ?? [], [data])
  useEffect(() => { setSel(new Set(ready.map((i) => i.id))) }, [ready.length]) // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = () => { qc.invalidateQueries({ queryKey: key }); onPosted() }
  const post = useMutation({
    mutationFn: () => api<any>(`${base}/tally-post`, { body: generic ? { ids: [...sel], company: data?.company } : { bill_ids: [...sel], company: data?.company } }),
    onSuccess: (r) => { setConfirm(false); setErr(''); setMsg(`Sent ${r.queued} to Tally. Each shows Posted once Tally has created the voucher.`); refresh() },
    onError: (e: Error) => { setConfirm(false); setErr(e.message) },
  })
  const file = useMutation({
    mutationFn: () => download(`${base}/tally-xml?ids=${[...sel].join(',')}`, `tally-${kind}-${bid}.xml`),
    onError: (e: Error) => setErr(e.message),
  })
  const imported = useMutation({
    mutationFn: () => api<any>(`${base}/tally-imported`, { body: generic ? { ids: [...sel] } : { bill_ids: [...sel] } }),
    onSuccess: (r) => { setMsg(`Marked ${r.marked} as in Tally.`); refresh() },
    onError: (e: Error) => setErr(e.message),
  })
  if (isLoading) return <p className="text-sm text-muted-foreground">Loading…</p>
  if (error || !data) return <p className="text-sm text-danger">{(error as Error)?.message}</p>
  const chosen = data.items.filter((i) => sel.has(i.id))
  const total = chosen.reduce((s, i) => s + Number(i.amount || 0), 0)
  const toggle = (id: number | string) => setSel((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n })

  return (
    <div className="space-y-3">
      <Card>
        <CardContent className="space-y-2 p-4 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <span>Posts into Tally company</span><span className="font-semibold">{data.company ?? 'not linked'}</span>
            {data.company_open ? <Badge tone="high">open in Tally{data.open_on ? ` on ${data.open_on}` : ''}</Badge> : <Badge tone="low">not open in Tally</Badge>}
            <span className="text-muted-foreground">· connector {data.connector ?? 'none'}</span>
            {data.online ? <Badge tone="high">online</Badge> : <Badge tone="low">offline</Badge>}
            {data.writes === true && <Badge tone="high">posting allowed</Badge>}
            {data.writes === false && <Badge tone="low">read only</Badge>}
            {!pay && <Button size="sm" variant="outline" className="ml-auto" onClick={() => setSettings((x) => !x)}><Settings className="h-3.5 w-3.5" /> Settings</Button>}
          </div>
          {pay ? <p className="text-xs text-muted-foreground">
            The month's salary becomes one Journal voucher, on the last day of the month, with the ledgers chosen above. Nothing else is created in
            Tally, and the entry goes in only once.
          </p> : settle ? <p className="text-xs text-muted-foreground">
            Each approved payout becomes a Receipt voucher: the settlement ledger debited, the customers credited against the invoices it pays
            (Agst Ref). With the switches in Sales › Marketplaces › Rules: a Contra moving the payout to the bank, the marketplace's bills
            paid from the settlement ledger, and each ended month's TDS / TCS as a Journal. Fees are not booked from the settlement. Ledgers
            must already be in Tally (Sync from Tally). Each voucher goes into Tally only once.
          </p> : sales ? <p className="text-xs text-muted-foreground">
            Each approved invoice becomes one Sales voucher: the customer debited with a bill-wise New Ref of the invoice number, the sales
            ledger and Output GST credited, round off as set below. A credit note is the reverse, set against the original invoice. Ledgers
            must already be in Tally (Sync from Tally): nothing is created there. A document goes into Tally only once.
          </p> : <p className="text-xs text-muted-foreground">
            Each approved bill becomes one voucher: the supplier credited with a bill-wise New Ref of the bill number, the expense ledgers and
            Input GST debited, TDS and round off as set below. Ledgers must already be in Tally (Sync from Tally): nothing is created there.
            A bill goes into Tally only once, whether posted from here or imported from the file.
          </p>}
          {data.company_open && data.post_ok === false && <p className="text-xs text-warning">Waiting: {data.company} is open only on PCs where posting isn't allowed. Open it on a PC whose connector allows posting{data.queued ? ` (${data.queued} waiting now)` : ''}.</p>}
          {!data.company_open && <p className="text-xs text-warning">Waiting: open {data.company ?? 'the company'} in Tally (on the server or the PC of the person who works on it). Anything posted meanwhile waits and goes in once it is open{data.queued ? ` (${data.queued} waiting now)` : ''}.</p>}
          {(data.copies ?? 0) > 1 && (
            <p className="rounded-md border border-danger/30 bg-danger/5 px-2 py-1.5 text-xs text-danger">
              Two copies of the connector are running on the Tally PC (an older, read-only one was left running). Restart that PC, or run
              install.cmd from the latest download (Connect › Tally): it stops the old copy.
            </p>
          )}
          {data.writes !== true && (
            <p className="flex items-start gap-1.5 rounded-md border border-warning/30 bg-warning/5 px-2 py-1.5 text-xs">
              <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                {data.writes === false ? 'The connector on the Tally PC is read only.' : `The connector (version ${data.connector_version ?? '?'}) may be read only.`}{' '}
                To post from here, run install.cmd again on that PC (download it again from Connect › Tally), press Enter to keep the key, and answer Y to
                "Allow posting into Tally". Or download the import file and import it in Tally yourself. Try the first {noun} on a copy of the company.
              </span>
            </p>
          )}
        </CardContent>
      </Card>
      {settings && <TallySettings orgId={orgId} canEdit={canPost} sales={sales} settle={settle} onSaved={() => qc.invalidateQueries({ queryKey: key })} />}
      {err && <div className="rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{err}</div>}
      {msg && <div className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm">{msg}</div>}

      <div className="flex flex-wrap items-center gap-2">
        <span className="text-sm">{chosen.length} chosen · {money(total)} · {data.ready} ready · {data.posted} in Tally</span>
        <span className="ml-auto" />
        {canPrepare && <Button size="sm" variant="outline" disabled={!chosen.length || file.isPending} onClick={() => file.mutate()}><Download className="h-3.5 w-3.5" /> Import file</Button>}
        {canPost && <Button size="sm" variant="outline" disabled={!chosen.length || imported.isPending} onClick={() => imported.mutate()}>Mark as imported</Button>}
        {canPost && (confirm ? (
          <span className="flex items-center gap-1 text-xs">Post {chosen.length} into <b>{data.company}</b>?
            <Button size="sm" variant="outline" onClick={() => setConfirm(false)}>Cancel</Button>
            <Button size="sm" disabled={post.isPending} onClick={() => post.mutate()}>Yes, post</Button></span>
        ) : <Button size="sm" disabled={!chosen.length || !data.online || data.writes === false} onClick={() => setConfirm(true)}><Send className="h-3.5 w-3.5" /> Post to Tally</Button>)}
      </div>
      <p className="text-xs text-muted-foreground">Import file: in TallyPrime, Import › Transactions (Tally.ERP 9: Gateway › Import Data › Vouchers), pick the file, then press Mark as imported here.</p>

      <Card>
        <CardHeader><CardTitle>{settle || pay ? 'Vouchers' : sales ? 'Invoices and credit notes' : 'Bills'}</CardTitle></CardHeader>
        <CardContent className="divide-y divide-border p-0">
          {data.items.map((i) => (
            <div key={i.id} className="px-4 py-2 text-sm">
              <div className="flex items-center gap-2">
                <input type="checkbox" disabled={!!i.problem || !!i.posted || !!i.waiting} checked={sel.has(i.id)} onChange={() => toggle(i.id)} />
                <button className="cursor-pointer text-left hover:underline" onClick={() => setOpen(open === i.id ? null : i.id)}>{i.label}</button>
                {i.voucher_type && <span className="text-xs text-muted-foreground">{i.voucher_type}</span>}
                <span className="ml-auto tabular-nums">{money(i.amount)}</span>
                {i.posted ? <Badge tone="high"><CheckCircle2 className="mr-1 h-3 w-3" />{i.posted.status === 'posting' ? 'sent, no answer yet' : `in ${i.posted.where}${i.posted.how === 'file' ? ' (file)' : ''}`}</Badge>
                  : i.waiting ? <Badge tone="medium">waiting for the connector</Badge>
                    : i.problem ? <Badge tone="low">needs fixing</Badge> : <Badge tone="info">ready</Badge>}
              </div>
              {i.problem && <div className="ml-6 text-xs text-danger">{i.problem}</div>}
              {!i.posted && i.last_error && <div className="ml-6 text-xs text-danger">Last try: {i.last_error}</div>}
              {i.notes.map((n) => <div key={n} className="ml-6 text-xs text-warning">{n}</div>)}
              {open === i.id && i.entries.length > 0 && (
                <table className="ml-6 mt-1 text-xs">
                  <tbody>
                    {i.entries.map((e, k) => (
                      <tr key={k}>
                        <td className="pr-4">{e.ledger}{e.bill_ref ? ` (${e.bill_type ?? 'New Ref'} ${e.bill_ref})` : ''}</td>
                        <td className="pr-4 text-right tabular-nums">{Number(e.amount) > 0 ? money(e.amount) : ''}</td>
                        <td className="text-right tabular-nums">{Number(e.amount) < 0 ? money(String(-Number(e.amount))) : ''}</td>
                      </tr>
                    ))}
                    <tr className="text-muted-foreground"><td className="pr-4">Dr / Cr</td><td /><td /></tr>
                  </tbody>
                </table>
              )}
            </div>
          ))}
          {!data.items.length && <p className="p-4 text-sm text-muted-foreground">Approve {noun} first.</p>}
        </CardContent>
      </Card>
    </div>
  )
}

function TallySettings({ orgId, canEdit, onSaved, sales, settle }: { orgId: number; canEdit: boolean; onSaved: () => void; sales?: boolean; settle?: boolean }) {
  const { data } = useQuery<any>({ queryKey: ['tally-settings', orgId], queryFn: () => api(`/api/orgs/${orgId}/tally/settings`) })
  const [f, setF] = useState<any>(null)
  const [msg, setMsg] = useState('')
  useEffect(() => { if (data) setF({ purchase_type: data.purchase_type, payment_type: data.payment_type, sales_type: data.sales_type, credit_type: data.credit_type, receipt_type: data.receipt_type, contra_type: data.contra_type, journal_type: data.journal_type, ledgers: { ...data.ledgers } }) }, [data])
  const save = useMutation({
    mutationFn: () => api(`/api/orgs/${orgId}/tally/settings`, { method: 'PUT', body: f }),
    onSuccess: () => { setMsg('Saved.'); onSaved() },
    onError: (e: Error) => setMsg(e.message),
  })
  if (!data || !f) return null
  return (
    <Card>
      <CardHeader><CardTitle>Posting settings for this company</CardTitle></CardHeader>
      <CardContent className="space-y-3 text-sm">
        <div className="grid gap-3 md:grid-cols-2">
          {settle ? <>
          {([['receipt_type', 'Voucher type for receipts'], ['contra_type', 'Voucher type for transfers to the bank'], ['payment_type', 'Voucher type for bills paid from the settlement'], ['journal_type', 'Voucher type for TDS / TCS']] as const).map(([k, l]) => (
            <div key={k}><Label>{l}</Label><Input value={f[k] ?? ''} disabled={!canEdit} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></div>))}
          <p className="text-xs text-muted-foreground md:col-span-2">The settlement, payout bank and TDS / TCS receivable ledgers are picked in Sales › Marketplaces › Rules.</p>
          </> : sales ? <>
          <div><Label>Voucher type for sales invoices</Label>
            <Input value={f.sales_type ?? ''} disabled={!canEdit} onChange={(e) => setF({ ...f, sales_type: e.target.value })} />
            <p className="mt-0.5 text-xs text-muted-foreground">As named in Tally, e.g. Sales.</p></div>
          <div><Label>Voucher type for credit notes</Label>
            <Input value={f.credit_type ?? ''} disabled={!canEdit} onChange={(e) => setF({ ...f, credit_type: e.target.value })} /></div>
          </> : <>
          <div><Label>Voucher type for bills from a supplier</Label>
            <Input value={f.purchase_type ?? ''} disabled={!canEdit} onChange={(e) => setF({ ...f, purchase_type: e.target.value })} />
            <p className="mt-0.5 text-xs text-muted-foreground">As named in Tally, e.g. Purchase, or Journal if purchases are booked as journals.</p></div>
          <div><Label>Voucher type for expenses paid at once</Label>
            <Input value={f.payment_type ?? ''} disabled={!canEdit} onChange={(e) => setF({ ...f, payment_type: e.target.value })} /></div>
          </>}
          {data.roles.filter((r: string) => (settle ? [] : sales ? SALES_ROLES : BILL_ROLES).includes(r)).map((r: string) => (
            <div key={r}><Label>{ROLE[r] ?? r}{data.guessed?.[r] ? ' (guessed by name)' : ''}</Label>
              <Select value={f.ledgers[r] ?? ''} disabled={!canEdit} onChange={(e) => setF({ ...f, ledgers: { ...f.ledgers, [r]: e.target.value || null } })}>
                <option value="">— not used —</option>
                {data.ledger_names.map((n: string) => <option key={n} value={n}>{n}</option>)}
              </Select></div>
          ))}
        </div>
        {canEdit && <div className="flex items-center gap-2"><Button size="sm" disabled={save.isPending} onClick={() => save.mutate()}>Save</Button><span className="text-xs">{msg}</span></div>}
      </CardContent>
    </Card>
  )
}
