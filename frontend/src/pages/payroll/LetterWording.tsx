import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowDown, ArrowLeft, ArrowUp, Plus, Trash2 } from 'lucide-react'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { Area } from '@/components/proposals/bits'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { api } from '@/lib/api'
import { usePayroll, type LetterKind, type LetterWords, type Term, type Wording } from '@/lib/payroll'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Tick } from './Employees'
import { Template } from './LetterTemplate'
import { Head, PayrollOf, Refused, Said, TH } from './shared'

export const PayWordingPage = () => <PayrollOf><Loaded /></PayrollOf>
const TABS = [['head', 'Letterhead and company'], ['offer', 'Offer'], ['appointment', 'Appointment'], ['promotion', 'Promotion'], ['payslip', 'Payslip']] as const
type Tab = (typeof TABS)[number][0]

function Loaded() {
  const { cid, client } = usePayroll()
  const [q] = useSearchParams()
  const [tab, setTab] = useState<Tab>(TABS.find(([k]) => k === q.get('tab'))?.[0] ?? 'head')
  const [dirty, setDirty] = useState(false)
  const [said, setSaid] = useState('')
  const { data, error } = useQuery<Wording>({ queryKey: ['pay-wording', cid], queryFn: () => api(`/api/payroll/clients/${cid}/letters-wording`) })
  const go = (t: Tab) => { if (!dirty || window.confirm('Leave without saving the changes on this tab?')) { setDirty(false); setSaid(''); setTab(t) } }
  const touch = (v: boolean) => { setDirty(v); setSaid(v ? '' : 'Saved.') }
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Link to="/payroll/letters" className="inline-flex items-center gap-1 text-sm text-primary hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> Letters</Link>
      <Head title={tab === 'payslip' ? 'Payslip format' : 'Wording of the letters'} about={tab === 'payslip' ? `How the payslips of ${client?.name} look.` : `Standard wording to start with. What you change here is only for ${client?.name}. Letters already given never change.`} />
      <nav aria-label="Parts of the wording" className="flex gap-1 overflow-x-auto border-b border-border">{TABS.map(([k, l]) => <button key={k} type="button" aria-current={tab === k ? 'page' : undefined} onClick={() => go(k)} className={cn('-mb-px cursor-pointer whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', tab === k ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{l}</button>)}</nav>
      <Said text={said} /><Refused e={error} />
      {data && (tab === 'head' ? <HeadForm key={cid} data={data} touch={touch} /> : <>
        <Template key={`${cid}-${tab}-${data.templates[tab].file?.filename}`} kind={tab} t={data.templates[tab]} touch={touch} />
        {tab !== 'payslip' && !data.templates[tab].file?.on && <Words key={`${cid}-${tab}-${data[tab].own}`} kind={tab} data={data} touch={touch} />}
      </>)}
    </div>
  )
}

function useSave(path: string, touch: (v: boolean) => void) {
  const { cid } = usePayroll()
  const qc = useQueryClient()
  return useMutation({ mutationFn: (body: object | null) => api(`/api/payroll/clients/${cid}/letters-wording/${path}`, body ? { method: 'PUT', body } : { method: 'DELETE' }), onSuccess: async () => { touch(false); await qc.invalidateQueries({ predicate: (q) => ['pay-wording', 'pay-letter', 'pay-letters'].includes(String(q.queryKey[0])) }) } })
}

function HeadForm({ data, touch }: { data: Wording; touch: (v: boolean) => void }) {
  const { prepare } = usePayroll()
  const [f, setF] = useState(data.head)
  const save = useSave('head', touch)
  const put = (v: Record<string, string | boolean>) => { setF({ ...f, ...v } as Wording['head']); touch(true); save.reset() }
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate(f) }}>
      <Refused e={save.error} />
      <Card><CardContent className="space-y-4 pt-5">
        <p className="text-sm text-muted-foreground">The company's name and address come from Employees, under Company settings. Its logo is added by a firm admin under Clients.</p>
        <fieldset disabled={!prepare} className="space-y-4">
          <div className="grid gap-4 md:grid-cols-2">{data.head_fields.map((k) => <div key={k.key}><Label hint={k.hint || (k.need ? undefined : 'if any')}>{k.label}</Label><Input aria-label={k.label} value={f[k.key] ?? ''} onChange={(e) => put({ [k.key]: e.target.value })} /></div>)}</div>
          <Tick on={f.printed} set={(v) => put({ printed: v })} about="The name and address are left out, and 3.5 cm is kept free at the top">We print on the company's own letter paper</Tick>
        </fieldset>
      </CardContent></Card>
      {prepare && <Button type="submit" disabled={save.isPending}>Save</Button>}
    </form>
  )
}

const HOW = { standard: ['neutral', 'Standard'], changed: ['info', 'Changed for this company'], added: ['info', 'Added for this company'] } as const

