import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ArrowLeft, Download, FileUp, Trash2, TriangleAlert } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { Area } from '@/components/proposals/bits'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { LETTER, usePayroll, type Employee, type EmployeeRow, type Letter, type LetterField, type LetterShown, type Part, type PaySettings } from '@/lib/payroll'
import { money } from '@/lib/utils'
import { Dialog, Problem } from '../Registrations'
import { Parts } from './Employee'
import { Tick } from './Employees'
import { State } from './Letters'
import { Head, PayrollOf, Refused, Said } from './shared'

export const PayLetterPage = () => <PayrollOf><Loaded /></PayrollOf>
const PAPER = 'px-6 py-7 text-sm leading-relaxed sm:px-10 [&_h3]:mb-2 [&_h3]:mt-5 [&_h3]:font-semibold [&_li]:mb-1.5 [&_ol]:mb-3 [&_ol]:list-decimal [&_ol]:pl-6 [&_p]:mb-3 [&_table]:my-3 [&_table]:w-full [&_td]:border [&_td]:border-border [&_td]:px-2.5 [&_td]:py-1.5 [&_th]:border [&_th]:border-border [&_th]:px-2.5 [&_th]:py-1.5 [&_th]:text-left [&_th]:font-medium'

function Loaded() {
  const { id } = useParams()
  const { cid } = usePayroll()
  // Never from an earlier visit: the form starts from it, and an old copy would be saved over newer words.
  const one = useQuery<Letter>({ queryKey: ['pay-letter', id], queryFn: () => api(`/api/payroll/letters/${id}`), gcTime: 0 })
  const settings = useQuery<PaySettings>({ queryKey: ['pay-settings', cid], queryFn: () => api(`/api/payroll/clients/${cid}/settings`) })
  const back = <Link to="/payroll/letters" className="inline-flex items-center gap-1 text-sm text-primary hover:underline"><ArrowLeft className="h-3.5 w-3.5" /> Letters</Link>
  if (one.error || settings.error) return <div className="space-y-3">{back}<Refused e={one.error ?? settings.error} /></div>
  if (!one.data || !settings.data) return <p className="text-sm text-muted-foreground">Loading…</p>
  if (one.data.client_id !== cid) return <div className="space-y-3">{back}<p className="text-sm">This letter is of another company. Open the list to see the letters of the company chosen above.</p></div>
  return <div className="mx-auto max-w-6xl space-y-5">{back}{one.data.status === 'draft' ? <Draft key={id} x={one.data} settings={settings.data} /> : <Given x={one.data} settings={settings.data} />}</div>
}

/** Made on the server from the company's wording; everything typed is escaped there. */
const Paper = ({ x, own }: { x: LetterShown; own: boolean }) => (
  <Card className="min-w-0 overflow-x-auto">
    {own && <p className="border-b border-border bg-muted/50 px-4 py-2.5 text-xs text-muted-foreground">Made from your own Word template. Only the words show here. Your logo, letterhead and layout are in the Word file. For a PDF, open it in Word and choose Save As, PDF.</p>}
    <div className={PAPER}>
      {x.logo && <img src={x.logo} alt="Logo of the company" className="mb-2 max-h-16 max-w-56" />}
      {x.lead.length > 0 && <div className="mb-4 border-b-2 border-primary pb-3"><p className="!mb-0 text-lg font-semibold">{x.lead[0]}</p>{x.lead.slice(1).map((l) => <p key={l} className="!mb-0 text-xs text-muted-foreground">{l}</p>)}</div>}
      <div dangerouslySetInnerHTML={{ __html: x.html }} />
    </div>
  </Card>
)

