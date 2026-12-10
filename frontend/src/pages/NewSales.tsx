import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, FileSpreadsheet, FolderOpen, UploadCloud, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Link, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { api } from '@/lib/api'
import { PayoutUpload } from '@/components/EcoPayouts'
import { EcoUpload } from '@/components/EcoUpload'
import { useAuth } from '@/lib/auth'
import type { CustomerT, LedgerT } from '@/lib/types'
import { cn } from '@/lib/utils'

const EXT = ['.pdf', '.docx', '.doc', '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.webp', '.bmp', '.xlsx', '.xlsm', '.csv', '.zip']
const ok = (f: File) => EXT.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.')
const R1 = ['.xlsx', '.xlsm', '.json']
const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)

export function NewSalesPage() {
  const { client, org, can, me } = useAuth()
  const nav = useNavigate()
  const folder = useRef<HTMLInputElement>(null)
  const [mode, setMode] = useState<'gstr1' | 'files' | 'eco' | 'payout'>('gstr1')
  const [r1, setR1] = useState<File | null>(null)
  const [files, setFiles] = useState<File[]>([])
  const [skipped, setSkipped] = useState<string[]>([])
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const { data: customers = [] } = useQuery<CustomerT[]>({ queryKey: ['customers', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/customers`), enabled: !!org })
  const { data: ledgers = [] } = useQuery<LedgerT[]>({ queryKey: ['ledgers', org?.id], queryFn: () => api(`/api/admin/orgs/${org!.id}/ledger-accounts`), enabled: !!org })

  function add(list: File[]) {
    const good = list.filter(ok)
    setSkipped((s) => [...s, ...list.filter((f) => !ok(f)).map((f) => f.name)])
    setFiles((fs) => {
      const seen = new Set(fs.map((f) => `${f.name}:${f.size}`))
      return [...fs, ...good.filter((f) => !seen.has(`${f.name}:${f.size}`))]
    })
  }
  const { getRootProps, getInputProps, isDragActive } = useDropzone({ multiple: true, onDrop: add })
  const pickR1 = (list: File[]) => {
    const f = list[0]
    if (!f) return
    if (!R1.some((e) => f.name.toLowerCase().endsWith(e))) { setErr('Upload the GSTR-1 as downloaded from the GST portal (JSON or Excel), or the offline tool\'s Excel.'); return }
    setErr('')
    setR1(f)
  }
  const dzR1 = useDropzone({ multiple: false, onDrop: pickR1 })

  async function submit() {
    if (!client || !org || (mode === 'files' ? !files.length : !r1)) return
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      form.append('org_id', String(org.id))
      form.append('name', name)
      form.append('source', mode)
      if (mode === 'gstr1') form.append('files', r1!)
      else files.forEach((f) => form.append('files', f))
      const b = await api<any>(`/api/clients/${client.id}/sales-batches`, { form })
      nav(`/sales/${b.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }
  const today = new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New sales batch</h1>
        <p className="text-sm text-muted-foreground">{client?.name} · {org?.name}</p>
      </div>
      {(customers.length === 0 || ledgers.length === 0) && (
        <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            {customers.length === 0 && <div>No customer list yet, so invoices can't be matched to customers. <Link to="/sales" className="underline">Sync from Zoho on the Sales page</Link>.</div>}
            {ledgers.length === 0 && <div>No chart of accounts yet, so income accounts can't be picked. {me?.user.role !== 'member' ? <Link to="/admin" className="underline">Sync it in Admin</Link> : 'Ask a firm admin.'}</div>}
          </div>
        </div>
      )}
      <div className="inline-flex rounded-md border border-border p-0.5 text-sm" role="tablist">
        {([['gstr1', 'From GSTR-1'], ['files', 'Invoice files'], ['eco', 'Marketplace reports'], ['payout', 'Marketplace payouts']] as const).map(([v, l]) => (
          <button key={v} role="tab" aria-selected={mode === v} onClick={() => { setMode(v); setErr('') }}
            className={cn('cursor-pointer rounded px-3 py-1', mode === v ? 'bg-primary text-primary-foreground' : 'text-muted-foreground hover:text-foreground')}>{l}</button>
        ))}
      </div>
      {mode === 'payout' ? (client && org ? <PayoutUpload clientId={client.id} orgId={org.id} canPrepare={can('sales:prepare')} /> : null) : mode === 'eco' ? (client && org ? <EcoUpload clientId={client.id} orgId={org.id} canPrepare={can('sales:prepare')} /> : null) : mode === 'gstr1' ? (
        <Card>
          <CardHeader><CardTitle>GSTR-1</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div {...dzR1.getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center',
              dzR1.isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
              <input {...dzR1.getInputProps()} aria-label="GSTR-1 file" />
              <FileSpreadsheet className="h-7 w-7 text-muted-foreground" />
              <div className="text-sm font-medium">{r1 ? r1.name : 'Drop the GSTR-1 here, or click to pick it'}</div>
              <div className="text-xs text-muted-foreground">{r1 ? kb(r1.size) : 'The JSON or Excel from the GST portal, or the offline tool\'s Excel.'}</div>
            </div>
            <ul className="list-disc space-y-0.5 pl-5 text-xs text-muted-foreground">
              <li>Each B2B and B2CL invoice becomes a sales invoice: customer matched by GSTIN, income account suggested, then a review like Bills.</li>
              <li>Invoices Zoho already has (same invoice number) are set aside, so nothing is entered twice. You can bring one back.</li>
              <li>B2CS summaries, credit/debit notes and exports are listed but not posted for now.</li>
            </ul>
            <div className="max-w-sm">
              <Label>Batch name</Label>
              <Input value={name} placeholder="GSTR-1 and the period" onChange={(e) => setName(e.target.value)} />
            </div>
          </CardContent>
        </Card>
      ) : (
        <Card>
          <CardHeader><CardTitle>Invoices</CardTitle></CardHeader>
          <CardContent className="space-y-3">
            <div {...getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center',
              isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
              <input {...getInputProps()} aria-label="Invoice files" />
              <UploadCloud className="h-7 w-7 text-muted-foreground" />
              <div className="text-sm font-medium">Drop invoices or a whole folder here, or click to pick files</div>
              <div className="text-xs text-muted-foreground">PDF, Word (.docx), photos (JPG, PNG), scans, Excel or CSV, or a zip. One file is one invoice.</div>
            </div>
            <div className="flex items-center gap-2">
              <input ref={folder} type="file" multiple webkitdirectory="" className="hidden" aria-label="Invoices folder"
                onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = '' }} />
              <Button variant="outline" size="sm" onClick={() => folder.current?.click()}><FolderOpen className="h-4 w-4" /> Choose a folder</Button>
              {files.length > 0 && <span className="text-sm text-muted-foreground">{files.length} file{files.length > 1 ? 's' : ''} ready</span>}
              {files.length > 0 && <button className="ml-auto cursor-pointer text-xs text-muted-foreground hover:underline" onClick={() => { setFiles([]); setSkipped([]) }}>Clear</button>}
            </div>
            {files.length > 0 && (
              <div className="max-h-64 overflow-y-auto rounded-md border border-border">
                {files.map((f, i) => (
                  <div key={`${f.name}-${i}`} className="flex items-center gap-2 border-b border-border px-3 py-1.5 text-sm last:border-0">
                    <span className="min-w-0 flex-1 truncate">{f.webkitRelativePath || f.name}</span>
                    <span className="text-xs text-muted-foreground tabular-nums">{kb(f.size)}</span>
                    <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label={`Remove ${f.name}`} onClick={() => setFiles(files.filter((_, j) => j !== i))}><X className="h-3.5 w-3.5" /></button>
                  </div>
                ))}
              </div>
            )}
            {skipped.length > 0 && <p className="text-xs text-muted-foreground">Left out (not an invoice format): {skipped.slice(0, 8).join(', ')}{skipped.length > 8 ? ` and ${skipped.length - 8} more` : ''}</p>}
            <p className="text-xs text-muted-foreground">The files stay in the app for review; they are not attached in Zoho.</p>
            <div className="max-w-sm">
              <Label>Batch name</Label>
              <Input value={name} placeholder={`Sales ${today}`} onChange={(e) => setName(e.target.value)} />
            </div>
          </CardContent>
        </Card>
      )}
      {mode !== 'eco' && mode !== 'payout' && err && <p className="text-sm text-danger">{err}</p>}
      {mode !== 'eco' && mode !== 'payout' && <div className="flex justify-end">
        {mode === 'gstr1'
          ? <Button disabled={busy || !r1 || !can('sales:prepare')} onClick={submit}>{busy ? 'Uploading…' : 'Read the GSTR-1'}</Button>
          : <Button disabled={busy || !files.length || !can('sales:prepare')} onClick={submit}>{busy ? 'Uploading…' : `Read ${files.length || ''} invoice${files.length === 1 ? '' : 's'}`}</Button>}
      </div>}
    </div>
  )
}
