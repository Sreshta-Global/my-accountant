import { useMutation, useQuery } from '@tanstack/react-query'
import { Check, Copy, Download, Plus, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Question, Side, Year, YearMeeting } from '@/lib/rocYear'
import { Dialog } from '../Registrations'
import { OfflineExcel } from './OfflineExcel'
import { Empty, Head, Refused, Said } from '../payroll/shared'
import { AREA, AddPaper, Field, Papers, Remove, Table, Tabs, WHEN, YEAR_GONE, useFresh, useSave, useSuper } from './shared'
import { Box, Checks, Docs, Grid, Say } from './yearParts'

const TABS = [['steps', 'Steps'], ['information', 'Information'], ['board', 'Board meetings'], ['agm', 'AGM'], ['report', "Board's Report"], ['documents', 'Documents'], ['filing', 'Filing']] as const
type Tab = (typeof TABS)[number][0]
type P = { d: Year; cid: number; base: string }

export function RocYearPage() {
  const { client } = useAuth()
  const [q, setQ] = useSearchParams()
  const now = new Date(), first = now.getFullYear() - (now.getMonth() < 3 ? 2 : 1)
  const fy = q.get('fy') ?? `${first}-${String((first + 1) % 100).padStart(2, '0')}`
  const cid = client?.id ?? 0, base = `/api/roc/clients/${cid}/years/${fy}`
  const { data: d, error } = useQuery<Year>({ queryKey: ['roc-year', cid, fy], queryFn: () => api(base), enabled: !!client })
  const get = useSave()
  if (!client) return <Empty title="No client yet">Add the client first, under Clients.</Empty>
  const tab = TABS.find(([k]) => k === q.get('tab'))?.[0] ?? 'steps'
  const go = (t: string) => setQ({ fy, tab: t }, { replace: true })
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Annual filing" about={`${client.name}${d ? (d.small ? ', a small company' : ', not a small company') : ''}`}>
        {d && <Select className="w-40" aria-label="Financial year" value={fy} onChange={(e) => setQ({ fy: e.target.value, tab }, { replace: true })}>{d.years.map((y) => <option key={y} value={y}>FY {y}</option>)}</Select>}
        {d && (d.delete.any || d.delete.done) && <Remove of={d.delete} what={`the annual filing of FY ${fy}`} url={base} info={YEAR_GONE} after={() => go('steps')} />}
        {d && <Button disabled={get.isPending} onClick={() => get.mutate({ url: `${base}/papers.zip`, name: `Annual filing ${fy} ${client.name}.zip` })}><Download className="h-4 w-4" /> {get.isPending ? 'Making…' : 'All documents'}</Button>}
      </Head>
      <Refused e={(error ?? get.error) as Error | null} />
      {error && <p className="text-sm"><Link className="text-primary hover:underline" to="/roc/compliances">Choose a company under Compliances</Link></p>}
      {d && <div key={`${cid} ${fy}`} className="space-y-5">
        <Tabs label="Parts of the annual filing" tabs={TABS} at={tab} go={go} />
        {d.filed && tab !== 'filing' && <Said text="A form of this year is marked as filed, so the figures, answers and report stay as they are." />}
        {tab === 'steps' && <Steps d={d} go={go} />}
        {tab === 'information' && <Information d={d} cid={cid} base={base} />}
        {tab === 'board' && <Meetings d={d} cid={cid} base={base} board />}
        {tab === 'agm' && <Meetings d={d} cid={cid} base={base} />}
        {tab === 'report' && <Report d={d} cid={cid} base={base} />}
        {tab === 'documents' && <Documents d={d} cid={cid} base={base} />}
        {tab === 'filing' && <Filing d={d} cid={cid} base={base} />}
      </div>}
    </div>
  )
}

