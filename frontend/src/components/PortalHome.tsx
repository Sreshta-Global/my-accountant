import { ChevronLeft, ChevronRight, Download, ExternalLink, FileText, Folder, Pause, Play, Trash2, Upload } from 'lucide-react'
import { useQuery } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { api } from '@/lib/api'
import { cn, fmtDate } from '@/lib/utils'

export type PDoc = { id: number; request_id: number | null; category: string | null; title: string; filename: string; size: number; expires_on: string | null; admin_only: boolean; from_client: boolean; created_at: string }
export type PRequest = { id: number; title: string; note: string | null; period: string | null; due_on: string | null; admin_only: boolean; status: 'open' | 'received' | 'accepted'; reply: string | null; overdue: boolean; files: PDoc[] }
export type PBanner = { id: number; title: string; text: string | null; link_url: string | null; has_image: boolean }
export type PHome = { client: { id: number; name: string }; level: 'admin' | 'staff'; banners: PBanner[]; requests: PRequest[]; folder: PDoc[] }

export const ACCEPT = '.pdf,.png,.jpg,.jpeg,.heic,.xlsx,.xls,.docx,.doc,.csv,.txt'
export const monthName = (p: string) => new Date(p + '-01T00:00:00').toLocaleDateString('en-IN', { month: 'long', year: 'numeric' })

export function sizeText(n: number) {
  return n >= 1048576 ? `${(n / 1048576).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`
}

export function Expiry({ on }: { on: string | null }) {
  const [now] = useState(Date.now)
  if (!on) return null
  const days = Math.ceil((new Date(on + 'T23:59:59').getTime() - now) / 86400000)
  if (days <= 0) return <Badge tone="low">Expired {fmtDate(on)}</Badge>
  return <Badge tone={days <= 30 ? 'medium' : 'neutral'}>Valid till {fmtDate(on)}</Badge>
}

export function RequestStatus({ r }: { r: PRequest }) {
  if (r.status === 'accepted') return <Badge tone="high">Done</Badge>
  if (r.status === 'received') return <Badge tone="info">Sent, being checked</Badge>
  return r.overdue ? <Badge tone="low">Overdue</Badge> : <Badge tone="medium">Needed</Badge>
}

/** Pictures need the sign-in, so they are fetched rather than linked. */
export function AuthImage({ path, alt, className }: { path: string; alt: string; className?: string }) {
  const { data } = useQuery<Blob>({ queryKey: ['image', path], queryFn: () => api(path), staleTime: Infinity, retry: false })
  const [url, setUrl] = useState<string>()
  useEffect(() => {
    if (!data) return
    const u = URL.createObjectURL(data)
    setUrl(u)
    return () => URL.revokeObjectURL(u)
  }, [data])
  return url ? <img src={url} alt={alt} className={className} /> : null
}

function Banners({ items, imagePath }: { items: PBanner[]; imagePath: (id: number) => string }) {
  const [i, setI] = useState(0)
  const [paused, setPaused] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches)
  const [hover, setHover] = useState(false)
  const n = items.length
  const at = i % n
  useEffect(() => {
    if (n < 2 || paused || hover) return
    const t = setInterval(() => setI((x) => x + 1), 6000)
    return () => clearInterval(t)
  }, [n, paused, hover])
  const round = 'grid h-8 w-8 cursor-pointer place-items-center rounded-full bg-black/35 text-white hover:bg-black/55 focus-visible:outline-2 focus-visible:outline-white'
  return (
    <section aria-label="Announcements" aria-roledescription="carousel" className="relative overflow-hidden rounded-xl bg-[#2b1463] text-white shadow-sm"
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)} onFocus={() => setHover(true)} onBlur={() => setHover(false)}>
      <div className="flex transition-transform duration-700 ease-out motion-reduce:transition-none" style={{ transform: `translateX(-${at * 100}%)` }}>
        {items.map((b, k) => (
          <div key={b.id} inert={k !== at} className="relative h-48 w-full shrink-0 bg-gradient-to-br from-[#2b1463] via-[#472596] to-[#6d43d6] sm:h-56">
            {b.has_image && <AuthImage path={imagePath(b.id)} alt="" className="absolute inset-0 h-full w-full object-cover" />}
            <div className={cn('absolute inset-0 flex flex-col justify-end p-5 pb-12 sm:p-7 sm:pb-12', b.has_image && 'bg-gradient-to-t from-black/75 via-black/25 to-transparent')}>
              <div className="max-w-2xl text-xl font-semibold leading-tight sm:text-2xl">{b.title}</div>
              {b.text && <p className="mt-1 max-w-2xl text-sm text-white/85">{b.text}</p>}
              {b.link_url && (
                <a href={b.link_url} target="_blank" rel="noopener noreferrer" className="mt-2 inline-flex w-fit items-center gap-1.5 rounded-md bg-white px-3 py-1.5 text-xs font-semibold text-[#2b1463] hover:bg-white/90">
                  Know more <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
          </div>
        ))}
      </div>
      {n > 1 && (
        <div className="absolute bottom-3 right-3 flex items-center gap-2">
          <span className="text-xs text-white/85">{at + 1} of {n}</span>
          <button className={round} aria-label="Previous announcement" onClick={() => setI((at - 1 + n) % n)}><ChevronLeft className="h-4 w-4" /></button>
          <button className={round} aria-label={paused ? 'Play announcements' : 'Pause announcements'} onClick={() => setPaused(!paused)}>{paused ? <Play className="h-3.5 w-3.5" /> : <Pause className="h-3.5 w-3.5" />}</button>
          <button className={round} aria-label="Next announcement" onClick={() => setI((at + 1) % n)}><ChevronRight className="h-4 w-4" /></button>
        </div>
      )}
    </section>
  )
}