function Words({ kind, data, touch }: { kind: LetterKind; data: Wording; touch: (v: boolean) => void }) {
  const { prepare } = usePayroll()
  const [w, setW] = useState<LetterWords>(data[kind])
  const [edit, setEdit] = useState<number | null>(null)
  const save = useSave(kind, touch)
  const words = data.words[kind]
  const put = (v: Partial<LetterWords>) => { setW({ ...w, ...v }); touch(true); save.reset() }
  const move = (i: number, by: number) => { const t = [...w.terms]; [t[i], t[i + by]] = [t[i + by], t[i]]; put({ terms: t }) }
  const show = (t: string) => t.split(/(\{\w+\})/).map((x, i) => { const k = words.find((y) => `{${y.key}}` === x); return k ? <span key={i} className="mx-0.5 rounded bg-primary/10 px-1.5 text-xs font-medium text-primary">{k.label}</span> : x })
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-end gap-2">
        {prepare && w.own && <Button variant="outline" disabled={save.isPending} onClick={() => { if (window.confirm('Put back the standard wording? The changes for this company are removed.')) save.mutate(null) }}>Back to the standard wording</Button>}
        {prepare && <Button disabled={save.isPending} onClick={() => save.mutate({ opening: w.opening, closing: w.closing, terms: w.terms.map(({ key, title, text }) => ({ key, title, text })) })}>Save</Button>}
      </div>
      <Refused e={save.error} />
      <Card><CardContent className="pt-5"><Label>Opening words</Label><Area rows={2} aria-label="Opening words" disabled={!prepare} value={w.opening} onChange={(e) => put({ opening: e.target.value })} /></CardContent></Card>
      <Card className="relative overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className={TH}><th className="w-44">Term</th><th>Words in the letter</th><th className="w-48">Kind</th><th><span className="sr-only">Change</span></th></tr></thead>
          <tbody className="divide-y divide-border">
            {w.terms.map((t, i) => (
              <tr key={t.key} className="[&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
                <td className="font-medium">{t.title}</td><td className="min-w-72">{show(t.text)}</td>
                <td><Badge tone={HOW[t.how][0]}>{HOW[t.how][1]}</Badge>{t.law && <Badge tone="high" className="mt-1">Needed by law</Badge>}</td>
                <td className="whitespace-nowrap text-right">{prepare && <>
                  <Button size="icon" variant="ghost" aria-label={`Move ${t.title} up`} disabled={!i} onClick={() => move(i, -1)}><ArrowUp className="h-4 w-4" /></Button>
                  <Button size="icon" variant="ghost" aria-label={`Move ${t.title} down`} disabled={i + 1 === w.terms.length} onClick={() => move(i, 1)}><ArrowDown className="h-4 w-4" /></Button>
                  <Button size="sm" variant="outline" aria-label={`Change ${t.title}`} onClick={() => setEdit(i)}>Change</Button></>}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {prepare && <div className="border-t border-border p-3"><Button size="sm" variant="outline" onClick={() => setEdit(-1)}><Plus className="h-3.5 w-3.5" /> Add a term</Button></div>}
      </Card>
      <Card><CardContent className="pt-5"><Label>Closing words</Label><Area rows={4} aria-label="Closing words" disabled={!prepare} value={w.closing} onChange={(e) => put({ closing: e.target.value })} /></CardContent></Card>
      <p className="text-xs text-muted-foreground">Words in curly brackets, such as {'{probation}'}, are filled in for each person. Leave the brackets as they are.</p>
      {edit !== null && <TermForm t={edit < 0 ? { key: `own${1 + Math.max(0, ...w.terms.map((t) => Number(t.key.replace(/^own/, '')) || 0))}`, title: '', text: '', law: false, how: 'added' } : w.terms[edit]} fresh={edit < 0} words={words} close={() => setEdit(null)}
        done={(t) => { put({ terms: edit < 0 ? [...w.terms, t] : w.terms.map((x, i) => (i === edit ? t : x)) }); setEdit(null) }} drop={() => { put({ terms: w.terms.filter((_, i) => i !== edit) }); setEdit(null) }} />}
    </div>
  )
}

function TermForm({ t, fresh, words, close, done, drop }: { t: Term; fresh: boolean; words: Wording['words'][LetterKind]; close: () => void; done: (t: Term) => void; drop: () => void }) {
  const [title, setTitle] = useState(t.title)
  const [text, setText] = useState(t.text)
  return (
    <Dialog title={fresh ? 'New term' : 'Change a term'} close={close} wide>
      <div className="space-y-4 text-sm">
        <div><Label>Heading</Label><Input aria-label="Heading" value={title} onChange={(e) => setTitle(e.target.value)} /></div>
        <div><Label>Words in the letter</Label><Area rows={6} aria-label="Words in the letter" value={text} onChange={(e) => setText(e.target.value)} /></div>
        <div><p className="mb-1.5 text-xs text-muted-foreground">Press to add what is filled in for each person:</p><div className="flex flex-wrap gap-1.5">{words.map((w) => <button key={w.key} type="button" className="cursor-pointer rounded bg-primary/10 px-2 py-0.5 text-xs text-primary hover:bg-primary/20" onClick={() => setText(`${text}${text && !text.endsWith(' ') ? ' ' : ''}{${w.key}}`)}>{w.label}</button>)}</div></div>
        <div className="flex gap-2"><Button disabled={!text.trim() || !title.trim()} onClick={() => done({ ...t, title, text, how: t.how === 'added' ? 'added' : title === t.title && text === t.text ? t.how : 'changed' })}>{fresh ? 'Add' : 'Done'}</Button>
          {!fresh && !t.law && <Button variant="ghost" onClick={drop}><Trash2 className="h-4 w-4" /> Take it out</Button>}</div>
        {t.law && <p className="text-xs text-muted-foreground">This term is needed by law, so it can't be taken out.</p>}
      </div>
    </Dialog>
  )
}
