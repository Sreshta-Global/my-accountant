import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowRight, Bold, Check, CircleAlert, ClipboardPaste, Copy, Download, ExternalLink, EyeOff, FileSpreadsheet, FileText, FolderOpen, List, LoaderCircle, Search, Send, ShieldCheck, Table2, Trash2, Upload, X } from 'lucide-react'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { api, download, saveBlob } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { STATUS, dmy, left, type Check as CheckT, type DFile, type DraftT, type Pack } from '@/lib/drafting'
import { cn } from '@/lib/utils'

const TABS = [['files', 'Notice and files'], ['ai', 'Draft with AI'], ['reply', 'Reply']] as const
type Tab = (typeof TABS)[number][0]
/** A resolution or an authorisation for a GST registration, and not a reply to a notice. */
const isPaper = (d: DraftT) => d.kind === 'resolution' || d.kind === 'authority'
const noun = (d: DraftT) => (d.kind === 'resolution' ? 'resolution' : d.kind === 'authority' ? 'letter' : 'reply')
const amount = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 })
const TEXT = 'w-full rounded-md border border-border bg-card px-3 py-2 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20'

const Problem = ({ e }: { e: Error | null | undefined }) => (e ? <p role="alert" className="text-sm text-danger">{e.message}</p> : null)
const Head = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div><h2 className="font-semibold">{title}</h2>{children && <p className="mt-0.5 text-sm text-muted-foreground">{children}</p>}</div>
)
function Tick({ on, disabled, tone = 'primary', label, onChange }: { on: boolean; disabled?: boolean; tone?: 'primary' | 'success'; label: string; onChange: (on: boolean) => void }) {
  return (
    <span className="relative mt-0.5 inline-flex h-4.5 w-4.5 shrink-0">
      <input type="checkbox" aria-label={label} checked={on} disabled={disabled} onChange={(e) => onChange(e.target.checked)}
        className={cn('peer h-4.5 w-4.5 cursor-pointer appearance-none rounded border border-muted-foreground/50 bg-card focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:cursor-default', on && (tone === 'success' ? 'border-success bg-success' : 'border-primary bg-primary'))} />
      {on && <Check className="pointer-events-none absolute inset-0 m-auto h-3.5 w-3.5 text-white" strokeWidth={3} />}
    </span>
  )
}