function Draft({ x, settings }: { x: Letter; settings: PaySettings }) {
  const { prepare } = usePayroll()
  const qc = useQueryClient()
  const nav = useNavigate()
  const [f, setF] = useState<Record<string, string>>(() => Object.fromEntries(x.fields.filter((k) => k.kind !== 'parts').map((k) => [k.key, x.data[k.key] ?? ''])))
  const [parts, setParts] = useState<Part[]>(x.data.parts?.length ? x.data.parts : [{ kind: 'basic', name: 'Basic', amount: 0 }, { kind: 'hra', name: 'House rent allowance', amount: 0 }])
  const [pay, setPay] = useState<boolean>(x.data.change_pay ?? true)
  const [said, setSaid] = useState('')
  const [drop, setDrop] = useState(false)
  const [sure, setSure] = useState(false)
  const body = JSON.stringify({ text: f, parts: parts.filter((p) => p.name.trim()), change_pay: pay })
  const [saved, setSaved] = useState(body)
  const [calm, setCalm] = useState(body)
  useEffect(() => { const t = setTimeout(() => setCalm(body), 400); return () => clearTimeout(t) }, [body])
  const { data: seen, error: wrong } = useQuery<LetterShown>({ queryKey: ['try-letter', x.id, calm], queryFn: () => api(`/api/payroll/letters/${x.id}/preview`, { body: JSON.parse(calm) }), placeholderData: (o) => o ?? x, retry: false, staleTime: 0 })
  const keep = async () => { if (prepare && body !== saved) { await api(`/api/payroll/letters/${x.id}`, { method: 'PUT', body: JSON.parse(body) }); setSaved(body); void qc.invalidateQueries({ queryKey: ['pay-letters'] }) } }
  /** What is typed is kept before the page is left to fill something in elsewhere. */
  const away = useMutation({ mutationFn: async (to: string) => { await keep(); return to }, onSuccess: (to) => nav(to) })
  const go = (to: string, text: string, cls = 'cursor-pointer text-left text-primary underline') => <button type="button" className={cls} onClick={() => away.mutate(to)}>{text}</button>
  const save = useMutation({ mutationFn: keep, onSuccess: () => setSaid('Saved.') })
  const file = useMutation({ mutationFn: async (ext: string) => { await keep(); await download(`/api/payroll/letters/${x.id}/file.${ext}`, `${`${LETTER[x.kind]} ${f.name || x.name}`.trim()}.${ext}`) } })
  const give = useMutation({ mutationFn: async () => { await keep(); return api<{ say: string }>(`/api/payroll/letters/${x.id}/given`, { method: 'POST' }) },
    onSuccess: async (r) => { if (r.say) sessionStorage.setItem(`letter-${x.id}`, r.say); await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }) } })
  const del = useMutation({ mutationFn: () => api(`/api/payroll/letters/${x.id}`, { method: 'DELETE' }), onSuccess: () => { void qc.invalidateQueries({ queryKey: ['pay-letters'] }); nav('/payroll/letters') } })
  const put = (k: string, v: string) => { setF({ ...f, [k]: v }); setSaid('') }
  const box = (k: LetterField) => {
    if (k.kind === 'parts' || (k.key === 'until' && f.job !== 'Fixed term')) return null
    const p = { 'aria-label': k.label, value: f[k.key], onChange: (e: { target: { value: string } }) => put(k.key, e.target.value) }
    return <div key={k.key} className={k.kind === 'long' || ['name', 'reason', 'parent'].includes(k.key) ? 'sm:col-span-2' : ''}><Label hint={k.hint || (k.need ? undefined : 'if any')}>{k.label}</Label>
      {k.kind === 'select' ? <Select {...p}><option value="">Choose</option>{k.options!.map((o) => <option key={o}>{o}</option>)}</Select> : k.kind === 'long' ? <Area rows={3} {...p} /> : <Input type={k.kind === 'text' ? 'text' : k.kind} {...p} />}</div>
  }
  const missing = seen?.missing ?? []
  const facts: [string, string | undefined][] = [['Name', x.who.name], ['Post', x.who.designation], ['Date of birth', x.who.dob ? dmy(x.who.dob) : ''], ['Joined on', x.who.joined && dmy(x.who.joined)], ['Works in', x.who.state],
    ['Total pay a month', x.who.parts?.length ? money(x.who.parts.reduce((a, p) => a + p.amount, 0)) : ''], ...(x.kind === 'appointment' ? [['PF and ESI', x.who.pf && x.who.esi ? 'Both apply' : x.who.pf ? 'Only PF' : x.who.esi ? 'Only ESI' : 'None'] as [string, string]] : [])]
  return (
    <>
      <Head title={`${LETTER[x.kind]}${f.name || x.name ? `, ${f.name || x.name}` : ''}`} about={`${x.ref}. ${x.kind === 'offer' ? 'Type the details, and the letter fills in beside them.' : x.kind === 'promotion' ? 'Type the new post and pay. The letter shows old and new side by side.' : 'The person and the pay come from Payroll.'}`}>
        {prepare && <Button variant="ghost" onClick={() => setDrop(true)}><Trash2 className="h-4 w-4" /> Delete</Button>}
        {(x.own ? ['docx'] : ['docx', 'pdf']).map((e) => <Button key={e} variant="outline" disabled={file.isPending} onClick={() => file.mutate(e)}><Download className="h-4 w-4" /> {e === 'pdf' ? 'PDF' : 'Word'}</Button>)}
        {prepare && <><Button variant="outline" disabled={save.isPending || body === saved} onClick={() => save.mutate()}>Save</Button><Button disabled={give.isPending || missing.length > 0} onClick={() => setSure(true)}>Mark as given</Button></>}
      </Head>
      <Said text={body === saved ? said : ''} /><Refused e={save.error ?? away.error ?? file.error ?? wrong} />
      <div className="grid items-start gap-5 lg:grid-cols-[26rem_minmax(0,1fr)]">
        <div className="min-w-0 space-y-5">
          {missing.length > 0 && <div className="flex gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3 text-sm"><TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" /><div><p className="font-medium">{missing.length === 1 ? '1 detail is missing' : `${missing.length} details are missing`}</p><ul className="mt-1 text-xs">{missing.map((m) => <li key={m}>{m.includes('(under Company settings)') ? go('/payroll/employees', m) : m.includes('(under Wording') ? go('/payroll/letters/wording', m) : m.includes('(under Employees)') ? go(`/payroll/employees/${x.employee_id}`, m) : m}</li>)}</ul></div></div>}
          {x.kind !== 'offer' && <Card><CardHeader><CardTitle>From Payroll</CardTitle>{go(`/payroll/employees/${x.employee_id}`, 'Change under Employees', 'cursor-pointer text-xs text-primary hover:underline')}</CardHeader>
            <CardContent className="space-y-1.5 text-sm">{facts.map(([k, v]) => <div key={k} className="flex justify-between gap-3"><span className="text-muted-foreground">{k}</span><span className="text-right">{v || 'Not entered'}</span></div>)}</CardContent></Card>}
          <Card><CardHeader><CardTitle>{x.kind === 'offer' ? 'The offer' : x.kind === 'promotion' ? 'What changes' : 'Only for this letter'}</CardTitle></CardHeader>
            <CardContent><fieldset disabled={!prepare} className="grid gap-4 sm:grid-cols-2">{x.fields.map(box)}</fieldset></CardContent></Card>
          {x.fields.filter((k) => k.kind === 'parts').map((k) => <Card key={k.key}><CardHeader><CardTitle>{k.label}</CardTitle></CardHeader><CardContent><fieldset disabled={!prepare} className="overflow-x-auto"><Parts parts={parts} set={(p) => { setParts(p); setSaid('') }} kinds={settings.part_kinds} narrow /></fieldset></CardContent></Card>)}
          {x.kind === 'promotion' && <Card><CardContent className="pt-4"><Tick on={pay} set={(v) => { setPay(v); setSaid('') }} disabled={!prepare} about="When you press Mark as given, Payroll pays the new salary from that date. Approved months do not change.">Also change the post and salary in Payroll</Tick></CardContent></Card>}
        </div>
        <Paper x={seen ?? x} own={x.own} />
      </div>
      {sure && <Dialog title="Mark this letter as given?" close={() => setSure(false)}><div className="space-y-4 text-sm"><p>After this, the words of the letter do not change any more.{x.kind === 'promotion' && pay && f.from && ` Payroll pays ${money(parts.reduce((a, p) => a + p.amount, 0))} a month from ${dmy(f.from)}, as ${f.new_designation}.`}</p><Problem e={give.error} /><div className="flex gap-2"><Button disabled={give.isPending} onClick={() => give.mutate()}>Mark as given</Button><Button variant="ghost" onClick={() => setSure(false)}>Cancel</Button></div></div></Dialog>}
      {drop && <Dialog title="Delete this draft?" close={() => setDrop(false)}><div className="space-y-4 text-sm"><p>The letter is removed. The employee stays as they are.</p><Problem e={del.error} /><div className="flex gap-2"><Button variant="danger" disabled={del.isPending} onClick={() => del.mutate()}>Delete</Button><Button variant="ghost" onClick={() => setDrop(false)}>Cancel</Button></div></div></Dialog>}
    </>
  )
}

