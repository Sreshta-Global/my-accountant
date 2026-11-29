import { useQuery } from '@tanstack/react-query'
import { AlertTriangle, FolderOpen, UploadCloud, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { useDropzone } from 'react-dropzone'
import { Link, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { LedgerT, VendorT } from '@/lib/types'
import { cn } from '@/lib/utils'

const EXT = ['.pdf', '.jpg', '.jpeg', '.png', '.tif', '.tiff', '.webp', '.bmp', '.xlsx', '.xlsm', '.csv', '.zip']
const ok = (f: File) => EXT.some((e) => f.name.toLowerCase().endsWith(e)) && !f.name.startsWith('.')
const kb = (n: number) => (n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`)

export function NewBillsPage() {
  const { client, org, can, me } = useAuth()
  const nav = useNavigate()
  const folder = useRef<HTMLInputElement>(null)
  const [files, setFiles] = useState<File[]>([])
  const [skipped, setSkipped] = useState<string[]>([])
  const [name, setName] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const { data: vendors = [] } = useQuery<VendorT[]>({ queryKey: ['vendors', org?.id], queryFn: () => api(`/api/orgs/${org!.id}/vendors`), enabled: !!org })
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

  async function submit() {
    if (!client || !org || !files.length) return
    setErr('')
    setBusy(true)
    try {
      const form = new FormData()
      form.append('org_id', String(org.id))
      form.append('name', name)
      files.forEach((f) => form.append('files', f))
      const b = await api<any>(`/api/clients/${client.id}/bill-batches`, { form })
      nav(`/bills/${b.id}`)
    } catch (e: any) {
      setErr(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="mx-auto max-w-4xl space-y-4">
      <div>
        <h1 className="text-xl font-semibold">New bills batch</h1>
        <p className="text-sm text-muted-foreground">{client?.name} · {org?.name}</p>
      </div>
      {(vendors.length === 0 || ledgers.length === 0) && (
        <div className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            {vendors.length === 0 && <div>No vendor list yet, so bills can't be matched to vendors. <Link to="/bills" className="underline">Upload it on the Bills page</Link>.</div>}
            {ledgers.length === 0 && <div>No chart of accounts yet, so accounts can't be picked. {me?.user.role !== 'member' ? <Link to="/admin" className="underline">Upload it in Admin</Link> : 'Ask a firm admin.'}</div>}
          </div>
        </div>
      )}
      <Card>
        <CardHeader><CardTitle>Bills</CardTitle></CardHeader>
        <CardContent className="space-y-3">
          <div {...getRootProps()} className={cn('flex cursor-pointer flex-col items-center justify-center gap-1 rounded-lg border-2 border-dashed px-4 py-8 text-center',
            isDragActive ? 'border-primary bg-primary/5' : 'border-border hover:border-primary/50')}>
            <input {...getInputProps()} aria-label="Bill files" />
            <UploadCloud className="h-7 w-7 text-muted-foreground" />
            <div className="text-sm font-medium">Drop bills or a whole folder here, or click to pick files</div>
            <div className="text-xs text-muted-foreground">PDF, photos (JPG, PNG), scans, Excel or CSV, or a zip. One file is one bill.</div>
          </div>
          <div className="flex items-center gap-2">
            <input ref={folder} type="file" multiple webkitdirectory="" className="hidden" aria-label="Bills folder"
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
          {skipped.length > 0 && <p className="text-xs text-muted-foreground">Left out (not a bill format): {skipped.slice(0, 8).join(', ')}{skipped.length > 8 ? ` and ${skipped.length - 8} more` : ''}</p>}
          <div className="max-w-sm">
            <Label>Batch name</Label>
            <Input value={name} placeholder={`Bills ${new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })}`} onChange={(e) => setName(e.target.value)} />
          </div>
        </CardContent>
      </Card>
      {err && <p className="text-sm text-danger">{err}</p>}
      <div className="flex justify-end">
        <Button disabled={busy || !files.length || !can('bills:prepare')} onClick={submit}>{busy ? 'Uploading…' : `Read ${files.length || ''} bill${files.length === 1 ? '' : 's'}`}</Button>
      </div>
    </div>
  )
}
