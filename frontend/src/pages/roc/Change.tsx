import { useMutation, useQuery } from '@tanstack/react-query'
import { AlertTriangle, CheckCircle2, Paperclip, Plus, Trash2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { inr, today, useRecord, type Preview, type Started } from '@/lib/roc'
import { cn } from '@/lib/utils'
import { Empty, Head, Refused } from '../payroll/shared'
import { AREA, Field, PersonForm, useFresh } from './shared'

type Kind = 'text' | 'long' | 'date' | 'num' | 'check' | 'person' | 'cls' | 'cert' | 'charge' | 'loan' | 'fy' | [string, string][]
type F = [key: string, label: string, kind: Kind, need?: 1, show?: (f: Record<string, any>) => boolean]
const same = (...x: string[]) => x.map((v) => [v, v] as [string, string])
const paper = (f: Record<string, any>) => !f.demat
const FIELDS: Record<string, F[]> = {
  capital: [],
  allot: [['how', 'How', [['subscribed', 'Subscribers to the memorandum'], ['private', 'Private placement'], ['rights', 'Rights issue'], ['bonus', 'Bonus shares'], ['other', 'Another allotment'], ['opening', 'Holding brought in, when older changes are not known']], 1], ['cls', 'Class of shares', 'cls', 1], ['price', 'Price of each share, with premium ₹', 'num', undefined, (f) => f.how !== 'bonus'], ['lock_in', 'Lock-in, if any', 'text'], ['demat', 'Given in demat', 'check']],
  transfer: [['how', 'How', [['transfer', 'Transfer, SH-4'], ['gift', 'Gift, SH-4'], ['transmission', 'After a death (transmission)']], 1], ['cls', 'Class of shares', 'cls', 1], ['giver', 'From', 'person', 1], ['to', 'To', 'person', 1], ['shares', 'Number of shares', 'num', 1], ['nos', 'Share numbers. Left empty, the first ones', 'text'],
    ['price', 'Price paid for all ₹', 'num', undefined, (f) => f.how === 'transfer'], ['sh4_date', 'Date on form SH-4', 'date', undefined, (f) => f.how !== 'transmission' && !f.demat], ['sh4_received', 'Date the company got SH-4', 'date', undefined, (f) => f.how !== 'transmission' && !f.demat], ['cert', 'New certificate number. Left empty, the next one', 'text', undefined, (f) => !f.demat && !f.endorse], ['demat', 'The shares are in demat', 'check'], ['endorse', 'Write the transfer on the old certificate, with no new one', 'check', undefined, paper]],
  reduce: [['how', 'What happened', [['bought back', 'Bought back'], ['forfeited', 'Forfeited'], ['redeemed', 'Redeemed'], ['surrendered', 'Surrendered'], ['cancelled', 'Cancelled']], 1], ['cls', 'Class of shares', 'cls', 1], ['giver', 'Shareholder', 'person', 1], ['shares', 'Number of shares', 'num', 1], ['nos', 'Share numbers. Left empty, the first ones', 'text']],
  certificate: [['cls', 'Class of shares', 'cls', 1], ['old', 'Old certificate', 'cert', 1], ['why', 'Why', same('lost or destroyed', 'torn or defaced', 'split or joined'), 1], ['new', 'New number. Left empty, the next one', 'text'], ['approved_on', 'Board approval', 'date']],
  demat: [['who', 'Shareholder', 'person', 1], ['cls', 'Class of shares', 'cls', 1]],
  director_in: [['who', 'Who', 'person', 1], ['post', 'Post', same('Director', 'Additional Director', 'Managing Director', 'Whole-time Director', 'Independent Director', 'Nominee Director', 'Alternate Director', 'Chief Executive Officer', 'Chief Financial Officer', 'Company Secretary', 'Manager'), 1], ['approved_on', 'Date of the resolution', 'date']],
  director_out: [['who', 'Who', 'person', 1], ['reason', 'Reason, for example Resigned', 'text']],
  auditor: [['name', 'Name of the firm', 'text', 1], ['frn', 'Firm registration number', 'text'], ['until', 'Until, for example AGM of 2031', 'text']],
  office: [['address', 'New address', 'long', 1]],
  charge: [['holder', 'Charge holder', 'text', 1], ['holder_address', 'Its address', 'text'], ['amount', 'Amount ₹', 'num', 1], ['charge_id', 'Charge ID', 'text'], ['period', 'Period', 'text'], ['instrument', 'Document creating the charge', 'text'], ['registered_on', 'Registered on', 'date'], ['property', 'Property charged', 'long'], ['terms', 'Main terms', 'long']],
  charge_change: [['charge', 'Charge', 'charge', 1], ['amount', 'New amount, if changed ₹', 'num'], ['instrument', 'Document changing it', 'text'], ['registered_on', 'Registered on', 'date'], ['what', 'What changed', 'long', 1]],
  charge_paid: [['charge', 'Charge', 'charge', 1], ['registered_on', 'Satisfaction registered on', 'date']],
  loan: [['nature', 'Nature', same('Loan', 'Guarantee', 'Security', 'Investment'), 1], ['party', 'Given to, or company invested in', 'text', 1], ['address', 'Its address', 'text'], ['amount', 'Amount ₹', 'num', 1], ['rate', 'Rate of interest', 'text'], ['period', 'Period', 'text'], ['purpose', 'Purpose', 'text'], ['percent', '% of capital, reserves and premium', 'text'], ['board_on', 'Board resolution', 'date'], ['special_on', 'Special resolution, if any', 'date'], ['details', 'For an investment: number, kind and cost of the securities', 'long'], ['listed', 'It is a listed company', 'check']],
  loan_end: [['loan', 'Which one', 'loan', 1], ['what', 'What happened, for example Repaid', 'text', 1]],
  contract: [['party', 'Contract with', 'text', 1], ['director', 'Director who is interested', 'person', 1], ['relation', 'Relation with the director or company', 'text'], ['interest', 'Nature of the interest', 'text'], ['amount', 'Amount ₹', 'num'], ['item', 'Item of section 188(1)', 'text'], ['board_on', 'Board approval', 'date'], ['members_on', "Members' approval, if any", 'date'], ['present', 'Directors present', 'num'], ['for_', 'In favour', 'num'], ['against', 'Against', 'num'], ['neutral', 'Neutral', 'num'], ['signed_on', 'Board meeting that signed the register', 'date'], ['terms', 'Main terms', 'long'], ['arms_length', "At arm's length", 'check']],
  interest: [['director', 'Director', 'person', 1], ['firm', 'Name of the firm or company', 'text', 1], ['nature', 'Nature of interest, for example Partner', 'text'], ['holding', 'Shareholding, if any', 'text']],
  sbo: [['who', 'Who', 'person', 1], ['interest', 'What the interest is', 'long']],
  sbo_out: [['who', 'Who', 'person', 1]],
  terms: [],
  declared: [['who', 'In the register of partners', 'person', 1], ['owner', 'Has the benefit', 'person', 1], ['amount', 'Contribution ₹', 'num', 1], ['nature', 'Nature of the interest', 'text']],
  meeting: [['type', 'Meeting', same('Board', 'AGM', 'EGM'), 1], ['fy', 'Accounts of which year', 'fy', undefined, (f) => f.type === 'AGM'], ['place', 'Place', 'text'], ['note', 'Note', 'text']],
  note: [['title', 'What', 'text', 1], ['text', 'Details', 'long']],
}
const MAIN = ['transfer', 'allot', 'director_in', 'director_out', 'charge', 'office', 'auditor', 'meeting']
const NUMS = ['shares', 'price', 'amount', 'face', 'paid', 'contribution', 'share', 'present', 'for_', 'against', 'neutral']
type Row = Record<string, any>

/** What the app would send: nothing that is empty, and numbers without commas. */
const tidy = (x: Row): Row => Object.fromEntries(Object.entries(x).filter(([, v]) => v !== '' && v !== undefined && v !== null).map(([k, v]) => [k, Array.isArray(v) ? v.map(tidy) : NUMS.includes(k) ? String(v).replace(/[,\s₹%]/g, '') : v]))

function blank(kind: string, d: Started): Row {
  const cls = d.classes.length === 1 ? d.classes[0].cls : ''
  if (kind === 'capital') return { rows: d.classes.length ? d.classes.map((c) => ({ cls: c.cls, face: String(Number(c.face)), shares: String(c.shares) })) : [{ cls: 'Equity', face: '10', shares: '' }] }
  if (kind === 'allot') return { how: d.holders ? 'rights' : 'subscribed', cls, lines: [{ to: '', shares: '' }] }
  if (kind === 'terms') return { rows: d.partners.some((p) => !p.left) ? d.partners.filter((p) => !p.left).map((p) => ({ who: p.who, contribution: String(Number(p.contribution)), share: String(Number(p.share)), designated: p.designated, form: p.form })) : [1, 2].map(() => ({ who: '', contribution: '', share: '', designated: true, form: 'Cash' })) }
  if (kind === 'contract') return { arms_length: true }
  return { cls: FIELDS[kind].some(([k]) => k === 'cls') ? cls : undefined, ...(kind === 'transfer' && { how: 'transfer' }) }
}

export function RocChangePage() {
  const { cid, client, data: d, error } = useRecord()
  const [q] = useSearchParams()
  if (!client) return <Empty title="No client yet">Add the client first, under Clients.</Empty>
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Record a change" /><Refused e={error} /></div>
  if (!d.started || !d.can.prepare) return <Empty title={d.started ? 'You can only view this client' : 'The company record is not started yet'}><Link className="text-primary hover:underline" to="/roc/record">Open the company record</Link></Empty>
  return <Form key={`${cid}-${q.get('draft') ?? q.get('kind')}`} d={d} cid={cid} />
}

function Form({ d, cid }: { d: Started; cid: number }) {
  const [q, setQ] = useSearchParams()
  const nav = useNavigate()
  const fresh = useFresh()
  const draft = d.events.find((e) => String(e.id) === q.get('draft') && !e.confirmed_at)
  const kinds = d.kinds.map((k) => k.kind)
  const kind = draft?.kind ?? (kinds.includes(q.get('kind') ?? '') ? q.get('kind')! : kinds.includes('terms') ? 'terms' : 'transfer')
  const info = d.kinds.find((k) => k.kind === kind)!
  const [f, setF] = useState<Row>(() => (draft ? { ...draft.data } : blank(kind, d)))
  const [on, setOn] = useState(draft?.on ?? '')
  const [files, setFiles] = useState<File[]>([])
  const [adding, setAdding] = useState<((id: number) => void) | null>(null)
  const saved = useRef(draft?.id ?? 0)
  const pick = useRef<HTMLInputElement>(null)
  const set = (k: string, v: any) => setF((x) => ({ ...x, [k]: v }))
  const fields = FIELDS[kind].filter(([, , , , show]) => !show || show(f))
  const list = kind === 'allot' ? 'lines' : kind === 'capital' || kind === 'terms' ? 'rows' : null
  const must = { capital: ['cls', 'face', 'shares'], allot: ['to', 'shares'], terms: ['who', 'contribution', 'share'] }[kind] ?? []
  const shown = new Set(fields.map(([k]) => k))
  const data = tidy({ ...Object.fromEntries(Object.entries(f).filter(([k]) => shown.has(k) || k === list || k === 'reason')) })
  const ready = !!on && fields.every(([k, , , need]) => !need || data[k] !== undefined) && (!list || data[list].every((r: Row) => must.every((k) => r[k] !== undefined))) && (kind !== 'meeting' || f.type !== 'AGM' || !!f.fy)
  const body = JSON.stringify({ kind, on, data })
  const [late, setLate] = useState('')
  useEffect(() => { const t = setTimeout(() => setLate(ready ? body : ''), 400); return () => clearTimeout(t) }, [body, ready])
  const see = useQuery<Preview>({ queryKey: ['roc-preview', cid, late], queryFn: () => api(`/api/roc/clients/${cid}/preview`, { body: JSON.parse(late) }), enabled: !!late, retry: false, gcTime: 0, staleTime: 0 })
  const ok = ready && late === body && !!see.data && !see.error
  const save = useMutation({
    mutationFn: async (confirm: boolean) => {
      const r = await api<{ id: number }>(saved.current ? `/api/roc/events/${saved.current}` : `/api/roc/clients/${cid}/events`, { method: saved.current ? 'PUT' : 'POST', body: JSON.parse(body) })
      saved.current = r.id
      for (let left = files; left.length; left = left.slice(1)) { const form = new FormData(); form.append('file', left[0]); await api(`/api/roc/events/${r.id}/files`, { form }); setFiles(left.slice(1)) }
      if (confirm) await api(`/api/roc/events/${r.id}/confirm`, { method: 'POST' })
    },
    onSuccess: async () => { await fresh(); nav('/roc/record?tab=history'); window.scrollTo(0, 0) },
    onError: fresh,
  })
  const who = (v: any, go: (v: any) => void, label: string, only?: number[]) => (
    <Select aria-label={label} value={v ?? ''} onChange={(e) => (e.target.value === 'new' ? setAdding(() => go) : go(e.target.value ? Number(e.target.value) : ''))}><option value="">Choose</option>{d.people.filter((p) => !only || only.includes(p.id) || p.id === v).map((p) => <option key={p.id} value={p.id}>{p.name}{p.folio ? `, folio ${p.folio}` : ''}</option>)}{!only && <option value="new">Add someone new…</option>}</Select>
  )
  const only = (k: string): number[] | undefined => {
    if (kind === 'director_out') return d.directors.filter((x) => !x.to).map((x) => x.who)
    if (k === 'director') return d.directors.map((x) => x.who)
    if (kind === 'sbo_out') return d.sbos.filter((x) => !x.to).map((x) => x.who)
    if (k === 'giver' || kind === 'demat') return d.people.filter((p) => p.folio).map((p) => p.id)
    return kind === 'declared' && k === 'who' ? d.partners.filter((p) => !p.left).map((p) => p.who) : undefined
  }
  const choose = (k: string, opts: [string | number, string][], label: string) => <Select aria-label={label} value={f[k] ?? ''} onChange={(e) => set(k, typeof opts[0]?.[0] === 'number' ? Number(e.target.value) || '' : e.target.value)}><option value="">Choose</option>{opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
  const control = ([k, label, t]: F) => {
    if (Array.isArray(t)) return choose(k, t, label)
    if (t === 'person') return who(f[k], (v) => set(k, v), label, only(k))
    if (t === 'cls') return choose(k, d.classes.map((c) => [c.cls, `${c.cls}, ₹${inr(c.face)}`]), label)
    if (t === 'cert') return choose(k, d.certificates.filter((c) => !c.ended && (!f.cls || c.cls === f.cls)).map((c) => [c.no, `${c.no}, ${d.people.find((p) => p.id === c.who)?.name}`]), label)
    if (t === 'charge') return choose(k, d.charges.filter((c) => !c.ended).map((c) => [c.id, `${c.holder}, ₹${inr(c.amount)}`]), label)
    if (t === 'loan') return choose(k, d.loans.filter((c) => !c.ended).map((c) => [c.id, c.text]), label)
    if (t === 'fy') return choose(k, d.years.map((y) => [y, y]), label)
    if (t === 'long') return <textarea rows={2} className={AREA} value={f[k] ?? ''} onChange={(e) => set(k, e.target.value)} />
    const given = k === 'nos' || k === 'cert' ? see.data?.data[k] : ''
    return <Input type={t === 'date' ? 'date' : 'text'} max={t === 'date' ? today() : undefined} inputMode={t === 'num' ? 'decimal' : undefined} placeholder={given ? `${given}` : undefined} value={f[k] ?? ''} onChange={(e) => set(k, e.target.value)} />
  }
  const rows: Row[] = list ? f[list] : []
  const setRow = (i: number, x: Row) => setF((v) => ({ ...v, [list!]: v[list!].map((r: Row, j: number) => (j === i ? { ...r, ...x } : r)) }))
  const num = (r: Row, i: number, k: string, label: string, place = '') => <Input aria-label={`${label}, row ${i + 1}`} inputMode="decimal" placeholder={place} value={r[k] ?? ''} onChange={(e) => setRow(i, { [k]: e.target.value })} />
  const cols: Record<string, string[]> = { capital: ['Class', 'Face value ₹', 'Number of shares'], allot: ['To', 'Shares', 'Share numbers', 'Certificate', 'Paid up each ₹'], terms: ['Partner', 'Contribution ₹', 'Profit share %', 'Designated'] }
  const cells = (r: Row, i: number) => kind === 'capital' ? [<Input aria-label={`Class, row ${i + 1}`} value={r.cls} onChange={(e) => setRow(i, { cls: e.target.value })} />, num(r, i, 'face', 'Face value'), num(r, i, 'shares', 'Shares')]
    : kind === 'allot' ? [who(r.to, (v) => setRow(i, { to: v }), `To, row ${i + 1}`), num(r, i, 'shares', 'Shares'), <Input aria-label={`Share numbers, row ${i + 1}`} placeholder={see.data?.data.lines?.[i]?.nos || 'Next ones'} value={r.nos ?? ''} onChange={(e) => setRow(i, { nos: e.target.value })} />, <Input aria-label={`Certificate, row ${i + 1}`} disabled={!!f.demat} placeholder={f.demat ? 'Demat' : see.data?.data.lines?.[i]?.cert || 'Next one'} value={r.cert ?? ''} onChange={(e) => setRow(i, { cert: e.target.value })} />, num(r, i, 'paid', 'Paid up', 'In full')]
      : [who(r.who, (v) => setRow(i, { who: v }), `Partner, row ${i + 1}`), num(r, i, 'contribution', 'Contribution'), num(r, i, 'share', 'Profit share'), <label className="flex h-9 items-center justify-center"><input type="checkbox" aria-label={`Designated, row ${i + 1}`} checked={!!r.designated} onChange={(e) => setRow(i, { designated: e.target.checked })} /></label>]
  const add = () => set(list!, [...rows, kind === 'capital' ? { cls: '', face: '', shares: '' } : kind === 'allot' ? { to: '', shares: '' } : { who: '', contribution: '', share: '', designated: false, form: 'Cash' }])
  const total = (k: string) => rows.reduce((a, r) => a + (Number(String(r[k] ?? '').replace(/,/g, '')) || 0), 0)
  const chips = kinds.length > 12 ? d.kinds.filter((k) => MAIN.includes(k.kind)).sort((a, b) => MAIN.indexOf(a.kind) - MAIN.indexOf(b.kind)) : [...d.kinds].sort((a, b) => Number(b.kind === 'terms') - Number(a.kind === 'terms'))
  const rest = d.kinds.filter((k) => !chips.includes(k))
  const go = (k: string) => setQ({ kind: k }, { replace: true })
  const needs = !d.classes.length && fields.some(([, , t]) => t === 'cls')
  const p = see.data
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title={draft ? 'Draft change' : 'Record a change'} about={`${info.label}, ${d.name}`}><Button variant="outline" onClick={() => nav('/roc/record?tab=history')}>Close</Button></Head>
      {!draft && <nav aria-label="What changed" className="flex flex-wrap items-center gap-2">{chips.map((k) => <button key={k.kind} type="button" aria-current={k.kind === kind ? 'true' : undefined} onClick={() => go(k.kind)} className={cn('cursor-pointer rounded-full px-3 py-1.5 text-sm font-medium', k.kind === kind ? 'bg-primary/10 text-primary' : 'bg-muted text-muted-foreground hover:text-foreground')}>{k.label}</button>)}
        {rest.length > 0 && <Select className={cn('w-72 rounded-full', rest.some((k) => k.kind === kind) && 'border-primary text-primary')} aria-label="Other changes" value={rest.some((k) => k.kind === kind) ? kind : ''} onChange={(e) => e.target.value && go(e.target.value)}><option value="">Other changes</option>{rest.map((k) => <option key={k.kind} value={k.kind}>{k.label}</option>)}</Select>}</nav>}
      {needs && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">Record the authorised capital first, so that there is a class of shares to choose. <button type="button" className="cursor-pointer text-primary hover:underline" onClick={() => go('capital')}>Record it now</button></p>}
      <div className="grid items-start gap-4 lg:grid-cols-[3fr_2fr]">
        <div className="space-y-4">
          <Card><CardContent className="space-y-4 p-5">
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label={info.date}><Input type="date" min={d.incorporated} max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field>
              {fields.filter(([, , t]) => t !== 'check').map((x) => <Field key={x[0]} label={x[1]} wide={x[2] === 'long'}>{control(x)}</Field>)}
              {kind === 'terms' && d.partners.some((x) => !x.left) && <Field label="Why someone left, if so"><Input value={f.reason ?? ''} onChange={(e) => set('reason', e.target.value)} /></Field>}
            </div>
            {fields.filter(([, , t]) => t === 'check').map(([k, l]) => <label key={k} className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!f[k]} onChange={(e) => set(k, e.target.checked)} /> {l}</label>)}
            {list && <div className="space-y-2 overflow-x-auto"><table className="w-full min-w-[34rem] text-sm"><thead><tr className="text-left text-xs text-muted-foreground [&>th]:pb-1 [&>th]:pr-2 [&>th]:font-medium">{cols[kind].map((h, i) => <th key={h} className={i === 0 ? 'w-[34%]' : ''}>{h}</th>)}<th className="w-8"><span className="sr-only">Remove</span></th></tr></thead>
              <tbody>{rows.map((r, i) => <tr key={i} className="[&>td]:pb-2 [&>td]:pr-2">{cells(r, i).map((c, j) => <td key={j}>{c}</td>)}<td>{rows.length > (kind === 'terms' ? 2 : 1) && <button type="button" aria-label={`Remove row ${i + 1}`} className="cursor-pointer p-1 text-muted-foreground hover:text-danger" onClick={() => set(list, rows.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></button>}</td></tr>)}</tbody></table>
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm"><Button type="button" size="sm" variant="outline" onClick={add}><Plus className="h-3.5 w-3.5" /> Add a row</Button>{kind === 'allot' && <span>Total {inr(total('shares'))} shares</span>}{kind === 'terms' && <span>Contribution ₹{inr(total('contribution'))}, profit share {inr(Math.round(total('share') * 1e4) / 1e4)}%</span>}</div>
              <p className="text-xs text-muted-foreground">{kind === 'terms' ? 'List every partner as it stands after the change. Someone taken off the list has left the LLP.' : kind === 'capital' ? 'Type the whole authorised capital as it stands after the change.' : ''}</p></div>}
            <div className="space-y-1"><span className="block text-xs font-medium text-muted-foreground">Signed papers</span><div className="flex flex-wrap items-center gap-3 text-sm">{draft?.files.map((x) => <span key={x.id} className="inline-flex items-center gap-1"><Paperclip className="h-3.5 w-3.5" /> {x.name}</span>)}{files.map((x, i) => <span key={i} className="inline-flex items-center gap-1"><Paperclip className="h-3.5 w-3.5" /> {x.name}<button type="button" aria-label={`Leave out ${x.name}`} className="cursor-pointer p-0.5" onClick={() => setFiles(files.filter((_, j) => j !== i))}><X className="h-3 w-3" /></button></span>)}
              <input ref={pick} type="file" multiple className="hidden" aria-label="Signed papers" onChange={(e) => { const got = [...(e.target.files ?? [])]; e.target.value = ''; setFiles((x) => [...x, ...got]) }} /><Button type="button" size="sm" variant="outline" onClick={() => pick.current?.click()}><Paperclip className="h-3.5 w-3.5" /> Add files</Button></div></div>
          </CardContent></Card>
          {p && !see.error && p.checks.length > 0 && <Card><CardHeader><CardTitle>Checks</CardTitle></CardHeader><CardContent><ul className="space-y-2 text-sm">{p.checks.map((c) => <li key={c.text} className="flex gap-2">{c.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" /> : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />}{c.text}</li>)}</ul></CardContent></Card>}
        </div>
        <Card><CardHeader><CardTitle>What will change</CardTitle></CardHeader>
          {ready && see.error ? <CardContent><Refused e={see.error as Error} /></CardContent> : !ready || !p ? <CardContent className="text-sm text-muted-foreground">Fill in the form, and the position before and after shows here. Nothing is saved until you press a button below.</CardContent> : <>
            {p.rows.length > 0 && <table className="w-full text-sm"><thead><tr className="border-b border-border text-xs text-muted-foreground">{p.heads.map((h, i) => <th key={i} className={cn('px-3 py-2 font-medium', i ? 'text-right' : 'text-left')}>{h}</th>)}</tr></thead><tbody className="divide-y divide-border">{[...p.rows, ...(p.total ? [p.total] : [])].map((r, i) => <tr key={i} className={i === p.rows.length ? 'bg-muted/60 font-semibold' : ''}>{r.map((c, j) => <td key={j} className={cn('px-3 py-2', j && 'text-right tabular-nums', j && j % 2 === 0 && r[j - 1] !== c && 'font-semibold')}>{c}</td>)}</tr>)}</tbody></table>}
            <CardContent className="space-y-4 text-sm">
              {p.makes.length > 0 && <div><p className="font-medium">Entries made by themselves</p>{p.makes.map((m) => <p key={m} className="text-muted-foreground">{m}</p>)}</div>}
              {p.todo.length > 0 && <div><p className="font-medium">To be done by</p>{p.todo.map((t) => <p key={t.form} className="flex justify-between gap-3"><span className="text-muted-foreground">{t.form}</span><span className="whitespace-nowrap font-medium">{dmy(t.by)}</span></p>)}</div>}
              {!p.rows.length && !p.makes.length && !p.todo.length && <p className="text-muted-foreground">It is kept in the record. No register changes.</p>}
            </CardContent></>}
        </Card>
      </div>
      <Card><CardContent className="space-y-3 p-4"><Refused e={save.error as Error | null} /><div className="flex flex-wrap items-center justify-between gap-3"><p className="text-sm text-muted-foreground">{d.can.approve ? "After you confirm, the entry can't be erased. A mistake is cancelled with the reason, and a correct entry made." : 'Save it as a draft. Someone with the approve permission confirms it.'}</p><div className="flex gap-2"><Button variant="outline" disabled={!ready || save.isPending} onClick={() => save.mutate(false)}>Save as draft</Button>{d.can.approve && <Button disabled={!ok || save.isPending} onClick={() => save.mutate(true)}>{save.isPending ? 'Saving…' : 'Confirm'}</Button>}</div></div></CardContent></Card>
      {adding && <PersonForm cid={cid} close={() => setAdding(null)} saved={adding} />}
    </div>
  )
}