function Given({ x, settings }: { x: Letter; settings: PaySettings }) {
  const { prepare } = usePayroll()
  const qc = useQueryClient()
  const nav = useNavigate()
  const pick = useRef<HTMLInputElement>(null)
  const [join, setJoin] = useState(false)
  const [note] = useState(() => sessionStorage.getItem(`letter-${x.id}`) ?? '')
  useEffect(() => () => sessionStorage.removeItem(`letter-${x.id}`), [x.id])
  const fresh = () => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') })
  const act = useMutation({ mutationFn: ([path, body]: [string, object?]) => api(`/api/payroll/letters/${x.id}/${path}`, { method: 'POST', ...(body ? { body } : {}) }), onSuccess: fresh })
  const up = useMutation({ mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api(`/api/payroll/letters/${x.id}/signed`, { form }) }, onSuccess: fresh })
  const del = useMutation({ mutationFn: () => api(`/api/payroll/letters/${x.id}`, { method: 'DELETE' }), onSuccess: () => { void fresh(); nav('/payroll/letters') } })
  const paper = x.status === 'paper'
  const offer = x.kind === 'offer' && !x.employee_id
  return (
    <>
      <Head title={`${LETTER[x.kind]}, ${x.name}`} about={paper ? 'Given on paper, outside the app.' : `${x.ref}. Marked as given on ${dmy(x.given_at!)}.`}>
        {!paper && (x.own ? ['docx'] : ['docx', 'pdf']).map((e) => <Button key={e} variant="outline" onClick={() => void download(`/api/payroll/letters/${x.id}/file.${e}`, `${LETTER[x.kind]} ${x.name}.${e}`)}><Download className="h-4 w-4" /> {e === 'pdf' ? 'PDF' : 'Word'}</Button>)}
      </Head>
      {note && <p role="status" className="rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">{note}</p>}
      <Refused e={act.error ?? up.error ?? del.error} />
      <div className="grid items-start gap-5 lg:grid-cols-[20rem_minmax(0,1fr)]">
        <Card><CardHeader><CardTitle>Now</CardTitle><State x={{ ...x, missing: 0 }} /></CardHeader>
          <CardContent className="space-y-3 text-sm">
            {x.changed_pay && <p>The post and salary in Payroll were changed with this letter.</p>}
            {offer && prepare && <><p className="text-muted-foreground">What did the person say?</p><div className="flex flex-wrap gap-2"><Button size="sm" variant={x.status === 'accepted' ? 'default' : 'outline'} aria-pressed={x.status === 'accepted'} disabled={act.isPending} onClick={() => act.mutate(['answer', { accepted: true }])}>Accepted</Button><Button size="sm" variant={x.status === 'declined' ? 'default' : 'outline'} aria-pressed={x.status === 'declined'} disabled={act.isPending} onClick={() => act.mutate(['answer', { accepted: false }])}>Not accepted</Button></div></>}
            {offer && prepare && x.status === 'accepted' && <Button onClick={() => setJoin(true)}>Add as employee</Button>}
            {x.employee_id && <Link to={`/payroll/employees/${x.employee_id}`} className="block text-primary hover:underline">Open {x.name} under Employees</Link>}
            {x.signed && <button type="button" className="flex cursor-pointer items-center gap-1.5 text-left text-primary hover:underline" onClick={() => void download(`/api/payroll/letters/${x.id}/signed`, x.signed!)}><Download className="h-4 w-4 shrink-0" /> {x.signed}</button>}
            {prepare && <><input ref={pick} type="file" accept=".pdf,.jpg,.jpeg,.png" className="hidden" aria-label="Signed copy" onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) up.mutate(f) }} />
              <Button variant="outline" disabled={up.isPending} onClick={() => pick.current?.click()}><FileUp className="h-4 w-4" /> {up.isPending ? 'Saving…' : x.signed ? 'Replace the signed copy' : 'Add the signed copy'}</Button></>}
            {prepare && !paper && !x.signed && !x.changed_pay && !(x.kind === 'offer' && x.employee_id) && <button type="button" className="block cursor-pointer text-xs text-muted-foreground hover:underline" onClick={() => act.mutate(['reopen'])}>Marked by mistake? Open it again</button>}
            {prepare && paper && <button type="button" className="block cursor-pointer text-xs text-muted-foreground hover:underline" onClick={() => { if (window.confirm(`Remove this note${x.signed ? ' and its signed copy' : ''}?`)) del.mutate() }}>Remove this note</button>}
          </CardContent></Card>
        {paper ? <Card><CardContent className="p-8 text-center text-sm text-muted-foreground">The letter itself is not in the app. Add a scan or photo of the signed copy to keep it here.</CardContent></Card> : <Paper x={x} own={x.own} />}
      </div>
      {join && <Join x={x} settings={settings} close={() => setJoin(false)} />}
    </>
  )
}