export function DraftPage() {
  const id = Number(useParams().id)
  const [q, setQ] = useSearchParams()
  const { client, setClientOrg } = useAuth()
  const { data: d, error, refetch } = useQuery<DraftT>({
    queryKey: ['draft', id], queryFn: () => api(`/api/drafting/drafts/${id}`),
    refetchInterval: (x) => (x.state.data?.files.some((f) => f.state === 'reading') ? 1500 : false), refetchOnWindowFocus: false,
  })
  // the client chosen on top follows the draft, when it was opened from a link
  useEffect(() => { if (d && client && d.client_id !== client.id) setClientOrg(d.client_id) /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [d?.client_id])
  if (error) return <Problem e={error} />
  if (!d) return <p className="text-sm text-muted-foreground">Loading…</p>
  const asked = q.get('tab') as Tab | null
  const tab: Tab = asked && TABS.some(([t]) => t === asked) ? asked : d.body ? 'reply' : 'files'
  const go = (t: Tab) => setQ({ tab: t }, { replace: true })
  const l = d.notice && left(d.notice.due_on)
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          {isPaper(d) ? <Link to={d.registration ? `/gst/registration/${d.registration}?tab=papers` : '/gst/registration'} className="text-sm text-muted-foreground hover:text-foreground">Back to the GST registration</Link>
            : <Link to="/drafting/notices" className="text-sm text-muted-foreground hover:text-foreground">Notice replies</Link>}
          <h1 className="text-xl font-semibold">{d.title}</h1>
          <p className="text-sm text-muted-foreground">{isPaper(d) ? 'Once approved here, it is ready to send for signature from the registration.' : d.notice ? <>Reply due {dmy(d.notice.due_on)}{d.notice.status === 'open_reply_pending' && <>, <span className={l!.soon ? 'text-danger' : ''}>{l!.text}</span></>}</> : 'This notice is not in Work Tracker any more. The draft stays here.'}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone={STATUS[d.status].tone}>{STATUS[d.status].label}</Badge>
          {tab === 'reply' ? <ReplyActions d={d} reload={refetch} /> : d.notice?.url && <a href={d.notice.url} target="_blank" rel="noopener noreferrer"><Button variant="outline">Open in Work Tracker <ExternalLink className="h-4 w-4" /></Button></a>}
        </div>
      </div>
      <nav aria-label="Parts of this draft" className="flex gap-1 overflow-x-auto border-b border-border">
        {TABS.map(([t, label]) => (
          <button key={t} type="button" aria-current={tab === t ? 'page' : undefined} onClick={() => go(t)}
            className={cn('-mb-px cursor-pointer whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', tab === t ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{isPaper(d) ? { files: 'Facts and files', ai: label, reply: d.kind === 'resolution' ? 'Resolution' : 'Letter' }[t] : label}</button>
        ))}
      </nav>
      {tab === 'files' && <Files d={d} reload={refetch} next={() => go('ai')} />}
      {tab === 'ai' && (d.can_edit ? <WithAI d={d} done={async () => { await refetch(); go('reply') }} />
        : <Card><CardContent className="p-6 text-sm">{d.status === 'approved' ? `This ${noun(d)} is approved, so nothing more goes to an AI.` : 'You can read this draft, but not change it.'}</CardContent></Card>)}
      {tab === 'reply' && <Reply key={`${d.id}-${d.status}`} d={d} toAI={() => go('ai')} />}
    </div>
  )
}

// ---- 1. notice and files ---------------------------------------------------------------------------------------------
function Files({ d, reload, next }: { d: DraftT; reload: () => Promise<unknown>; next: () => void }) {
  const n = d.notice
  const [facts, setFacts] = useState(d.facts)
  const [pick, setPick] = useState(false)
  const input = useRef<HTMLInputElement>(null)
  const act = useMutation({ mutationFn: async (f: () => Promise<unknown>) => { await f(); await reload() } })
  const save = useMutation({ mutationFn: async () => { if (facts !== d.facts) { await api(`/api/drafting/drafts/${d.id}`, { method: 'PUT', body: { facts } }); await reload() } } })
  const upload = (fs: FileList | null) => {
    if (!fs?.length) return
    const form = new FormData()
    for (const f of fs) form.append('uploads', f)
    act.mutate(() => api(`/api/drafting/drafts/${d.id}/upload`, { form }))
  }
  const rows: [string, ReactNode][] = n ? [['Notice', n.name], ['Notice number', n.number], ['Date of notice', dmy(n.dated)], ['Reply due', dmy(n.due_on)], ['Issued by', n.authority],
    ...(n.period ? [['Period', n.period] as [string, ReactNode]] : []), ...(n.amount !== null ? [['Amount', amount.format(n.amount)] as [string, ReactNode]] : []), ['Handled by', n.handler ?? 'Nobody yet']] : []
  return (
    <>
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <Card><CardContent className="space-y-4 p-5">
          {n && <>
            <Head title="From Work Tracker">Brought in by itself. Change these in Work Tracker.</Head>
            <dl className="divide-y divide-border text-sm">{rows.map(([k, v]) => <div key={k} className="grid grid-cols-[8rem_1fr] gap-3 py-2.5"><dt className="text-muted-foreground">{k}</dt><dd className="min-w-0 break-words font-medium">{v}</dd></div>)}</dl>
          </>}
          <div>
            <label htmlFor="facts" className="mb-1.5 block text-sm font-medium">Facts the AI should know</label>
            <textarea id="facts" rows={isPaper(d) ? 14 : 4} className={TEXT} value={facts} readOnly={!d.can_edit} maxLength={20000} onChange={(e) => setFacts(e.target.value)} onBlur={() => save.mutate()}
              placeholder="What happened, in plain words. Names and numbers are hidden from the AI here too." />
            <Problem e={save.error} />
          </div>
        </CardContent></Card>
        <Card><CardContent className="space-y-3 p-5">
          <Head title="Files for the AI">Tick only what the {noun(d)} needs. The AI gets their words, never the files.</Head>
          <ul className="divide-y divide-border">{d.files.map((f) => <FileRow key={f.source} f={f} edit={d.can_edit} busy={act.isPending}
            onPick={(on) => act.mutate(() => api(`/api/drafting/drafts/${d.id}/pick`, { body: { source: f.source, on } }))}
            onRemove={() => act.mutate(() => api(`/api/drafting/drafts/${d.id}/files/${f.id}`, { method: 'DELETE' }))} />)}</ul>
          {!d.files.length && <p className="text-sm text-muted-foreground">{isPaper(d) ? 'None needed. The details of the registration are given to the AI, with the private ones hidden.' : 'No files yet. Attach the notice in Work Tracker, or upload it here.'}</p>}
          <Problem e={act.error} />
          {d.can_edit && (
            <div className="flex gap-2 pt-1">
              <Button variant="outline" onClick={() => setPick(true)}><FolderOpen className="h-4 w-4" /> Client's files</Button>
              <Button variant="outline" disabled={act.isPending} onClick={() => input.current?.click()}><Upload className="h-4 w-4" /> Upload</Button>
              <input ref={input} type="file" multiple hidden accept=".pdf,.jpg,.jpeg,.png,.xlsx,.csv,.docx,.txt" onChange={(e) => { upload(e.target.files); e.target.value = '' }} />
            </div>
          )}
        </CardContent></Card>
      </div>
      {d.can_edit && <div className="flex justify-end"><Button disabled={save.isPending} onClick={async () => { await save.mutateAsync(); next() }}>Next: draft with AI <ArrowRight className="h-4 w-4" /></Button></div>}
      {pick && <PickClientFile d={d} close={() => setPick(false)} add={(id) => act.mutate(() => api(`/api/drafting/drafts/${d.id}/pick`, { body: { source: `client:${id}`, on: true } }))} />}
    </>
  )
}

function FileRow({ f, edit, busy, onPick, onRemove }: { f: DFile; edit: boolean; busy: boolean; onPick: (on: boolean) => void; onRemove: () => void }) {
  const Icon = /\.(xlsx|csv)$/i.test(f.name) ? FileSpreadsheet : FileText
  return (
    <li className="flex items-start gap-3 py-3 text-sm">
      <Tick on={f.picked} disabled={!edit || busy} label={f.name} onChange={onPick} />
      <Icon className="mt-0.5 h-4.5 w-4.5 shrink-0 text-muted-foreground" />
      <div className="min-w-0 flex-1">
        <span className="block break-words font-medium">{f.name}</span>
        <span className="text-xs text-muted-foreground">{f.from}</span>
        {f.picked && f.state === 'reading' && <span className="flex items-center gap-1.5 text-xs text-primary"><LoaderCircle className="h-3 w-3 animate-spin" /> Reading it</span>}
        {f.picked && f.scanned && <span className="block text-xs text-[oklch(0.45_0.1_70)]">A scan. Look closely at its clean copy.</span>}
        {f.picked && f.warning && <span className={cn('block text-xs', f.state === 'failed' ? 'text-danger' : 'text-[oklch(0.45_0.1_70)]')}>{f.warning}</span>}
      </div>
      {edit && f.removable && <button type="button" aria-label={`Take ${f.name} off this draft`} disabled={busy} onClick={onRemove} className="cursor-pointer p-1 text-muted-foreground hover:text-danger"><Trash2 className="h-4 w-4" /></button>}
    </li>
  )
}

function Dialog({ title, close, children }: { title: string; close: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} onClose={close} aria-label={title} className="m-auto w-[min(36rem,calc(100vw-2rem))] rounded-lg border border-border bg-card p-0 text-foreground shadow-xl backdrop:bg-foreground/30">
      <div className="flex items-center justify-between border-b border-border px-5 py-3"><h2 className="font-semibold">{title}</h2><button type="button" aria-label="Close" onClick={() => ref.current?.close()} className="cursor-pointer p-1 text-muted-foreground hover:text-foreground"><X className="h-4 w-4" /></button></div>
      <div className="p-5">{children}</div>
    </dialog>
  )
}

function PickClientFile({ d, close, add }: { d: DraftT; close: () => void; add: (id: number) => void }) {
  const [q, setQ] = useState('')
  const { data, error } = useQuery<{ id: number; filename: string; where: string; at: string }[]>({ queryKey: ['draft-client-files', d.id, q], queryFn: () => api(`/api/drafting/drafts/${d.id}/client-files?q=${encodeURIComponent(q)}`), placeholderData: (x) => x })
  const have = new Set(d.files.filter((f) => f.picked).map((f) => f.source))
  return (
    <Dialog title="Client's files" close={close}>
      <div className="relative"><Search className="absolute left-3 top-2.5 h-4 w-4 text-muted-foreground" /><Input type="search" aria-label="Search by file name" placeholder="Search by file name" className="pl-9" value={q} onChange={(e) => setQ(e.target.value)} /></div>
      <Problem e={error} />
      <ul className="mt-3 max-h-80 divide-y divide-border overflow-y-auto text-sm">
        {data?.map((f) => (
          <li key={f.id} className="flex items-center gap-3 py-2.5"><span className="min-w-0 flex-1"><span className="block break-words font-medium">{f.filename}</span><span className="text-xs text-muted-foreground">{f.where}, {dmy(f.at)}</span></span>
            {have.has(`client:${f.id}`) ? <span className="flex items-center gap-1 text-xs text-success"><Check className="h-3.5 w-3.5" /> Added</span> : <Button size="sm" variant="outline" onClick={() => add(f.id)}>Add</Button>}</li>
        ))}
      </ul>
      {data && !data.length && <p className="py-4 text-sm text-muted-foreground">{q ? 'No file has that name.' : 'This client has no files here yet.'}</p>}
    </Dialog>
  )
}

// ---- 2. draft with AI ------------------------------------------------------------------------------------------------
const AIS = [['ChatGPT', 'https://chatgpt.com/'], ['Claude', 'https://claude.ai/new'], ['Gemini', 'https://gemini.google.com/app'], ['Copilot', 'https://copilot.microsoft.com/']]
const CODE = /(\[(?:CLIENT|[A-Z]+(?:-[A-Z]+)*-\d+)\])/

function Coded({ text }: { text: string }) {
  return <>{text.split(CODE).map((x, i) => (i % 2 ? <mark key={i} className="rounded bg-primary/12 px-0.5 font-medium text-primary">{x}</mark> : x))}</>
}

function WithAI({ d, done }: { d: DraftT; done: () => Promise<unknown> }) {
  const qc = useQueryClient()
  const key = ['draft-pack', d.id]
  const reading = d.files.some((f) => f.picked && f.state === 'reading')
  const { data: p, error, refetch } = useQuery<Pack>({ queryKey: key, queryFn: () => api(`/api/drafting/drafts/${d.id}/pack`), refetchOnWindowFocus: false, staleTime: 0, gcTime: 0 })
  useEffect(() => { if (!reading) void refetch() }, [reading, refetch])
  const [view, setView] = useState(0) // 0: instructions, then each part
  const [word, setWord] = useState('')
  const [edit, setEdit] = useState<string | null>(null)
  const [copied, setCopied] = useState('')
  const words = useMutation({ mutationFn: async (b: { hide: string[]; show: string[] }) => { await api(`/api/drafting/drafts/${d.id}/words`, { method: 'PUT', body: b }); await refetch(); setWord('') } })
  const clear = useMutation({ mutationFn: async () => { await api(`/api/drafting/drafts/${d.id}/cleared`, { body: { hash: p!.hash } }); qc.setQueryData(key, { ...p!, cleared: true }) }, onError: () => refetch() })
  const own = useMutation({ mutationFn: async (v: string) => { await api(`/api/drafting/drafts/${d.id}`, { method: 'PUT', body: { instructions: v === p!.ready_made ? '' : v } }); await refetch(); setEdit(null) } })
  const answer = useMutation({ mutationFn: async (b: { html: string; text: string; replace: boolean }) => { await api(`/api/drafting/drafts/${d.id}/answer`, { body: b }); await done() } })

  if (error) return <Problem e={error} />
  if (!p || reading) return <Card><CardContent className="flex items-center gap-2 p-6 text-sm"><LoaderCircle className="h-4 w-4 animate-spin text-primary" /> {reading ? 'Reading the files. A scan can take a minute.' : 'Making the clean copy'}</CardContent></Card>
  const all = `${p.instructions}\n\n${p.papers}`
  const views = ['Instructions', ...p.parts.map((x) => x.title)]
  const now = Math.min(view, views.length - 1)
  const part = now ? p.parts[now - 1] : null
  const copy = async (text: string, what: string) => {
    try { await navigator.clipboard.writeText(text); setCopied(what) } catch { setCopied('failed') }
  }
  const paste = (html: string, text: string) => {
    if (!html && !text.trim()) return
    if (d.body && !window.confirm(`This takes the place of the ${noun(d)} you have now. Go on?`)) return
    answer.mutate({ html, text, replace: true })
  }
  return (
    <div className="grid items-start gap-4 lg:grid-cols-2">
      <Card><CardContent className="space-y-4 p-5">
        <Head title="1. Check the clean copy">This is all the AI will get. Private details are now codes, and come back in the draft.</Head>
        <div className="flex flex-wrap gap-1.5">{views.map((v, i) => <button key={i} type="button" aria-pressed={now === i} onClick={() => setView(i)} className={cn('cursor-pointer rounded-full border px-2.5 py-1 text-xs', now === i ? 'border-primary bg-primary/10 font-medium text-primary' : 'border-border text-muted-foreground hover:text-foreground')}>{v}</button>)}</div>
        {part?.scanned && <p className="flex gap-2 text-sm text-[oklch(0.45_0.1_70)]"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0" /> This was a scan. Names can be misread, so read it closely.</p>}
        {edit !== null && !now ? (
          <div className="space-y-2">
            <textarea aria-label="Instructions" rows={16} className={TEXT} value={edit} maxLength={20000} onChange={(e) => setEdit(e.target.value)} />
            <div className="flex gap-2"><Button size="sm" disabled={own.isPending} onClick={() => own.mutate(edit)}>Save</Button><Button size="sm" variant="ghost" onClick={() => setEdit(null)}>Cancel</Button>{p.own !== null && <Button size="sm" variant="ghost" onClick={() => own.mutate('')}>Use the ready-made ones</Button>}</div>
            <Problem e={own.error} />
          </div>
        ) : (
          <div>
            <div tabIndex={0} role="region" aria-label={views[now]} onMouseUp={() => { const s = window.getSelection()?.toString().trim() ?? ''; if (now && s.length > 1 && s.length < 200 && !CODE.test(s)) setWord(s.replace(/\s+/g, ' ')) }}
              className="max-h-96 min-h-48 overflow-auto whitespace-pre-wrap break-words rounded-md border border-border bg-muted/60 p-4 text-sm leading-relaxed"><Coded text={part ? part.text : p.instructions} /></div>
            {!now && <button type="button" className="mt-1.5 cursor-pointer text-sm text-primary hover:underline" onClick={() => setEdit(p.own ?? p.ready_made)}>Change the instructions</button>}
          </div>
        )}
        <form className="flex items-end gap-2" onSubmit={(e) => { e.preventDefault(); if (word.trim()) words.mutate({ hide: [...p.hidden, word.trim()], show: p.shown }) }}>
          <div className="flex-1"><Label>Hide another word</Label><Input value={word} maxLength={200} placeholder="Select it above, or type it" aria-label="Word to hide" onChange={(e) => setWord(e.target.value)} /></div>
          <Button type="submit" variant="outline" disabled={!word.trim() || words.isPending}><EyeOff className="h-4 w-4" /> Hide</Button>
        </form>
        <Problem e={words.error} />
        <details className="text-sm">
          <summary className="cursor-pointer font-medium">{p.codes.length === 1 ? '1 detail is hidden' : `${p.codes.length} details are hidden`}</summary>
          <div className="mt-2 max-h-72 overflow-auto"><table className="w-full"><tbody className="divide-y divide-border">
            {p.codes.map((c) => {
              const mine = c.kind === 'Hidden by you'
              return (
                <tr key={c.code} className="[&>td]:py-2 [&>td]:pr-3 [&>td]:align-top"><td className="whitespace-nowrap text-xs font-medium text-primary">{c.code}</td><td className="break-words">{c.value}</td>
                  <td className="text-right"><button type="button" disabled={words.isPending} className="cursor-pointer whitespace-nowrap text-xs text-muted-foreground hover:text-foreground hover:underline"
                    onClick={() => words.mutate(mine ? { hide: p.hidden.filter((x) => x.toLowerCase() !== c.value.toLowerCase()), show: p.shown } : { hide: p.hidden, show: [...p.shown, c.value] })}>Don't hide</button></td></tr>
              )
            })}
          </tbody></table></div>
          {!!p.shown.length && <p className="mt-2 text-muted-foreground">Not hidden: {p.shown.join(', ')}. <button type="button" className="cursor-pointer text-primary hover:underline" onClick={() => words.mutate({ hide: p.hidden, show: [] })}>Hide them again</button></p>}
        </details>
        <div className="space-y-3 border-t border-border pt-4">
          <label className="flex cursor-pointer items-start gap-2.5 text-sm font-medium"><Tick on={p.cleared} disabled={p.cleared || clear.isPending || edit !== null} label="I have read the clean copy" onChange={() => clear.mutate()} /> I have read the clean copy, and nothing private is left in it</label>
          <Problem e={clear.error} />
          <div className="flex flex-wrap gap-2">
            {p.one ? <Button disabled={!p.cleared} onClick={() => copy(all, 'all')}>{copied === 'all' ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copied === 'all' ? 'Copied' : 'Copy everything'}</Button> : (
              <>
                <Button disabled={!p.cleared} onClick={() => copy(p.instructions, 'ins')}>{copied === 'ins' ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copied === 'ins' ? 'Copied' : 'Copy instructions'}</Button>
                <Button variant="outline" disabled={!p.cleared} onClick={() => saveBlob(new Blob([p.papers], { type: 'text/plain;charset=utf-8' }), 'Papers for the AI.txt')}><Download className="h-4 w-4" /> Download clean papers</Button>
              </>
            )}
          </div>
          {!p.one && <p className="text-sm text-muted-foreground">The papers are too long to paste. Paste the instructions, then attach the downloaded file.</p>}
          {copied === 'failed' && <p role="alert" className="text-sm text-danger">Your browser did not allow copying. Allow the clipboard for this site and press again.</p>}
          {!!p.failed.length && <p className="text-sm text-danger">Not included, because it could not be read: {p.failed.join(', ')}</p>}
        </div>
      </CardContent></Card>

      <div className="space-y-4">
        <Card><CardContent className="space-y-4 p-5">
          <Head title="2. Open your AI">It opens in a new tab with your own login. Paste there and send.</Head>
          <div className="grid gap-2 sm:grid-cols-2">{AIS.map(([name, url]) => <a key={name} href={url} target="_blank" rel="noopener noreferrer" className="flex items-center justify-between rounded-md border border-border px-3.5 py-2.5 text-sm font-medium hover:bg-muted focus-visible:outline-2 focus-visible:outline-primary">Open {name} <ExternalLink className="h-4 w-4 text-muted-foreground" /></a>)}</div>
          <p className="flex gap-2.5 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm text-[oklch(0.38_0.08_70)]"><ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" /> Never give the AI {isPaper(d) ? 'the papers themselves' : "the notice's PDF itself"}. In that AI's settings, turn off the use of your chats for training. Make sure the client has agreed.</p>
        </CardContent></Card>
        <Card><CardContent className="space-y-4 p-5">
          <Head title="3. Bring the draft back">Copy the AI's full answer, then paste it here.</Head>
          <div className="relative rounded-md border border-dashed border-muted-foreground/50 focus-within:border-primary focus-within:bg-primary/5">
            <div className="pointer-events-none absolute inset-0 flex flex-col items-center justify-center gap-1.5 text-sm text-muted-foreground">{answer.isPending ? <><LoaderCircle className="h-5 w-5 animate-spin" /> Putting the details back</> : <><ClipboardPaste className="h-5 w-5" /> Click here and press {/Mac|iPhone|iPad/.test(navigator.userAgent) ? 'Command' : 'Ctrl'} + V</>}</div>
            <textarea aria-label="Paste the AI's answer" value="" disabled={answer.isPending} onChange={() => undefined} onPaste={(e) => { e.preventDefault(); paste(e.clipboardData.getData('text/html'), e.clipboardData.getData('text/plain')) }} className="relative block h-28 w-full resize-none bg-transparent caret-transparent outline-none" />
          </div>
          <Problem e={answer.error} />
        </CardContent></Card>
      </div>
    </div>
  )
}

// ---- 3. the reply ----------------------------------------------------------------------------------------------------
function ReplyActions({ d, reload }: { d: DraftT; reload: () => Promise<unknown> }) {
  const qc = useQueryClient()
  const [back, setBack] = useState(false)
  const [note, setNote] = useState('')
  const act = useMutation({
    mutationFn: async ([what, body]: [string, object?]) => {
      await flush()
      const now = qc.getQueryData<DraftT>(['draft', d.id]) ?? d
      await api(`/api/drafting/drafts/${d.id}/${what}`, { method: 'POST', body: what === 'approve' ? { rev: now.rev } : body })
      setBack(false)
      await reload()
    },
  })
  const get = useMutation({ mutationFn: async (as: 'word' | 'pdf') => { await flush(); await download(`/api/drafting/drafts/${d.id}/${as}`, `${isPaper(d) ? '' : 'Reply to '}${d.title.replace(/[\\/:*?"<>|]+/g, ' ').replace(/[–—]/g, '-')}.${as === 'word' ? 'docx' : 'pdf'}`) } })
  if (!d.body) return null
  const busy = act.isPending || get.isPending
  return (
    <>
      <Button variant="outline" disabled={busy} onClick={() => get.mutate('word')}><Download className="h-4 w-4" /> Word</Button>
      <Button variant="outline" disabled={busy} onClick={() => get.mutate('pdf')}><Download className="h-4 w-4" /> PDF</Button>
      {d.status === 'drafting' && d.can_edit && <Button variant={d.can_approve ? 'outline' : 'default'} disabled={busy} onClick={() => act.mutate(['send'])}>Send to partner</Button>}
      {d.status === 'review' && d.can_approve && <Button variant="outline" disabled={busy} onClick={() => setBack(true)}>Send back</Button>}
      {d.status !== 'approved' && d.can_approve && <Button disabled={busy} onClick={() => act.mutate(['approve'])}>Approve</Button>}
      {d.status === 'approved' && d.can_approve && <Button variant="outline" disabled={busy} onClick={() => act.mutate(['reopen'])}>Change it again</Button>}
      {(act.error || get.error) && !back && <div className="w-full text-right"><Problem e={act.error ?? get.error} /></div>}
      {back && (
        <Dialog title="Send back for changes" close={() => setBack(false)}>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); act.mutate(['back', { note }]) }}>
            <Label>What should be changed?</Label>
            <textarea autoFocus rows={4} aria-label="What should be changed?" className={TEXT} value={note} maxLength={2000} onChange={(e) => setNote(e.target.value)} />
            <Problem e={act.error} />
            <Button type="submit" disabled={!note.trim() || busy}>Send back</Button>
          </form>
        </Dialog>
      )}
    </>
  )
}