function Steps({ d, go }: { d: Year; go: (t: Tab) => void }) {
  const nav = useNavigate()
  return <>
    <Card><CardContent className="divide-y divide-border p-0">{d.steps.map((s, i) => (
      <div key={s.text} className="flex items-center gap-3 px-4 py-3"><span className={`grid h-7 w-7 shrink-0 place-items-center rounded-full text-xs font-semibold ${s.done ? 'bg-success/15 text-success' : s.late ? 'bg-danger/12 text-danger' : 'bg-muted text-muted-foreground'}`}>{s.done ? <Check aria-label="Done" className="h-4 w-4" /> : i + 1}</span>
        <div className="min-w-0 flex-1 text-sm"><p className="font-medium">{s.text}</p><p className="text-xs text-muted-foreground">{[s.note, s.by && !s.done && `By ${dmy(s.by)}`].filter(Boolean).join('. ')}{s.late && <span className="text-danger"> The last date is over.</span>}</p></div>
        <Button size="sm" variant="outline" onClick={() => (s.tab === 'record' ? nav('/roc/record?tab=auditor') : go(s.tab as Tab))}>Open</Button></div>))}</CardContent></Card>
    {d.checks.length > 0 && <Box title={`To check for FY ${d.fy}`}><Checks rows={d.checks} /></Box>}
  </>
}

// ---- figures and questions ---------------------------------------------------------------------------------------------------
const ROWS: [keyof Side | string, string, boolean?][] = [['revenue', 'Revenue from operations'], ['other_income', 'Other income'], ['expenses', 'Expenses, without those below'], ['depreciation', 'Depreciation'], ['finance', 'Finance costs'], ['exceptional', 'Exceptional items. An expense is positive'], ['pbt', 'Profit before tax', true], ['current_tax', 'Current tax, with earlier years'], ['deferred_tax', 'Deferred tax. A credit is negative'], ['pat', 'Profit after tax', true], ['reserves', 'Reserves and surplus on 31 March']]
const KEYS = ROWS.filter((r) => !r[2]).map((r) => r[0]) as (keyof Side)[]
const NEXT = (fy: string, n: number) => `${Number(fy.slice(0, 4)) + n}-${String((Number(fy.slice(0, 4)) + n + 1) % 100).padStart(2, '0')}`

function Information({ d, base }: P) {
  const fresh = useFresh()
  const [typing, setTyping] = useState(false)
  const take = useMutation({ mutationFn: (set: number) => api(`${base}/figures/take`, { body: { set } }), onSuccess: fresh })
  const can = d.can.prepare && !d.filed, f = d.figures
  return <div className="space-y-5">
    <Box tight title="Accounts of the year" side={can && <div className="flex flex-wrap gap-2">{d.books.map((b) => <Button key={b.id} size="sm" variant={f ? 'outline' : 'default'} disabled={take.isPending} onClick={() => take.mutate(b.id)}>{f?.source !== 'typed' && f ? 'Take again' : 'Take'} from Financial statements{b.status === 'final' ? '' : ' (draft)'}</Button>)}<Button size="sm" variant="outline" onClick={() => setTyping(true)}>{f ? 'Change by typing' : 'Type the figures'}</Button></div>}>
      <Refused e={take.error as Error | null} />
      {f ? <><table className="w-full text-sm"><thead><tr className="border-b border-border text-right text-xs text-muted-foreground [&>th]:px-4 [&>th]:py-2 [&>th]:font-medium"><th className="text-left">Rs.</th><th>{d.fy}</th><th>{NEXT(d.fy, -1)}</th></tr></thead><tbody className="divide-y divide-border">{ROWS.map(([k, l, sum]) => <tr key={k} className={`[&>td]:px-4 [&>td]:py-2 ${sum ? 'font-semibold' : ''}`}><td>{l.split('. ')[0]}</td>{(['cur', 'pri'] as const).map((w) => <td key={w} className="text-right tabular-nums">{inr(f.sums[w][k])}</td>)}</tr>)}</tbody></table>
        <p className="px-4 py-3 text-xs text-muted-foreground">{f.source === 'typed' ? 'Typed' : f.source === 'draft' ? 'Taken from a draft in Financial statements' : 'Taken from the final Financial statements'} by {f.by} on {dmy(f.at)}.{f.lines > 0 && ` ${f.lines} lines of the balance sheet and profit and loss are ready for AOC-4.`}</p></>
        : <p className="p-4 text-sm text-muted-foreground">{d.books.length ? 'Take the figures from Financial statements, or type them.' : d.sees_books ? 'There are no financial statements of this year in the app. Type the figures of the signed accounts.' : 'You can’t open the financial statements of this company, so type the figures.'}</p>}
    </Box>
    <Questions d={d} base={base} can={can} />
    {typing && <Typing d={d} base={base} close={() => setTyping(false)} />}
  </div>
}

