import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Lock, Paperclip, Pencil, Trash2, Upload } from 'lucide-react'
import { useCallback, useRef, useState, type ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { today, type Due, type Edit, type Gone, type Paper, type Person, type RocList } from '@/lib/roc'
import { cn } from '@/lib/utils'
import { Dialog } from '../Registrations'
import { Refused, TH } from '../payroll/shared'

/** Everything read from the record is read again. */
export function useFresh() {
  const qc = useQueryClient()
  return () => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('roc') })
}
/** Super Admins of the work tracker are firm admins here. Only they take back or delete what is done. */
export const useSuper = () => { const { me } = useAuth(); return !!me && me.user.role !== 'member' }
export const useSave = () => useMutation({ mutationFn: ({ url, name }: { url: string; name: string }) => download(url, name) })

export const Field = ({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) => <label className={cn('block space-y-1', wide && 'sm:col-span-2')}><span className="block text-xs font-medium text-muted-foreground">{label}</span>{children}</label>
export const AREA = 'w-full rounded-md border border-border bg-card px-3 py-2 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20'
export const Lines = ({ rows }: { rows: [string, ReactNode][] }) => <dl className="divide-y divide-border text-sm">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-6 py-2"><dt className="shrink-0 text-muted-foreground">{k}</dt><dd className="min-w-0 break-words text-right font-medium">{v || <span className="font-normal text-muted-foreground">Not typed</span>}</dd></div>)}</dl>

export function Tabs<T extends string>({ tabs, at, go, label }: { tabs: readonly (readonly [T, string])[]; at: T; go: (t: T) => void; label: string }) {
  return <nav aria-label={label} className="flex gap-1 overflow-x-auto border-b border-border">{tabs.map(([k, l]) => <button key={k} type="button" aria-current={at === k ? 'page' : undefined} onClick={() => go(k)} className={cn('-mb-px cursor-pointer whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', at === k ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{l}</button>)}</nav>
}

export function Table({ heads, rows, empty, right = [] }: { heads: string[]; rows: ReactNode[][]; empty: string; right?: number[] }) {
  if (!rows.length) return <Card><CardContent className="p-8 text-center text-sm text-muted-foreground">{empty}</CardContent></Card>
  return (
    <Card className="relative overflow-x-auto"><table className="w-full text-sm">
      <thead><tr className={TH}>{heads.map((h, i) => <th key={i} className={right.includes(i) ? 'text-right' : ''}>{h || <span className="sr-only">Actions</span>}</th>)}</tr></thead>
      <tbody className="divide-y divide-border">{rows.map((r, i) => <tr key={i} className="[&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">{r.map((c, j) => <td key={j} className={right.includes(j) ? 'text-right tabular-nums' : ''}>{c}</td>)}</tr>)}</tbody>
    </table></Card>
  )
}

/** Shareholders, directors or partners as they stood on a day. */
export function ListOn({ cid, name, what, title, start, drop }: { drop?: boolean; cid: number; name: string; what: 'holders' | 'directors' | 'partners'; title: string; start: string }) {
  const [on, setOn] = useState(today())
  const { data, error } = useQuery<RocList>({ queryKey: ['roc-list', cid, what, on], queryFn: () => api(`/api/roc/clients/${cid}/lists/${what}?on=${on}`), enabled: !!on, placeholderData: (x, q) => (q?.queryKey[1] === cid ? x : undefined) })
  const get = useSave()
  const num = ['Shares', 'Holding', 'Contribution ₹', 'Profit share']
  const right = data?.heads.map((h, i) => (num.includes(h) ? i : -1)).filter((i) => i >= 0) ?? []
  return (
    <section className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3"><h2 className="font-semibold">{title}</h2>
        <div className="flex items-center gap-2 text-sm"><label className="flex items-center gap-2 whitespace-nowrap">As on <Input type="date" className="w-40" min={start} max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></label>
          {(['pdf', 'xlsx'] as const).map((k) => <Button key={k} variant="outline" disabled={!on || !data?.rows.length || get.isPending} onClick={() => get.mutate({ url: `/api/roc/clients/${cid}/lists/${what}/file.${k}?on=${on}`, name: `${title} ${name} ${on}.${k}` })}>{k === 'pdf' && <Download className="h-4 w-4" />} {k === 'pdf' ? 'PDF' : 'Excel'}</Button>)}</div></div>
      <Refused e={(error ?? get.error) as Error | null} />
      {data && <Table heads={drop ? [...data.heads, ''] : data.heads} rows={[...data.rows.map((r, i) => (drop ? [...r, <div className="text-right"><DeletePerson cid={cid} what="holders" pid={data.who[i]} name={r[1]} /></div>] : r)), ...(data.total && data.rows.length ? [(drop ? [...data.heads, ''] : data.heads).map((h, i) => <strong key={i}>{i === 1 ? 'Total' : h === 'Shares' ? data.total : ''}</strong>)] : [])]} right={right} empty="Nobody on this day." />}
    </section>
  )
}

export function Papers({ files, canDrop }: { files: Paper[]; canDrop: boolean }) {
  const fresh = useFresh()
  const get = useSave()
  const drop = useMutation({ mutationFn: (id: number) => api(`/api/roc/files/${id}`, { method: 'DELETE' }), onSuccess: fresh })
  const [sure, setSure] = useState<Paper | null>(null)
  if (!files.length) return null
  return (
    <div className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs">
      {files.map((f) => <span key={f.id} className="inline-flex items-center gap-1"><Paperclip className="h-3 w-3 text-muted-foreground" /><button type="button" className="cursor-pointer text-primary hover:underline" title={`Added by ${f.by} on ${dmy(f.at)}`} onClick={() => get.mutate({ url: `/api/roc/files/${f.id}`, name: f.name })}>{f.name}</button>
        {canDrop && <button type="button" aria-label={`Remove ${f.name}`} className="cursor-pointer p-0.5 text-muted-foreground hover:text-danger" onClick={() => setSure(f)}><Trash2 className="h-3 w-3" /></button>}</span>)}
      <Refused e={(get.error ?? drop.error) as Error | null} />
      {sure && <Dialog title="Remove this file?" close={() => setSure(null)}><p className="text-sm">{sure.name} is deleted for good.</p><div className="mt-4 flex justify-end"><Button variant="danger" onClick={() => { drop.mutate(sure.id); setSure(null) }}>Remove the file</Button></div></Dialog>}
    </div>
  )
}

/** Deletes a work. Once it is done only a Super Admin can, and others see that it is locked. */
export function Remove({ of, what, url, info, after, small, children }: { of: Gone; what: string; url: string; info: ReactNode; after?: () => void; small?: boolean; children?: ReactNode }) {
  const fresh = useFresh()
  const [ask, setAsk] = useState(false)
  const [reason, setReason] = useState('')
  const go = useMutation({ mutationFn: () => api(url, { method: 'DELETE', body: { reason } }), onSuccess: async () => { setAsk(false); after?.(); await fresh() } })
  const locked = 'Done and locked. Only a Super Admin can delete it.'
  if (!of.may) return of.done ? <span title={locked} className="inline-flex h-8 items-center gap-1.5 whitespace-nowrap px-2 text-xs text-muted-foreground"><Lock aria-label={small ? locked : undefined} className="h-3.5 w-3.5" />{!small && 'Done and locked'}</span> : null
  const open = () => { go.reset(); setReason(''); setAsk(true) }
  return <>{small ? <Button size="icon" variant="ghost" className="h-8 w-8" aria-label={`Delete ${what}`} title="Delete" onClick={open}><Trash2 className="h-4 w-4" /></Button> : <Button variant="outline" onClick={open}><Trash2 className="h-4 w-4" /> Delete</Button>}
    {ask && <Dialog title={`Delete ${what}?`} close={() => setAsk(false)}><form className="space-y-4 whitespace-normal text-left text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
      {of.done && <p className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2"><Lock className="mt-0.5 h-4 w-4 shrink-0" /> This is done. You can delete it because you are a Super Admin.</p>}<p>{info}</p>{children}
      {of.reason && <Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>}
      <Refused e={go.error as Error | null} /><div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={() => setAsk(false)}>Keep it</Button><Button variant="danger" disabled={go.isPending}>{go.isPending ? 'Deleting…' : 'Delete'}</Button></div></form></Dialog>}</>
}
/** A director or shareholder typed or fetched by mistake. A Super Admin sees what goes with it; the others are sent to their reporting partner. */
export function DeletePerson({ cid, what, pid, name }: { cid: number; what: 'directors' | 'holders'; pid: number; name: string }) {
  const fresh = useFresh()
  const boss = useSuper()
  const [ask, setAsk] = useState(false)
  const [reason, setReason] = useState('')
  const url = `/api/roc/clients/${cid}/remove/${what}/${pid}`
  const look = useQuery<{ entries: { on: string; title: string; more: string }[] }>({ queryKey: ['roc-remove', cid, what, pid], queryFn: () => api(url), enabled: ask && boss, gcTime: 0, staleTime: 0, retry: false })
  const go = useMutation({ mutationFn: () => api(url, { method: 'DELETE', body: { reason } }), onSuccess: async () => { setAsk(false); await fresh() } })
  const close = () => setAsk(false)
  const as = what === 'directors' ? 'director' : 'shareholder'
  return <><Button size="sm" variant="ghost" aria-label={`Delete ${as} ${name}`} onClick={() => { go.reset(); setReason(''); setAsk(true) }}><Trash2 className="h-4 w-4" /> Delete</Button>
    {ask && !boss && <Dialog title="Contact your reporting partner" close={close}><p className="whitespace-normal text-left text-sm">This is recorded in the register. Contact your reporting partner to delete it.</p><div className="mt-4 flex justify-end"><Button onClick={close}>OK</Button></div></Dialog>}
    {ask && boss && <Dialog title={`Delete ${as} ${name}?`} close={close}><form className="space-y-4 whitespace-normal text-left text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
      <p>Use this when the {as} was recorded by mistake. {what === 'directors' ? 'For a director who left, use A director leaves, so that the register shows the last day.' : 'For a shareholder who sold or gave the shares, record the transfer, so that the register shows who has them now.'}</p>
      <Refused e={look.error as Error | null} />
      {look.data && <><div><p className="font-medium">These entries are cancelled:</p><ul className="mt-1 list-disc space-y-1 pl-5">{look.data.entries.map((e, i) => <li key={i}>{e.title}, {dmy(e.on)}{e.more && `. ${e.more}`}</li>)}</ul></div>
        <p className="text-muted-foreground">They stop counting, and stay in the register as cancelled, with your reason. The name stays under People.</p>
        <Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field></>}
      <Refused e={go.error as Error | null} /><div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={close}>Keep it</Button>{look.data && <Button variant="danger" disabled={go.isPending}>{go.isPending ? 'Deleting…' : 'Delete'}</Button>}</div></form></Dialog>}</>
}

/** Editing what is passed: the reason is given first, and goes with what is saved. `round` starts a form anew. */
export function useEditing() {
  const [v, setV] = useState({ why: '', round: 0 })
  const start = useCallback((why: string) => setV((x) => ({ why, round: x.round + 1 })), [])
  return { ...v, start, stop: () => setV((x) => ({ why: '', round: x.round + 1 })), end: () => setV((x) => ({ ...x, why: '' })) }
}
export type Editing = ReturnType<typeof useEditing>

/** What is passed is edited by a Super Admin. The others are sent to their reporting partner. */
export function EditPassed({ go }: { go: (why: string) => void }) {
  const boss = useSuper()
  const [ask, setAsk] = useState(false)
  const [why, setWhy] = useState('')
  const close = () => setAsk(false)
  return <><Button variant="outline" onClick={() => { setWhy(''); setAsk(true) }}><Pencil className="h-4 w-4" /> Edit</Button>
    {ask && !boss && <Dialog title="Contact your reporting partner" close={close}><p className="text-sm">This is passed and recorded. Contact your reporting partner to edit this.</p><div className="mt-4 flex justify-end"><Button onClick={close}>OK</Button></div></Dialog>}
    {ask && boss && <Dialog title="Edit what is passed?" close={close}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); close(); go(why.trim()) }}>
      <p>You can edit it because you are a Super Admin. The minutes and papers follow what you change. If the company record changes, the old entry stays there as cancelled, with your reason.</p>
      <p className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2">Signed papers and filed forms do not change. If they say something else after this, sign or file them again.</p>
      <Field label="Reason"><Input required minLength={3} maxLength={500} value={why} onChange={(e) => setWhy(e.target.value)} /></Field>
      <div className="flex justify-end gap-2"><Button type="button" variant="outline" onClick={close}>Cancel</Button><Button disabled={why.trim().length < 3}>Start editing</Button></div></form></Dialog>}</>
}

/** While it is edited, and who edited it last. */
export function EditLine({ edit, of, stop }: { edit?: Editing; of: Edit | null; stop?: () => void }) {
  if (edit?.why) return <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-2.5 text-sm"><p>You are editing what is passed. Reason: {edit.why}</p><Button type="button" size="sm" variant="outline" onClick={() => { edit.stop(); stop?.() }}>Stop editing</Button></div>
  return of && <p className="text-xs text-muted-foreground">Edited by {of.by} on {dmy(of.at)}. Reason: {of.why}</p>
}
export const YEAR_GONE = 'What was typed for the year, its signed papers and the marks of its forms are deleted for good. Meetings that were held stay in the company record. A meeting not held yet is deleted too.'
export const gone = (of: Gone) => of.reason ? 'Its entries in the registers are cancelled with your reason, and stay to be seen there. Its signed papers are deleted for good. The minutes of a meeting already held keep their words.' : 'What was typed is deleted for good, and it leaves the agenda of its meetings.'

export function AddPaper({ url, label = 'Add signed paper' }: { url: string; label?: string }) {
  const ref = useRef<HTMLInputElement>(null)
  const fresh = useFresh()
  const go = useMutation({ mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api(url, { form }) }, onSuccess: fresh })
  return <><input ref={ref} type="file" className="hidden" aria-label={label} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) go.mutate(f) }} /><Button size="sm" variant="ghost" disabled={go.isPending} onClick={() => ref.current?.click()}><Upload className="h-3.5 w-3.5" /> {go.isPending ? 'Saving…' : label}</Button><Refused e={go.error as Error | null} /></>
}