/** Saves what was typed last, before the reply is downloaded, sent or approved. Set by the open editor. */
let flush: () => Promise<void> = async () => undefined

type Marks = { highlights?: Map<string, unknown> }
const HL = (window as unknown as { Highlight?: new (...r: Range[]) => unknown }).Highlight

/** Colours citations and gaps over the page, without putting anything into the reply itself. */
function mark(root: HTMLElement, checks: CheckT[], gaps: string[]) {
  const reg = (CSS as unknown as Marks).highlights
  if (!reg || !HL) return
  const nodes: { node: Text; at: number }[] = []
  let all = ''
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT)
  while (w.nextNode()) { nodes.push({ node: w.currentNode as Text, at: all.length }); all += (w.currentNode as Text).data }
  const low = all.replace(/\s/g, ' ').toLowerCase()
  const point = (i: number, end: boolean) => { const n = [...nodes].reverse().find((x) => (end ? x.at < i : x.at <= i))!; return [n.node, i - n.at] as const }
  const ranges = (texts: string[]) => texts.flatMap((t) => {
    const out: Range[] = []
    const want = t.replace(/\s/g, ' ').toLowerCase()
    for (let i = want ? low.indexOf(want) : -1; i >= 0; i = low.indexOf(want, i + want.length)) { const r = new Range(); r.setStart(...point(i, false)); r.setEnd(...point(i + want.length, true)); out.push(r) }
    return out
  })
  const open = checks.filter((c) => !c.checked_by), shut = checks.filter((c) => c.checked_by && !open.some((o) => o.texts.some((t) => c.texts.includes(t))))
  reg.set('reply-open', new HL(...ranges(open.flatMap((c) => c.texts))))
  reg.set('reply-done', new HL(...ranges(shut.flatMap((c) => c.texts))))
  reg.set('reply-gap', new HL(...ranges(gaps)))
}