function Join({ x, settings, close }: { x: Letter; settings: PaySettings; close: () => void }) {
  const { cid } = usePayroll()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [code, setCode] = useState('')
  const [state, setState] = useState(settings.state)
  const { data: people } = useQuery<EmployeeRow[]>({ queryKey: ['pay-employees', cid], queryFn: () => api(`/api/payroll/clients/${cid}/employees`) })
  const go = useMutation({ mutationFn: () => api<Pick<Employee, 'id'>>(`/api/payroll/letters/${x.id}/employee`, { body: { code, state } }), onSuccess: async (r) => { await qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') }); nav(`/payroll/employees/${r.id}`) } })
  return (
    <Dialog title={`Add ${x.name} as an employee`} close={close}>
      <form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <p>The post, joining date and salary come from the offer.</p>
        <div className="grid gap-4 sm:grid-cols-2">
          <div><Label hint={people?.length ? `last one is ${people.at(-1)!.code}` : undefined}>Employee number</Label><Input aria-label="Employee number" value={code} onChange={(e) => setCode(e.target.value)} /></div>
          <div><Label hint="decides professional tax">State of work</Label><Select aria-label="State of work" value={state} onChange={(e) => setState(e.target.value)}>{settings.all_states.map((s) => <option key={s}>{s}</option>)}</Select></div>
        </div>
        <Problem e={go.error} />
        <Button type="submit" disabled={!code.trim() || go.isPending}>Add as employee</Button>
      </form>
    </Dialog>
  )
}