function Typing({ d, base, close }: { d: Year; base: string; close: () => void }) {
  const fresh = useFresh()
  const [f, setF] = useState<Record<'cur' | 'pri', Record<string, string>>>(() => ({ cur: Object.fromEntries(KEYS.map((k) => [k, d.figures?.cur[k] ?? ''])), pri: Object.fromEntries(KEYS.map((k) => [k, d.figures?.pri[k] ?? ''])) }))
  const num = (v: string) => Number(v.replace(/,/g, '')) || 0
  const sum = (x: Record<string, string>, tax: boolean) => num(x.revenue) + num(x.other_income) - num(x.expenses) - num(x.depreciation) - num(x.finance) - num(x.exceptional) - (tax ? num(x.current_tax) + num(x.deferred_tax) : 0)
  const save = useMutation({ mutationFn: () => api(`${base}/figures`, { method: 'PUT', body: Object.fromEntries((['cur', 'pri'] as const).map((w) => [w, Object.fromEntries(KEYS.map((k) => [k, f[w][k].replace(/[,\s]/g, '') || '0']))])) }), onSuccess: async () => { await fresh(); close() } })
  return <Dialog wide title="Figures of the signed accounts" close={close}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
    <table className="w-full text-sm"><thead><tr className="text-left text-xs text-muted-foreground"><th className="pb-2 font-medium">In rupees</th><th className="pb-2 font-medium">{d.fy}</th><th className="pb-2 font-medium">{NEXT(d.fy, -1)}</th></tr></thead><tbody>{ROWS.map(([k, l, total]) => <tr key={k}><td className={`py-1 pr-3 ${total ? 'font-semibold' : ''}`}>{l}</td>{(['cur', 'pri'] as const).map((w) => <td key={w} className="w-44 py-1 pr-2">{total ? <p className="px-3 text-right font-semibold tabular-nums">{inr(sum(f[w], k === 'pat'))}</p> : <Input inputMode="decimal" className="text-right" aria-label={`${l}, ${w === 'cur' ? d.fy : NEXT(d.fy, -1)}`} value={f[w][k]} onChange={(e) => setF((x) => ({ ...x, [w]: { ...x[w], [k]: e.target.value } }))} />}</td>)}</tr>)}</tbody></table>
    <p className="text-xs text-muted-foreground">Compare both profits with the signed accounts before you save.</p><Refused e={save.error as Error | null} /><div className="flex justify-end"><Button disabled={save.isPending}>Save</Button></div></form></Dialog>
}