function Reply({ d, toAI }: { d: DraftT; toAI: () => void }) {
  const qc = useQueryClient()
  const page = useRef<HTMLDivElement>(null)
  const rev = useRef(d.rev)
  const timer = useRef<number | undefined>(undefined)
  const saving = useRef<Promise<void>>(Promise.resolve())
  const dirty = useRef(false)
  const [state, setState] = useState<'saved' | 'typing' | Error>('saved')
  const [write, setWrite] = useState(!!d.body)
  const put = useCallback((x: Partial<DraftT>) => qc.setQueryData<DraftT>(['draft', d.id], (o) => (o ? { ...o, ...x } : o)), [qc, d.id])

  const save = useCallback(() => {
    window.clearTimeout(timer.current)
    saving.current = saving.current.catch(() => undefined).then(async () => {
      if (!dirty.current || !page.current) return
      dirty.current = false
      const html = page.current.innerHTML
      try {
        const r = await api<{ rev: number; checks: CheckT[]; gaps: string[] }>(`/api/drafting/drafts/${d.id}/body`, { method: 'PUT', body: { html, rev: rev.current } })
        rev.current = r.rev
        put({ ...r, body: html })
        if (!dirty.current) setState('saved')
      } catch (e) {
        dirty.current = true
        setState(e as Error)
        throw e
      }
    })
    return saving.current
  }, [d.id, put])
  const typed = () => { dirty.current = true; setState('typing'); window.clearTimeout(timer.current); timer.current = window.setTimeout(() => void save().catch(() => undefined), 1200) }

  // The page is the browser's once it is open: React writes it only here.
  useEffect(() => { if (page.current) { page.current.innerHTML = d.body; document.execCommand('defaultParagraphSeparator', false, 'p') } /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [write])
  useEffect(() => { if (page.current) mark(page.current, d.checks, d.gaps) }, [d.checks, d.gaps, write])
  useEffect(() => {
    flush = save
    const ask = (e: BeforeUnloadEvent) => { if (dirty.current) e.preventDefault() }
    window.addEventListener('beforeunload', ask)
    return () => { flush = async () => undefined; window.removeEventListener('beforeunload', ask); void save().catch(() => undefined) }
  }, [save])

  const check = useMutation({ mutationFn: async ([key, on]: [string, boolean]) => { await save(); put(await api(`/api/drafting/drafts/${d.id}/check`, { body: { key, on } })) } })
  if (!write) {
    return (
      <Card><CardContent className="space-y-3 p-6 text-sm"><p className="font-medium">There is no {noun(d)} yet</p><p className="text-muted-foreground">Bring one back from your AI, or write it yourself here.</p>
        {d.can_edit && <div className="flex gap-2"><Button onClick={toAI}>Draft with AI</Button><Button variant="outline" onClick={() => setWrite(true)}>Write it myself</Button></div>}</CardContent></Card>
    )
  }
  const cmd = (name: string, value?: string) => { page.current?.focus(); document.execCommand(name, false, value); typed() }
  const row = '<tr><td><br></td><td><br></td><td><br></td></tr>'
  const done = d.checks.filter((c) => c.checked_by).length
  return (
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_19rem]">
      <div className="min-w-0 space-y-4">
        {d.note && <p className="flex gap-2.5 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0" /><span><b>The partner asks:</b> <span className="whitespace-pre-wrap">{d.note}</span></span></p>}
        {d.status === 'review' && <p className="text-sm text-muted-foreground">Sent by {d.sent_by} for approval{d.partner ? ` by ${d.partner}` : ''}.</p>}
        {d.status === 'approved' && <p className="flex items-center gap-2 text-sm"><Check className="h-4 w-4 shrink-0 text-success" /> Approved by {d.approved_by}{d.approved_at ? ` on ${dmy(d.approved_at)}` : ''}.{d.notice && ' A PDF is saved on the notice in Work Tracker within a minute.'} {isPaper(d) ? 'Send it for signature from the registration.' : 'File it on the portal yourself.'}</p>}
        <Card>
          {d.can_edit && (
            <div className="flex items-center gap-1 border-b border-border px-3 py-2">
              <Tool label="Bold" onClick={() => cmd('bold')}><Bold className="h-4 w-4" /></Tool><Tool label="List" onClick={() => cmd('insertUnorderedList')}><List className="h-4 w-4" /></Tool>
              <Tool label="Table" onClick={() => cmd('insertHTML', `<table><tbody>${row}${row}</tbody></table><p><br></p>`)}><Table2 className="h-4 w-4" /></Tool>
              <span role="status" className={cn('ml-auto text-xs', state instanceof Error ? 'text-danger' : 'text-muted-foreground')}>{state instanceof Error ? `Not saved. ${state.message}` : state === 'typing' ? 'Saving…' : 'Saved'}</span>
            </div>
          )}
          <div ref={page} contentEditable={d.can_edit} suppressContentEditableWarning role="textbox" aria-multiline="true" aria-label={`The ${noun(d)}`} spellCheck onInput={typed} onBlur={() => void save().catch(() => undefined)}
            onPaste={(e) => { e.preventDefault(); document.execCommand('insertText', false, e.clipboardData.getData('text/plain')) }} className="reply min-h-96 px-6 py-6 outline-none sm:px-10" />
        </Card>
      </div>
      <div className="space-y-4">
        {(!!d.warnings.length || !!d.gaps.length) && d.status !== 'approved' && (
          <Card><CardContent className="space-y-2 p-5 text-sm"><Head title="Look at these" />
            <ul className="space-y-2">{d.gaps.map((g) => <li key={g} className="flex gap-2"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-danger" /> Fill in "{g}"</li>)}{d.warnings.map((w) => <li key={w} className="flex gap-2"><CircleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" /> <span className="min-w-0 break-words">{w}</span></li>)}</ul></CardContent></Card>
        )}
        <Card><CardContent className="space-y-2 p-5">
          <Head title="Check before approval">{d.checks.length ? `${done} of ${d.checks.length} checked. AI can invent these, so look up each one and tick it.` : `No section or judgment is named in the ${noun(d)}.`}</Head>
          <ul className="divide-y divide-border">{d.checks.map((c) => (
            <li key={c.key} className="flex gap-3 py-2.5 text-sm"><Tick tone="success" on={!!c.checked_by} disabled={!d.can_edit || check.isPending} label={c.label} onChange={(on) => check.mutate([c.key, on])} />
              <span className="min-w-0"><span className="block break-words font-medium">{c.label}</span><span className="text-xs text-muted-foreground">{c.checked_by ? `Checked by ${c.checked_by}` : c.kind === 'judgment' ? 'Judgment, to be checked' : c.in_notice ? 'To be checked. It is in the notice.' : 'To be checked'}</span></span></li>
          ))}</ul>
          <Problem e={check.error} />
        </CardContent></Card>
        {!!d.needed.length && <Needed d={d} put={put} />}
        {!!d.points.length && <Card><CardContent className="p-5 text-sm"><details><summary className="cursor-pointer font-semibold">Points the officer raised ({d.points.length})</summary><ol className="mt-2 list-decimal space-y-1.5 pl-5">{d.points.map((x, i) => <li key={i}>{x}</li>)}</ol></details></CardContent></Card>}
      </div>
    </div>
  )
}