type Actions = {
  imagePath: (id: number) => string
  onDownload: (d: PDoc) => void
  /** Left out in "View as client": the firm looks, it doesn't act. */
  onSend?: (r: PRequest, files: File[]) => void
  onRemove?: (d: PDoc) => void
  busy?: number | null
}

/** What a client sees. The firm's "View as client" shows this same component. */
export function PortalHome({ data, ...a }: { data: PHome } & Actions) {
  const todo = data.requests.filter((r) => r.status === 'open')
  const rest = data.requests.filter((r) => r.status !== 'open')
  const cats = [...new Set(data.folder.map((d) => d.category ?? 'Other'))]
  return (
    <div className="space-y-5">
      {data.banners.length > 0 && <Banners items={data.banners} imagePath={a.imagePath} />}

      <Card>
        <CardHeader>
          <CardTitle>Documents we need from you</CardTitle>
          {todo.length > 0 && <Badge tone="medium">{todo.length} to send</Badge>}
        </CardHeader>
        <CardContent className="divide-y divide-border p-0">
          {todo.length === 0 && <p className="p-4 text-sm text-muted-foreground">Nothing is pending from your side.</p>}
          {todo.map((r) => <RequestRow key={r.id} r={r} {...a} />)}
        </CardContent>
      </Card>

      <Card>
        <CardHeader><CardTitle>Company folder</CardTitle></CardHeader>
        <CardContent className="p-0">
          {cats.length === 0 && <p className="p-4 text-sm text-muted-foreground">{data.level === 'admin' ? 'Your certificates and registrations will appear here.' : 'No documents are shared with you here yet.'}</p>}
          {cats.map((c) => (
            <div key={c} className="border-b border-border last:border-0">
              <div className="flex items-center gap-2 bg-muted/50 px-4 py-2 text-xs font-semibold text-muted-foreground"><Folder className="h-3.5 w-3.5" /> {c}</div>
              {data.folder.filter((d) => (d.category ?? 'Other') === c).map((d) => (
                <div key={d.id} className="flex flex-wrap items-center gap-3 px-4 py-2.5 text-sm">
                  <FileText className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <div className="min-w-40 flex-1">
                    <div className="font-medium">{d.title}</div>
                    <div className="break-all text-xs text-muted-foreground">{d.filename} · {sizeText(d.size)}</div>
                  </div>
                  <Expiry on={d.expires_on} />
                  <Button size="sm" variant="outline" onClick={() => a.onDownload(d)}><Download className="h-3.5 w-3.5" /> Download</Button>
                </div>
              ))}
            </div>
          ))}
        </CardContent>
      </Card>

      {rest.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Already sent</CardTitle></CardHeader>
          <CardContent className="divide-y divide-border p-0">{rest.map((r) => <RequestRow key={r.id} r={r} {...a} />)}</CardContent>
        </Card>
      )}
    </div>
  )
}

function RequestRow({ r, onDownload, onSend, onRemove, busy }: { r: PRequest } & Actions) {
  const input = useRef<HTMLInputElement>(null)
  const sending = busy === r.id
  return (
    <div className="space-y-2 px-4 py-3 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <div className="min-w-48 flex-1">
          <div className="font-medium">{r.title}</div>
          <div className="text-xs text-muted-foreground">{[r.period && monthName(r.period), r.due_on && `needed by ${fmtDate(r.due_on)}`].filter(Boolean).join(' · ')}</div>
          {r.note && <p className="mt-1 whitespace-pre-line text-xs">{r.note}</p>}
        </div>
        <RequestStatus r={r} />
        {r.status !== 'accepted' && (
          <>
            <input ref={input} type="file" multiple hidden accept={ACCEPT} onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; if (f.length) onSend?.(r, f) }} />
            <Button size="sm" variant={r.status === 'open' ? 'default' : 'outline'} disabled={!onSend || sending} onClick={() => input.current?.click()}>
              <Upload className="h-3.5 w-3.5" /> {sending ? 'Sending…' : r.files.length ? 'Send more' : 'Send files'}
            </Button>
          </>
        )}
      </div>
      {r.reply && <p className="rounded-md bg-warning/15 px-3 py-2 text-xs">From your accountant: {r.reply}</p>}
      {r.files.map((d) => (
        <div key={d.id} className="flex items-center gap-2 text-xs text-muted-foreground">
          <FileText className="h-3.5 w-3.5 shrink-0" />
          <button className="cursor-pointer break-all text-left text-primary hover:underline" onClick={() => onDownload(d)}>{d.filename}</button>
          <span className="whitespace-nowrap">{sizeText(d.size)} · {fmtDate(d.created_at)}</span>
          {onRemove && r.status !== 'accepted' && (
            <button className="cursor-pointer p-1 hover:text-danger" aria-label={`Remove ${d.filename}`} onClick={() => onRemove(d)}><Trash2 className="h-3.5 w-3.5" /></button>
          )}
        </div>
      ))}
    </div>
  )
}
