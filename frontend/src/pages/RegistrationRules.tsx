import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Pencil, Plus } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import type { Rule, Rules } from '@/lib/registration'
import { cn } from '@/lib/utils'
import { Dialog, Problem, RegTabs } from '@/pages/Registrations'

type Work = Pick<Rules, 'items' | 'noc' | 'undertaking' | 'basis' | 'rev'>
const EACH: Record<Rule['each'], string> = { once: 'Once', member: 'For each partner, director or owner', signatory: 'For the person who signs', person: 'For each of these people, and the person who signs' }
const TEXT = 'w-full rounded-md border border-border bg-card px-3 py-2 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20'
const EMPTY: Rule = { key: '', name: '', help: '', entities: [], places: [], types: [], each: 'once', only_other: false, must: true, private: false, photo: false, upload: true, paper: null, look: [], start: null, end: null }
const plain = (n: string) => n.replace('{word}', 'firm or company').replace('{person}', 'each person')

/** The lists of documents, kept by the firm. Nothing here changes by itself. */
export function RegistrationRulesPage() {
  const qc = useQueryClient()
  const { data: r, error } = useQuery<Rules>({ queryKey: ['reg-rules'], queryFn: () => api('/api/registrations/rules'), refetchOnWindowFocus: false })
  const [mine, setMine] = useState<Work | null>(null)
  const [at, setAt] = useState<number | 'new' | null>(null)
  const [show, setShow] = useState('')
  const fresh = () => Promise.all([qc.invalidateQueries({ queryKey: ['reg-rules'] }), qc.invalidateQueries({ queryKey: ['registration'] })])
  const save = useMutation({ mutationFn: (x: Omit<Work, 'items'> & { items: Rule[] | null }) => api('/api/registrations/rules', { method: 'PUT', body: x }), onSuccess: async () => { await fresh(); setMine(null) } })
  const checked = useMutation({ mutationFn: () => api('/api/registrations/rules/checked', { method: 'POST' }), onSuccess: fresh })
  useEffect(() => {
    if (!mine) return
    const stay = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stay)
    return () => window.removeEventListener('beforeunload', stay)
  }, [mine])
  if (!r) return error ? <Problem e={error} /> : <p className="text-sm text-muted-foreground">Loading…</p>
  const w: Work = mine ?? { items: r.items, noc: r.noc, undertaking: r.undertaking, basis: r.basis, rev: r.rev }
  const put = (x: Partial<Work>) => setMine({ ...w, ...x })
  const c = r.choices
  const says = (x: Rule) => [x.entities.length ? x.entities.map((e) => c.entities[e]).join(', ') : 'All entities', x.places.length ? x.places.map((p) => c.places![p]).join('; ') : '', x.types.length ? x.types.map((t) => c.types[t]).join(', ') : ''].filter(Boolean).join('. ')
  const [e, p] = show.split(':')
  const seen = w.items.map((x, i) => ({ x, i })).filter(({ x }) => !show || (e === 'entity' ? !x.entities.length || x.entities.includes(p) : !x.places.length || x.places.includes(p)))
  return (
    <div className="mx-auto max-w-6xl space-y-5 pb-16">
      <div><h1 className="text-xl font-semibold">Registration</h1><p className="text-sm text-muted-foreground">Which documents are asked, for each type of entity and place of business. Only firm admins can change this.</p></div>
      <RegTabs at="rules" />
      <Card className={cn(r.overdue && 'border-warning/60 bg-warning/10')}><CardContent className="flex flex-wrap items-center justify-between gap-4 p-5 text-sm">
        <div className="min-w-0 flex-1 basis-80 space-y-2">
          <div><Label>Based on</Label><Input aria-label="Based on" maxLength={300} value={w.basis} onChange={(x) => put({ basis: x.target.value })} /></div>
          <p className="text-muted-foreground">Last checked with the GST Department's circulars on {dmy(r.checked_on)}{r.checked_by && ` by ${r.checked_by}`}. {r.overdue ? <b className="font-medium text-foreground">Please check it again now.</b> : `Check again by ${dmy(r.check_due)}.`}</p>
        </div>
        <div className="flex flex-wrap items-center gap-3"><a href="https://cbic-gst.gov.in/" target="_blank" rel="noopener noreferrer" className="text-primary hover:underline">Open GST circulars</a><Button variant="outline" disabled={checked.isPending} onClick={() => window.confirm('Have you read the latest circulars, and is this list right as of today?') && checked.mutate()}>I have checked it today</Button></div>
        <Problem e={checked.error} />
      </CardContent></Card>

      <Card className="overflow-x-auto">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-border px-5 py-3">
          <h2 className="font-semibold">Documents</h2>
          <div className="flex gap-2">
            <Select aria-label="Show the documents for" className="w-64" value={show} onChange={(x) => setShow(x.target.value)}><option value="">All documents</option><optgroup label="Type of entity">{Object.entries(c.entities).map(([k, t]) => <option key={k} value={`entity:${k}`}>{t}</option>)}</optgroup><optgroup label="Place of business">{Object.entries(c.places!).map(([k, t]) => <option key={k} value={`place:${k}`}>{t}</option>)}</optgroup></Select>
            <Button onClick={() => setAt('new')}><Plus className="h-4 w-4" /> Add a document</Button>
          </div>
        </div>
        <table className="w-full text-sm">
          <thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:px-5 [&>th]:py-2.5 [&>th]:font-medium"><th>Document</th><th>Asked for</th><th>When</th><th><span className="sr-only">Change</span></th></tr></thead>
          <tbody className="divide-y divide-border">
            {seen.map(({ x, i }) => (
              <tr key={x.key} className="[&>td]:px-5 [&>td]:py-3 [&>td]:align-top">
                <td className="w-[42%]"><span className="font-medium">{plain(x.name)}</span>{x.help && <span className="block text-xs text-muted-foreground">{x.help}</span>}</td>
                <td>{says(x)}{x.only_other && <span className="block text-xs text-muted-foreground">Only when someone else signs</span>}</td>
                <td>{x.must ? 'Before applying' : 'Can come later'}{x.start && <span className="block text-xs text-muted-foreground">From {dmy(x.start)}</span>}{x.end && <span className="block text-xs text-muted-foreground">Till {dmy(x.end)}</span>}{x.paper && <Badge className="mt-1">You prepare it</Badge>}</td>
                <td className="text-right"><Button size="sm" variant="outline" aria-label={`Change ${plain(x.name)}`} onClick={() => setAt(i)}><Pencil className="h-3.5 w-3.5" /> Change</Button></td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>

      <Letter title="Owner's consent letter (NOC)" about="The wording of the Department (Annexure VI). Words in { } are filled from Details." value={w.noc} fields={r.fields} onChange={(noc) => put({ noc })} />
      <Letter title="Undertaking, when there is no rent agreement" about="The wording of the Department (Annexure V)." value={w.undertaking} fields={r.fields} onChange={(undertaking) => put({ undertaking })} />
      {r.own && !mine && <button type="button" className="cursor-pointer text-sm text-muted-foreground hover:text-foreground hover:underline" onClick={() => window.confirm("Put back the app's own list of documents? Your changes to the list go away. The letters stay.") && save.mutate({ noc: w.noc, undertaking: w.undertaking, basis: w.basis, rev: w.rev, items: null })}>Go back to the app's own list</button>}
      {mine && (
        <div className="fixed inset-x-0 bottom-0 z-20 flex flex-wrap items-center justify-end gap-3 border-t border-border bg-card px-6 py-3 shadow-lg">
          <Problem e={save.error} /><span className="text-sm text-muted-foreground">Registrations in progress will show what is new. Each one is updated by a person.</span>
          <Button variant="ghost" onClick={() => { setMine(null); save.reset() }}>Undo all</Button><Button disabled={save.isPending} onClick={() => save.mutate(w)}>Save the rules</Button>
        </div>
      )}
      {at !== null && <RuleDialog r={r} rule={at === 'new' ? EMPTY : w.items[at]} close={() => setAt(null)}
        done={(x) => { put({ items: at === 'new' ? [...w.items, { ...x, key: `own_${Date.now().toString(36)}` }] : w.items.map((y, i) => (i === at ? x : y)) }); setAt(null) }}
        remove={at === 'new' ? undefined : () => { put({ items: w.items.filter((_, i) => i !== at) }); setAt(null) }} />}
    </div>
  )
}

function Letter({ title, about, value, fields, onChange }: { title: string; about: string; value: string; fields: Record<string, string>; onChange: (v: string) => void }) {
  const ref = useRef<HTMLTextAreaElement>(null)
  const add = (k: string) => { const t = ref.current; const a = t?.selectionStart ?? value.length; onChange(`${value.slice(0, a)}{${k}}${value.slice(t?.selectionEnd ?? a)}`); t?.focus() }
  return (
    <Card><details><summary className="cursor-pointer px-5 py-4"><span className="font-semibold">{title}</span><span className="ml-2 text-sm text-muted-foreground">{about}</span></summary>
      <div className="space-y-3 border-t border-border p-5">
        <textarea ref={ref} aria-label={title} rows={18} maxLength={6000} value={value} onChange={(e) => onChange(e.target.value)} className={cn(TEXT, 'leading-relaxed')} />
        <div className="flex flex-wrap items-center gap-1.5 text-xs"><span className="text-muted-foreground">Add at the cursor:</span>{Object.entries(fields).map(([k, t]) => <button key={k} type="button" onMouseDown={(e) => e.preventDefault()} onClick={() => add(k)} className="cursor-pointer rounded-full border border-border px-2 py-1 hover:bg-muted">{t}</button>)}</div>
      </div>
    </details></Card>
  )
}

function RuleDialog({ r, rule, close, done, remove }: { r: Rules; rule: Rule; close: () => void; done: (x: Rule) => void; remove?: () => void }) {
  const [x, setX] = useState(rule)
  const put = (y: Partial<Rule>) => setX({ ...x, ...y })
  const c = r.choices
  const many = (label: string, all: string, k: 'entities' | 'places' | 'types' | 'look', o: Record<string, string>) => (
    <fieldset><legend className="mb-1.5 text-xs font-medium text-muted-foreground">{label}. {all}</legend>
      <div className="flex flex-wrap gap-1.5">{Object.entries(o).map(([v, t]) => { const on = x[k].includes(v); return <button key={v} type="button" aria-pressed={on} onClick={() => put({ [k]: on ? x[k].filter((z) => z !== v) : [...x[k], v] })} className={cn('cursor-pointer rounded-md border px-2.5 py-1 text-sm', on ? 'border-primary bg-primary/10 font-medium text-primary' : 'border-border hover:bg-muted')}>{t}</button> })}</div>
    </fieldset>
  )
  const tick = (k: 'must' | 'private' | 'photo' | 'upload' | 'only_other', t: string) => <label className="flex cursor-pointer items-center gap-2 text-sm"><input type="checkbox" checked={x[k]} onChange={(e) => put({ [k]: e.target.checked })} />{t}</label>
  return (
    <Dialog wide title={remove ? 'Change a document' : 'Add a document'} close={close}>
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); done({ ...x, name: x.name.trim(), help: x.help.trim() }) }}>
        <div><Label>Document</Label><Input aria-label="Document" required minLength={2} maxLength={150} value={x.name} onChange={(e) => put({ name: e.target.value })} />{/[{]/.test(x.name) && <p className="mt-1 text-xs text-muted-foreground">{'{word}'} becomes firm, company or trust. {'{person}'} becomes the person's name.</p>}</div>
        <div><Label hint="optional">What to tell the client</Label><textarea aria-label="What to tell the client" rows={2} maxLength={400} value={x.help} onChange={(e) => put({ help: e.target.value })} className={TEXT} /></div>
        {many('Type of entity', 'None chosen means all', 'entities', c.entities)}
        {many('Place of business', 'None chosen means all', 'places', c.places!)}
        {many('Type of registration', 'None chosen means all', 'types', c.types)}
        <div className="grid gap-4 sm:grid-cols-3">
          <div><Label>How many</Label><Select aria-label="How many" value={x.each} onChange={(e) => put({ each: e.target.value as Rule['each'] })}>{Object.entries(EACH).map(([k, t]) => <option key={k} value={k}>{t}</option>)}</Select></div>
          <div><Label hint="optional">Asked from</Label><Input type="date" aria-label="Asked from" value={x.start ?? ''} onChange={(e) => put({ start: e.target.value || null })} /></div>
          <div><Label hint="optional">Asked till</Label><Input type="date" aria-label="Asked till" value={x.end ?? ''} onChange={(e) => put({ end: e.target.value || null })} /></div>
        </div>
        <div className="grid gap-2 sm:grid-cols-2">{tick('must', 'Needed before applying')}{tick('upload', 'Uploaded on the GST portal')}{tick('photo', 'It is a photo of a person')}{tick('private', 'Private, like an Aadhaar')}{tick('only_other', 'Only when someone else signs')}</div>
        {many('The app compares', 'Choose what it should look for', 'look', c.looks!)}
        {x.paper && <p className="text-sm text-muted-foreground">Your team prepares this one: {c.papers![x.paper]}.</p>}
        <div className="flex flex-wrap gap-2 border-t border-border pt-4"><Button>{remove ? 'Keep the change' : 'Add it'}</Button><Button type="button" variant="ghost" onClick={close}>Cancel</Button>{remove && <Button type="button" variant="danger" className="ml-auto" onClick={remove}>Stop asking for it</Button>}</div>
      </form>
    </Dialog>
  )
}
