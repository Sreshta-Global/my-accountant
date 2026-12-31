import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Plus } from 'lucide-react'
import { useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Area, Field, Money, Tick } from '@/components/proposals/bits'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import type { InvoiceStart, Proposal } from '@/lib/proposals'
import { cn, money } from '@/lib/utils'
import { useSetup } from '@/pages/ProposalSetup'
import { Dialog, Problem } from '@/pages/Registrations'

const day = (add = 0) => { const d = new Date(); d.setDate(d.getDate() + add); return new Date(d.getTime() - d.getTimezoneOffset() * 60000).toISOString().slice(0, 10) }

/** One more task for Work Tracker, chosen from its list or typed. */
export function AddTask({ id, close }: { id: number; close: () => void }) {
  const { data } = useSetup()
  const qc = useQueryClient()
  const [v, setV] = useState({ title: '', due: day(15), employee: '', steps: '' })
  const put = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  const list = data?.services.filter((s) => s.kind !== 'recurring' && !s.own) ?? []
  const go = useMutation({
    mutationFn: () => api<Proposal>(`/api/proposals/${id}/task`, { body: { title: v.title, ref: list.find((s) => s.name.toLowerCase() === v.title.trim().toLowerCase())?.ref ?? '', due: v.due, employee: Number(v.employee) || null, steps: v.steps.split('\n').map((x) => x.trim()).filter(Boolean) } }),
    onSuccess: (p) => { qc.setQueryData(['proposal', id], p); void qc.invalidateQueries({ queryKey: ['proposals'] }); close() },
  })
  return (
    <Dialog title="Add a task" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <Field label="Task" note="Choose one of Work Tracker’s registrations or one-time tasks, or type your own."><Input required minLength={2} maxLength={200} list="tracker-work" value={v.title} onChange={put('title')} /><datalist id="tracker-work">{list.map((s) => <option key={s.ref} value={s.name} />)}</datalist></Field>
        <div className="grid gap-4 sm:grid-cols-2">
          <Field label="Due date"><Input required type="date" min={day()} value={v.due} onChange={put('due')} /></Field>
          <Field label="Assigned to"><Select value={v.employee} onChange={put('employee')}><option value="">The client’s employee</option>{data?.staff.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select></Field>
        </div>
        <Field label="Steps to tick, one on each line" hint="optional"><Area rows={4} value={v.steps} onChange={put('steps')} /></Field>
        <Problem e={go.error} />
        <Button type="submit" disabled={go.isPending}>Add the task</Button>
        <p className="text-xs text-muted-foreground">It is in Work Tracker within about a minute.</p>
      </form>
    </Dialog>
  )
}

const STATE = { draft: ['To check', 'medium'], approved: ['Approved', 'info'], posted: ['In ', 'high'], skipped: ['Set aside', 'neutral'] } as const
const books = (p: string) => (p === 'tally' ? 'Tally' : 'Zoho')

export function Invoices({ p }: { p: Proposal }) {
  const [open, setOpen] = useState(false)
  const nav = useNavigate()
  const { setClientOrg } = useAuth()
  const { data, error } = useQuery<InvoiceStart>({ queryKey: ['proposal-invoice', p.id, null], queryFn: () => api(`/api/proposals/${p.id}/invoice`), staleTime: 0 })
  const show = (x: { client_id: number; org_id: number; batch_id: number }) => { setClientOrg(x.client_id, x.org_id); nav(`/sales/${x.batch_id}`) }
  return (
    <Card className="space-y-3 p-4 text-sm lg:col-start-2">
      <h2 className="font-semibold">Invoices</h2>
      <Problem e={error} />
      {data && (data.invoices.length ? <ul className="divide-y divide-border">{data.invoices.map((x) => { const [l, tone] = STATE[x.status]; return <li key={x.id} className="flex items-center justify-between gap-3 py-2"><span><button type="button" className="text-left font-medium text-primary underline-offset-2 hover:underline" onClick={() => show(x)}>{x.number ?? `${books(x.provider)} gives the number`}</button><span className="block text-xs text-muted-foreground">{dmy(x.date)}, {money(x.total)} with GST</span></span><Badge tone={tone} className="shrink-0">{x.status === 'posted' ? l + books(x.provider) : l}</Badge></li> })}</ul> : <p className="text-muted-foreground">No invoice yet.</p>)}
      <Button variant={data?.invoices.length ? 'outline' : undefined} disabled={!data} onClick={() => setOpen(true)}><Plus className="h-4 w-4" /> Create invoice</Button>
      {open && data && <CreateInvoice id={p.id} first={data} close={() => setOpen(false)} done={show} />}
    </Card>
  )
}

type L = { key: string; name: string; sac: string; amount: string; on: boolean; left: string; note: string }
type How = 'advance' | 'full'
const cents = (v: string | number) => Math.round(Number(v || 0) * 100)
/** The lines for the advance, or for what is not invoiced yet. */
function linesFor(d: InvoiceStart, how: How): L[] {
  if (how === 'advance' && d.advance_kind === 'amount') return [{ key: 'advance', name: `Advance for proposal ${d.number}`, sac: d.advance_sac, amount: d.advance, on: true, left: '', note: '' }]
  return d.lines.map((x) => {
    const once = x.per === 'once'
    const left = String(Math.max(0, cents(x.fee) - cents(x.invoiced)) / 100)
    const amount = how === 'advance' ? x.advance : once || !cents(x.invoiced) ? left : x.fee
    return { key: x.key, name: how === 'advance' && cents(x.advance) < cents(x.fee) ? `${x.name}, advance` : x.name, sac: x.sac, amount, left, note: cents(x.invoiced) ? `${money(x.invoiced)} invoiced before` : '', on: how === 'advance' ? cents(x.advance) > 0 : (once || x.per === 'year') && cents(left) > 0 }
  })
}

function CreateInvoice({ id, first, close, done }: { id: number; first: InvoiceStart; close: () => void; done: (x: { client_id: number; org_id: number; batch_id: number }) => void }) {
  const [org, setOrg] = useState(first.org_id)
  const { data: d = first, error } = useQuery<InvoiceStart>({ queryKey: ['proposal-invoice', id, org], enabled: org !== first.org_id, queryFn: () => api(`/api/proposals/${id}/invoice?org_id=${org}`) })
  const can = cents(d.advance) > 0 && !d.invoices.some((x) => x.status !== 'skipped')
  return (
    <Dialog wide title="Create invoice" close={close}>
      {!d.books.length ? <p className="text-sm">No company’s books are connected yet. Connect {first.firm} to Zoho or Tally under Connect, then come back.</p> : (
        <div className="space-y-4">
          <Field label={`Books of ${first.firm}`} note="Remembered for this firm’s next invoices."><Select value={org ?? ''} onChange={(e) => setOrg(Number(e.target.value) || null)}><option value="">Choose</option>{d.books.map((x) => <option key={x.org_id} value={x.org_id}>{x.name}, {books(x.provider)}</option>)}</Select></Field>
          <Problem e={error} />
          {org && d.org_id === org && <InvoiceForm key={org} id={id} d={d} how={can ? 'advance' : 'full'} done={done} />}
        </div>
      )}
    </Dialog>
  )
}

function InvoiceForm({ id, d, how: start, done }: { id: number; d: InvoiceStart; how: How; done: (x: { client_id: number; org_id: number; batch_id: number }) => void }) {
  const [how, setHow] = useState<How>(start)
  const [lines, setLines] = useState(() => linesFor(d, start))
  const [v, setV] = useState({ name: d.customer.name, gstin: d.customer.gstin, place: d.customer.place, date: d.today, due: '', number: d.next, notes: '' })
  const at = d.books.find((x) => x.org_id === d.org_id)!
  const to = books(at.provider)
  const put = (k: keyof typeof v) => (e: { target: { value: string } }) => setV({ ...v, [k]: e.target.value })
  const line = (i: number, x: Partial<L>) => setLines(lines.map((y, j) => (j === i ? { ...y, ...x } : y)))
  const on = lines.filter((x) => x.on && cents(x.amount))
  const taxable = on.reduce((s, x) => s + cents(x.amount), 0) / 100
  const gst = on.reduce((s, x) => s + Math.round((cents(x.amount) * Number(d.gst_rate)) / 100), 0) / 100
  const other = !!at.state && !!v.place && at.state !== v.place
  const go = useMutation({ mutationFn: () => api<{ client_id: number; org_id: number; batch_id: number }>(`/api/proposals/${id}/invoice`, { body: { org_id: d.org_id, ...v, due: v.due || null, lines: on.map((x) => ({ key: x.key, name: x.name, sac: x.sac, amount: x.amount })) } }), onSuccess: done })
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
      <div className="grid gap-4 sm:grid-cols-3">
        <Field label="Customer" note={d.customer.found ? `Found in ${to}.` : `Not found in ${to}. You can create it there in the next step.`}><Input required minLength={2} maxLength={200} value={v.name} onChange={put('name')} /></Field>
        <Field label="GSTIN" hint="if registered"><Input maxLength={15} value={v.gstin} onChange={(e) => { const g = e.target.value.toUpperCase().trim(); setV({ ...v, gstin: g, place: d.states.some((s) => s.code === g.slice(0, 2)) ? g.slice(0, 2) : v.place }) }} /></Field>
        <Field label="Place of supply"><Select required value={v.place} onChange={put('place')}><option value="">Choose the state</option>{d.states.map((s) => <option key={s.code} value={s.code}>{s.name}</option>)}</Select></Field>
        <Field label="Invoice number" hint={to === 'Zoho' ? 'optional' : undefined} note={to === 'Zoho' ? 'Leave it empty: Zoho gives the next number.' : d.next ? 'One after your last invoice from here. Check it.' : 'Type the next number of your series in Tally.'}><Input required={to === 'Tally'} maxLength={16} value={v.number} onChange={put('number')} /></Field>
        <Field label="Invoice date"><Input required type="date" value={v.date} onChange={put('date')} /></Field>
        <Field label="Due date" hint="optional"><Input type="date" min={v.date} value={v.due} onChange={put('due')} /></Field>
      </div>
      <div>
        <div className="mb-2 flex flex-wrap items-center gap-2"><h3 className="mr-auto text-sm font-semibold">What to invoice</h3>{cents(d.advance) > 0 && ([['advance', 'The advance'], ['full', 'The full fees']] as const).map(([k, l]) => <Button key={k} type="button" size="sm" variant={how === k ? 'default' : 'outline'} aria-pressed={how === k} onClick={() => { setHow(k); setLines(linesFor(d, k)) }}>{l}</Button>)}</div>
        <ul className="divide-y divide-border rounded-lg border border-border">
          {lines.map((x, i) => (
            <li key={x.key} className={cn('grid grid-cols-[1.5rem_1fr] items-start gap-3 p-3 sm:grid-cols-[1.5rem_1fr_6.5rem_9rem]', !x.on && 'opacity-60')}>
              <Tick className="pt-2" on={x.on} set={(y) => line(i, { on: y })} label={`Invoice ${x.name}`} />
              <div><Input aria-label="Line" maxLength={300} required={x.on} value={x.name} onChange={(e) => line(i, { name: e.target.value })} />{x.note && <p className="mt-1 text-xs text-muted-foreground">{x.note}</p>}</div>
              <Input aria-label={`SAC of ${x.name}`} title="SAC" className="max-sm:col-start-2" inputMode="numeric" pattern="[0-9]{4}|[0-9]{6}|[0-9]{8}" maxLength={8} value={x.sac} onChange={(e) => line(i, { sac: e.target.value.replace(/\D/g, '') })} />
              <Money aria-label={`Amount of ${x.name}`} className="max-sm:col-start-2" value={x.amount} onChange={(amount) => line(i, { amount })} />
            </li>
          ))}
        </ul>
        <p className="mt-1.5 text-xs text-muted-foreground">The number beside each line is its SAC. Check it once; it is remembered.</p>
      </div>
      <Field label="Notes on the invoice" hint="optional"><Input maxLength={500} value={v.notes} onChange={put('notes')} /></Field>
      <dl className="ml-auto max-w-xs space-y-1 text-sm [&>div]:flex [&>div]:justify-between"><div><dt>Fees</dt><dd>{money(taxable)}</dd></div><div><dt>{v.place && at.state ? (other ? 'IGST' : 'CGST and SGST') : 'GST'}, {d.gst_rate}%</dt><dd>{money(gst)}</dd></div><div className="border-t border-border pt-1 font-semibold"><dt>Total</dt><dd>{money(taxable + gst)}</dd></div></dl>
      <Problem e={go.error} />
      <div className="flex flex-wrap items-center gap-3"><Button type="submit" disabled={go.isPending || !on.length}>{go.isPending ? 'Making it…' : 'Create and check'}</Button><p className="text-xs text-muted-foreground">Nothing goes to {to} yet. Next you check it, approve it and press Post.</p></div>
    </form>
  )
}