const PLAIN_NO = ['aud_ends', 'rpt', 's186', 'cost']
function Questions({ d, base, can }: { d: Year; base: string; can: boolean }) {
  const fresh = useFresh()
  const [f, setF] = useState<Record<string, any>>({})
  const [open, setOpen] = useState<Record<string, boolean>>({})
  const [said, setSaid] = useState('')
  const val = (k: string) => (k in f ? f[k] : d.answers[k]) ?? ''
  const set = (k: string, v: any) => { setSaid(''); setF((x) => ({ ...x, [k]: v })) }
  const dirty = Object.keys(f).length > 0
  const save = useMutation({ mutationFn: () => api(`${base}/answers`, { method: 'PUT', body: { answers: f } }), onSuccess: async () => { await fresh(); setF({}); setOpen({}); setSaid('Saved. The papers use these answers now.') } })
  const groups = [...new Set(d.questions.map((q) => q.group))]
  const nos = d.questions.filter((q) => (q.kind === 'why' || PLAIN_NO.includes(q.key)) && !val(q.key) && !open[q.key])
  const box = (q: Question) => {
    const v = val(q.key)
    if (q.kind === 'yn') return <Select aria-label={q.ask} value={String(v)} onChange={(e) => set(q.key, e.target.value || null)}><option value="">Not answered</option><option value="yes">Yes</option><option value="no">No</option></Select>
    if (q.kind === 'pick') return <Select aria-label={q.ask} value={String(v)} onChange={(e) => set(q.key, e.target.value || null)}><option value="">Not answered</option>{q.options.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select>
    if (q.kind === 'person') return <Select aria-label={q.ask} value={String(v)} onChange={(e) => set(q.key, Number(e.target.value) || null)}><option value="">Choose</option>{d.people.filter((p) => d.directors.includes(p.id) || p.id === v).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select>
    if (q.kind === 'num') return <Input inputMode="decimal" aria-label={q.ask} value={String(v)} onChange={(e) => set(q.key, e.target.value)} />
    if (q.kind === 'text') return <textarea rows={2} aria-label={q.ask} className={AREA} value={String(v)} onChange={(e) => set(q.key, e.target.value)} />
    const yes = open[q.key] || (v && v !== 'no')
    return <div className="space-y-2"><Select aria-label={q.ask} value={v === 'no' ? 'no' : yes ? 'yes' : ''} onChange={(e) => { setOpen((x) => ({ ...x, [q.key]: e.target.value === 'yes' })); set(q.key, e.target.value === 'no' ? 'no' : '') }}><option value="">Not answered</option><option value="no">No</option><option value="yes">Yes, with the details</option></Select>
      {yes && v !== 'no' && <textarea rows={3} aria-label={`${q.ask} Details`} placeholder="Write it as it should stand in the Board's Report" className={AREA} value={String(v)} onChange={(e) => set(q.key, e.target.value)} />}</div>
  }
  return <div className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-3"><div><h2 className="font-semibold">Questions for the year</h2><p className="text-sm text-muted-foreground">{d.left.length ? `${d.left.length} not answered. Each shows as a yellow mark in the papers.` : 'All are answered.'}{!d.started && Object.keys(d.answers).length > 0 && ' Some answers are taken over from last year. Look at them, and save.'}</p></div>
      {can && nos.length > 0 && <Button variant="outline" onClick={() => { setSaid(''); setF((x) => ({ ...x, ...Object.fromEntries(nos.map((q) => [q.key, 'no'])) })) }}>Answer No to the {nos.length} left that can be No</Button>}</div>
    {d.small && <Card><CardContent className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm"><div><p className="font-medium">Form of the Board's Report</p><p className="text-xs text-muted-foreground">A small company may use the shorter form of rule 8A. It has fewer questions.</p></div><Select disabled={!can} className="w-64" aria-label="Form of the Board's Report" value={String(val('format') || 'full')} onChange={(e) => set('format', e.target.value)}><option value="full">Your office format, in full</option><option value="short">Shorter form, rule 8A</option></Select></CardContent></Card>}
    <fieldset disabled={!can} className="space-y-4">{groups.map((g) => <Box key={g} tight title={g}><div className="divide-y divide-border">{d.questions.filter((q) => q.group === g).map((q) => <div key={q.key} className="grid gap-2 px-4 py-3 text-sm md:grid-cols-2 md:gap-6"><div><p>{q.ask}{!q.need && <span className="text-muted-foreground"> (if any)</span>}</p>{q.hint && <p className="text-xs text-muted-foreground">{q.hint}</p>}{q.need && !val(q.key) && <Badge tone="medium" className="mt-1">Not answered</Badge>}</div><div>{box(q)}</div></div>)}</div></Box>)}</fieldset>
    <Said text={said} /><Refused e={save.error as Error | null} />
    {can && <div className="sticky bottom-0 -mx-1 flex items-center justify-end gap-3 border-t border-border bg-background/95 px-1 py-3">{dirty && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button disabled={(!dirty && d.started) || save.isPending} onClick={() => save.mutate()}>{save.isPending ? 'Saving…' : 'Save the answers'}</Button></div>}
  </div>
}

// ---- meetings -------------------------------------------------------------------------------------------------------------------
function Meetings({ d, base, board }: P & { board?: boolean }) {
  const nav = useNavigate()
  const fresh = useFresh()
  const mine = d.meetings.filter((m) => (m.type === 'Board') === !!board)
  const has = board ? mine.some((m) => m.fy === d.fy) : mine.some((m) => m.type === 'AGM')
  const [add, setAdd] = useState<null | 'accounts' | 'Board' | 'AGM' | 'EGM'>(null)
  const [on, setOn] = useState('')
  const make = useMutation({ mutationFn: (b: object) => api<{ id: number }>(`${base}/meetings`, { body: b }), onSuccess: async (r) => { await fresh(); nav(`/roc/compliances/meeting/${r.id}`) } })
  const state = (m: YearMeeting) => m.files.length ? <Badge tone="high">Minutes signed</Badge> : m.held ? <Badge tone={m.dates?.some((x) => x.late) ? 'low' : 'medium'} className="whitespace-nowrap">{m.id ? 'Minutes to sign' : 'No papers here yet'}</Badge> : <Badge tone={m.on > today() ? 'info' : 'medium'}>{m.on > today() ? 'To be held' : 'To record'}</Badge>
  return <>
    <div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">{board ? `Meetings held in FY ${d.fy}, and the one that approves its accounts.` : `The AGM for FY ${d.fy} can be held until ${dmy(d.last_agm_day)}. Papers always carry the true date.`}</p>
      {d.can.prepare && <div className="flex flex-wrap gap-2">{!has && <Button onClick={() => { setOn(''); make.reset(); setAdd(board ? 'accounts' : 'AGM') }}><Plus className="h-4 w-4" /> {board ? 'Meeting for the accounts' : 'Annual General Meeting'}</Button>}<Button variant="outline" onClick={() => { setOn(''); make.reset(); setAdd(board ? 'Board' : 'EGM') }}>{board ? 'Another Board meeting' : 'Extraordinary General Meeting'}</Button></div>}</div>
    {!add && <Refused e={make.error as Error | null} />}
    <Table heads={['Meeting', 'Date', 'Present', 'To look at', 'Now', '']} empty={board ? 'No Board meeting here yet.' : 'The AGM is not here yet.'} rows={mine.map((m) => [
      <><span className="font-medium">{m.title}</span>{board && m.fy === d.fy && <span className="block text-xs text-muted-foreground">Approves the accounts</span>}</>, <span className="whitespace-nowrap">{dmy(m.on)}</span>, m.id && m.came[1] ? `${m.came[0]} of ${m.came[1]}` : '', m.look ? <Badge tone="medium">{m.look}</Badge> : '', <>{state(m)}<Papers files={m.files} canDrop={false} /></>,
      <div className="text-right">{m.id ? <Button size="sm" variant="outline" onClick={() => nav(`/roc/compliances/meeting/${m.id}`)}>Open</Button> : d.can.prepare && <Button size="sm" variant="outline" disabled={make.isPending} onClick={() => make.mutate({ type: m.type, on: m.on, event: m.event, accounts: m.type === 'Board' && !has && m.on > d.end })}>Make the papers</Button>}</div>])} />
    {board && <Box title="Meetings of the year"><Checks rows={d.checks.filter((c) => c.text.includes('Board meeting'))} /></Box>}
    {add && <Dialog title={add === 'accounts' ? 'Board meeting for the accounts' : add === 'Board' ? 'Board meeting' : add === 'AGM' ? 'Annual General Meeting' : 'Extraordinary General Meeting'} close={() => setAdd(null)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); make.mutate({ type: add === 'accounts' ? 'Board' : add, on, accounts: add === 'accounts' }) }}>
      <Field label="Date of the meeting"><Input required type="date" value={on} onChange={(e) => setOn(e.target.value)} /></Field><p className="text-sm text-muted-foreground">{add === 'accounts' ? 'The agenda starts with the accounts, the Board\'s Report, the AGM and the filing.' : add === 'AGM' ? `The last day is ${dmy(d.last_agm_day)}. The business starts with the accounts${d.answers.dividend && d.answers.dividend !== '0' ? ', the dividend' : ''}${d.answers.aud_ends === 'yes' ? ' and the Auditors' : ''}.` : 'You choose the business on the next page.'} Type the day it was held, or will be held.</p>
      <Refused e={make.error as Error | null} /><div className="flex justify-end"><Button disabled={make.isPending}>Go on</Button></div></form></Dialog>}
  </>
}

// ---- the report --------------------------------------------------------------------------------------------------------------------
function Report({ d, base }: P) {
  const fresh = useFresh()
  const [at, setAt] = useState<Year['sections'][number] | null>(null)
  const [text, setText] = useState('')
  const save = useMutation({ mutationFn: (t: string | null) => api(`${base}/report`, { method: 'PUT', body: { key: at!.key, text: t } }), onSuccess: async () => { await fresh(); setAt(null) } })
  const can = d.can.prepare && !d.filed, doc = d.papers.find((p) => p.key === 'report')!
  return <>
    <Card><Docs rows={[doc]} url={base} name={`${d.name} ${d.fy}`} /></Card>
    <p className="text-sm text-muted-foreground">{d.full ? 'Your office format, with the parts the rules now ask for.' : 'The shorter form of a small company, rule 8A.'} The words come from your answers. You can change any part.</p>
    <Card><CardContent className="divide-y divide-border p-0">{d.sections.map((s) => <section key={s.key} className="px-4 py-3"><div className="flex items-start justify-between gap-3"><h3 className="text-sm font-semibold">{s.title} {s.changed && <Badge tone="info">Changed by you</Badge>}</h3>{can && <Button size="sm" variant="ghost" onClick={() => { save.reset(); setText(s.text); setAt(s) }}>Change</Button>}</div>
      {s.text && <p className="mt-1 whitespace-pre-line text-justify text-sm"><Say text={s.text} /></p>}{s.table && <div className="mt-2"><Grid rows={s.table} right={s.key === 'financial' ? [1, 2] : []} /></div>}</section>)}</CardContent></Card>
    {at && <Dialog wide title={at.title} close={() => setAt(null)}><div className="space-y-4"><textarea rows={12} aria-label={at.title} className={AREA} value={text} onChange={(e) => setText(e.target.value)} />{at.table && <p className="text-xs text-muted-foreground">The table stays. It comes from the record and your answers.</p>}<p className="text-xs text-muted-foreground">After a change here, this part no longer follows the answers.</p><Refused e={save.error as Error | null} /><div className="flex justify-between">{at.changed ? <Button variant="outline" disabled={save.isPending} onClick={() => save.mutate(null)}>Back to the app's words</Button> : <span />}<Button disabled={save.isPending || text === at.text} onClick={() => save.mutate(text)}>Save</Button></div></div></Dialog>}
  </>
}

// ---- documents ------------------------------------------------------------------------------------------------------------------------
function Documents({ d, base }: P) {
  const boss = useSuper()
  const groups = [...new Set(d.papers.map((p) => p.group))]
  return <>
    <p className="text-sm text-muted-foreground">Every paper of the year in Word and PDF. What is not known yet is marked in yellow in the paper.</p>
    <div className="grid items-start gap-4 lg:grid-cols-2">
      {groups.map((g) => <Box key={g} tight title={g === 'The year' ? 'Reports, lists and Directors’ forms' : g}><Docs rows={d.papers.filter((p) => p.group === g)} url={base} name={`${d.name} ${d.fy}`} /></Box>)}
      <Box tight title="Signed papers"><ul className="divide-y divide-border text-sm">{d.kept.map((k) => <li key={k.key} className="flex items-start justify-between gap-3 px-4 py-2.5"><div className="min-w-0"><p>{k.name}</p><Papers files={k.files} canDrop={d.can.approve && (boss || !d.delete.done)} /></div>{d.can.prepare && <AddPaper url={`${base}/files/${k.key}`} label="Add" />}</li>)}</ul></Box>
      <OwnFormat />
    </div>
  </>
}

function OwnFormat() {
  const fresh = useFresh()
  const get = useSave()
  const ref = useRef<HTMLInputElement>(null)
  const { data: d } = useQuery<{ name: string | null; has: string[]; can_change: boolean }>({ queryKey: ['roc-format'], queryFn: () => api('/api/roc/format') })
  const up = useMutation({ mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api('/api/roc/format', { method: 'PUT', form }) }, onSuccess: fresh })
  const drop = useMutation({ mutationFn: () => api('/api/roc/format', { method: 'DELETE' }), onSuccess: fresh })
  if (!d) return null
  return <Box title="Your own Word format"><div className="space-y-3 text-sm">
    {d.name ? <p>Notices, minutes, extracts and reports in Word come out in <button type="button" className="cursor-pointer text-primary hover:underline" onClick={() => get.mutate({ url: '/api/roc/format/file', name: d.name! })}>{d.name}</button>, for every company.</p> : <p>Upload your office format once, and the Word papers of every company come out in it.</p>}
    {d.can_change && <><p className="text-xs text-muted-foreground">In the Word file, write {'{Text}'} on a line of its own where the paper should come. {'{Company}'}, {'{CIN}'} and {'{Address}'} are filled in too. PDFs keep the app's format.</p>
      <div className="flex gap-2"><input ref={ref} type="file" accept=".docx" className="hidden" aria-label="Upload format" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) up.mutate(f) }} /><Button size="sm" variant="outline" disabled={up.isPending} onClick={() => ref.current?.click()}><Upload className="h-3.5 w-3.5" /> {d.name ? 'Change the format' : 'Upload format'}</Button>{d.name && <Button size="sm" variant="danger" disabled={drop.isPending} onClick={() => drop.mutate()}>Use the app's format</Button>}</div></>}
    <Refused e={(up.error ?? drop.error ?? get.error) as Error | null} /></div></Box>
}

// ---- filing ------------------------------------------------------------------------------------------------------------------------------
function Filing({ d, cid, base }: P) {
  const fresh = useFresh()
  const get = useSave()
  const [form, setForm] = useState<'aoc4' | 'mgt7'>('aoc4')
  const [mark, setMark] = useState<null | 'aoc4' | 'mgt7'>(null)
  const [f, setF] = useState({ on: today(), srn: '' })
  const [copied, setCopied] = useState('')
  const boss = useSuper()
  const name = { aoc4: 'AOC-4', mgt7: d.small ? 'MGT-7A' : 'MGT-7' }
  const done = useMutation({ mutationFn: () => api(`/api/roc/clients/${cid}/done`, { method: 'PUT', body: { key: d.forms[mark!]!.key, ...f } }), onSuccess: async () => { await fresh(); setMark(null) } })
  const undo = useMutation({ mutationFn: (k: string) => api(`/api/roc/clients/${cid}/done/${k}`, { method: 'DELETE' }), onSuccess: fresh })
  const rows = d[form], parts = [...new Set(rows.map((r) => r.part))], empty = rows.filter((r) => !r.value).length
  const kept = (k: string) => !!d.kept.find((x) => x.key === k)?.files.length
  const attach = form === 'aoc4' ? [{ ok: kept('accounts'), text: 'Signed financial statements' }, { ok: kept('audit'), text: "Signed Auditors' report" }, { ok: kept('report'), text: "Signed Board's Report, with AOC-2 where it applies" }] : [{ ok: true, text: 'List of shareholders, under Documents' }, { ok: kept('photo'), text: 'Photo of the directors at the registered office' }]
  const copy = async (k: string, v: string) => { try { await navigator.clipboard.writeText(v); setCopied(k) } catch { setCopied('') } }
  return <>
    <div className="grid gap-4 md:grid-cols-2">{(['aoc4', 'mgt7'] as const).map((k) => { const x = d.forms[k]; return <Box key={k} title={name[k]} side={x && <Badge tone={WHEN[x.state].tone}>{x.done ? 'Filed' : WHEN[x.state].text}</Badge>}><div className="space-y-3 text-sm">
      {x?.done ? <p>Filed on {dmy(x.done.on)}, SRN {x.done.srn}, noted by {x.done.by}.</p> : x && <p>Last date without extra fee: <strong>{dmy(x.by)}</strong>{!x.usual && ', later than usual by a circular'}</p>}
      <div className="flex flex-wrap gap-2">{d.can.prepare && x && (x.done ? boss && <Button size="sm" variant="outline" disabled={undo.isPending} onClick={() => undo.mutate(x.key)}>Take the mark away</Button> : <Button size="sm" onClick={() => { setF({ on: today(), srn: '' }); done.reset(); setMark(k) }}>Mark as filed</Button>)}<Button size="sm" variant="outline" disabled={get.isPending} onClick={() => get.mutate({ url: `${base}/${k}.xlsx`, name: `${name[k]} ${d.fy} ${d.name}.xlsx` })}><Download className="h-3.5 w-3.5" /> Details in Excel</Button></div></div></Box> })}</div>
    <Refused e={(undo.error ?? get.error) as Error | null} />
    <OfflineExcel d={d} base={base} second={name.mgt7} />
    <Tabs label="Form" tabs={[['aoc4', `${name.aoc4} details`], ['mgt7', `${name.mgt7} details`]] as const} at={form} go={setForm} />
    <div className="grid items-start gap-4 lg:grid-cols-[1fr_18rem]">
      <Card className="overflow-x-auto"><table className="w-full text-sm"><tbody>{parts.map((p) => [<tr key={p} className="border-b border-border bg-muted/60"><th colSpan={4} className="px-3 py-2 text-left text-xs font-semibold">{p}</th></tr>, ...rows.filter((r) => r.part === p).map((r, i) => { const id = `${form} ${p} ${i}`; return <tr key={id} className="border-b border-border last:border-0 [&>td]:px-3 [&>td]:py-2 [&>td]:align-top"><td className="w-2/5">{r.label}</td><td className="break-words font-medium">{r.value || <Badge tone="medium">To fill in</Badge>}</td><td className="whitespace-nowrap text-xs text-muted-foreground">{r.from}</td><td className="text-right">{r.value && <button type="button" aria-label={`Copy ${r.label}`} title="Copy" className="cursor-pointer p-1 text-muted-foreground hover:text-primary" onClick={() => copy(id, r.from === 'Accounts' ? r.value.split('   ')[0].replace(/,/g, '').replace(/^\((.*)\)$/, '-$1') : r.value)}>{copied === id ? <Check className="h-4 w-4 text-success" /> : <Copy className="h-4 w-4" />}</button>}</td></tr> })])}</tbody></table></Card>
      <div className="space-y-4"><Box title="To attach"><Checks rows={attach} /></Box><Box title="You file it on the MCA portal"><p className="text-sm text-muted-foreground">The app does not sign in, sign or pay there. {empty ? `${empty} ${empty === 1 ? 'detail is' : 'details are'} still empty here. ` : ''}The list was made without seeing the live form, so compare it with the form. After filing, type the SRN here.</p></Box></div>
    </div>
    {mark && <Dialog title={`${name[mark]} is filed`} close={() => setMark(null)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); done.mutate() }}><div className="grid gap-3 sm:grid-cols-2"><Field label="Date of filing"><Input required type="date" max={today()} value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} /></Field><Field label="SRN"><Input required maxLength={30} value={f.srn} onChange={(e) => setF({ ...f, srn: e.target.value })} /></Field></div>{mark === 'aoc4' && <p className="text-xs text-muted-foreground">After this, the figures, answers and report of the year can't be changed.</p>}<Refused e={done.error as Error | null} /><div className="flex justify-end"><Button disabled={done.isPending}>Save</Button></div></form></Dialog>}
  </>
}