const P_FIELDS: [keyof Person, string, ('date' | 'long')?][] = [['din', 'DIN or DPIN'], ['pan', 'PAN'], ['father', "Father's, mother's or spouse's name"], ['dob', 'Date of birth', 'date'], ['occupation', 'Occupation'], ['nationality', 'Nationality'], ['email', 'Email'], ['mobile', 'Mobile'], ['address', 'Address', 'long'],
  ['folio', 'Folio. Left empty, the app gives the next one'], ['joint', 'Joint holders, if any'], ['nominee', 'Nominee, name and address'], ['nominee_on', 'Date of nomination', 'date'], ['former', 'Former name, if any'], ['guardian', 'Guardian, for a minor'], ['others', 'Offices held in other companies', 'long']]
const B_FIELDS: typeof P_FIELDS = [['cin', 'CIN or registration number'], ['pan', 'PAN'], ['nationality', 'Country'], ['email', 'Email'], ['mobile', 'Phone'], ['address', 'Registered office', 'long'], ['folio', 'Folio. Left empty, the app gives the next one']]

/** Details of a shareholder, director or partner. */
export function PersonForm({ cid, person, close, saved, drop }: { cid: number; person?: Person; close: () => void; saved?: (id: number) => void; drop?: boolean }) {
  const fresh = useFresh()
  const [f, setF] = useState<Record<string, string>>(() => ({ name: '', kind: 'person', ...Object.fromEntries(P_FIELDS.concat(B_FIELDS).map(([k]) => [k, String(person?.[k] ?? '')])), ...(person && { name: person.name, kind: person.kind === 'body' ? 'body' : 'person' }) }))
  const set = (k: string, v: string) => setF((x) => ({ ...x, [k]: v }))
  const save = useMutation({
    mutationFn: () => api<{ id: number }>(person ? `/api/roc/people/${person.id}` : `/api/roc/clients/${cid}/people`, { method: person ? 'PUT' : 'POST', body: { ...f, pan: f.pan.trim(), din: f.din.trim(), dob: f.dob || null, nominee_on: f.nominee_on || null } }),
    onSuccess: async (r) => { await fresh(); saved?.(r.id); close() },
  })
  const del = useMutation({ mutationFn: () => api(`/api/roc/people/${person!.id}`, { method: 'DELETE' }), onSuccess: async () => { await fresh(); close() } })
  return (
    <Dialog wide title={person ? person.name : 'Add a person or company'} close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Name"><Input required maxLength={200} value={f.name} onChange={(e) => set('name', e.target.value)} /></Field>
          <Field label="Person or company"><Select value={f.kind} onChange={(e) => set('kind', e.target.value)}><option value="person">Person</option><option value="body">Company, LLP or other body</option></Select></Field>
          {(f.kind === 'body' ? B_FIELDS : P_FIELDS).map(([k, l, t]) => <Field key={k} label={l} wide={t === 'long'}>{t === 'long' ? <textarea rows={2} className={AREA} value={f[k]} onChange={(e) => set(k, e.target.value)} /> : <Input type={t === 'date' ? 'date' : k === 'email' ? 'email' : 'text'} max={t === 'date' ? today() : undefined} className={k === 'pan' ? 'uppercase' : ''} value={f[k]} onChange={(e) => set(k, e.target.value)} />}</Field>)}
        </div>
        <Refused e={(save.error ?? del.error) as Error | null} />
        <div className="flex justify-between gap-2">{person && drop && !person.used ? <Button type="button" variant="danger" disabled={del.isPending} onClick={() => del.mutate()}>Delete</Button> : <span />}<Button disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</Button></div>
      </form>
    </Dialog>
  )
}

export const WHEN: Record<Due['state'], { tone: 'low' | 'medium' | 'neutral' | 'high'; text: string }> = { overdue: { tone: 'low', text: 'Overdue' }, soon: { tone: 'medium', text: 'Due in 30 days' }, later: { tone: 'neutral', text: 'Later' }, done: { tone: 'high', text: 'Done' } }