const Tool = ({ label, onClick, children }: { label: string; onClick: () => void; children: ReactNode }) => (
  <button type="button" title={label} aria-label={label} onMouseDown={(e) => e.preventDefault()} onClick={onClick} className="cursor-pointer rounded p-2 text-muted-foreground hover:bg-muted hover:text-foreground">{children}</button>
)

function Needed({ d, put }: { d: DraftT; put: (x: Partial<DraftT>) => void }) {
  const [on, setOn] = useState<Set<string>>(() => new Set(d.needed.filter((x) => !x.asked).map((x) => x.title)))
  const [due, setDue] = useState('')
  const ask = useMutation({
    mutationFn: async () => {
      await api(`/api/drafting/drafts/${d.id}/ask`, { body: { titles: [...on], due_on: due || null } })
      put({ needed: d.needed.map((x) => ({ ...x, asked: x.asked || on.has(x.title) })) })
      setOn(new Set())
    },
  })
  return (
    <Card><CardContent className="space-y-2 p-5">
      <Head title="Needed from the client">Listed by the AI. Asked in the client login, seen by their admin only.</Head>
      <ul className="divide-y divide-border">{d.needed.map((x) => (
        <li key={x.title} className="flex gap-3 py-2.5 text-sm"><Tick on={x.asked || on.has(x.title)} disabled={x.asked || !d.can_edit} label={x.title} onChange={(v) => setOn((o) => { const n = new Set(o); if (v) n.add(x.title); else n.delete(x.title); return n })} />
          <span className="min-w-0"><span className="block break-words font-medium">{x.title}</span>{x.asked && <span className="text-xs text-muted-foreground">Asked</span>}</span></li>
      ))}</ul>
      {d.can_edit && on.size > 0 && <div className="space-y-2.5 pt-1"><div><Label>Needed by</Label><Input type="date" aria-label="Needed by" value={due} onChange={(e) => setDue(e.target.value)} /></div><Button variant="outline" disabled={ask.isPending} onClick={() => ask.mutate()}><Send className="h-4 w-4" /> Ask the client</Button></div>}
      <Problem e={ask.error} />
    </CardContent></Card>
  )
}
