import { useMutation, useQuery } from '@tanstack/react-query'
import { Check, CheckCircle2, ChevronDown, Clock, Copy, Download, FileText, Minus, Plus } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { api, saveBlob } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import type { Choice, Scope, Sums } from '@/lib/proposals'
import { cn, money } from '@/lib/utils'

const URL_ = '/api/portal/proposal'
type Opt = { key: string; name: string; about: string; fee: string; best: boolean }
type Svc = { ref: string; name: string; optional: boolean; after: string | null; start: string | null; note: string; fee: [string, string][]; scope: Scope[] }
type Pay = { account_name: string; account_no: string; bank: string; ifsc: string; upi: string; upi_name: string; link: string; qr: string }
type Stage = { stage: string; title: string; docs: { id: string; name: string; help: string; ours: boolean; need: string[] }[] }
type Quote = { choice: Choice; totals: Sums; docs: Stage[]; pay: Pay | null }
type View = {
  number: string; version: number; status: 'sent' | 'opened' | 'expired' | 'accepted' | 'declined'; client: string; contact: string; valid_until: string; gst_rate: string; advance: string
  firm: { name: string; email?: string; phone?: string; address?: string; website?: string }; remarks: string; terms: string[]; services: Svc[]; answer: { name: string; at: string } | null; quote: Quote
  pack: { name: string; note: string; excludes: string; options: Opt[]; groups: { name: string; lines: { name: string; on: string[] }[] }[]; extras: { key: string; name: string; help: string; fee: string; many: boolean }[] } | null
}

const BTN = 'inline-flex min-h-13 w-full cursor-pointer items-center justify-center gap-2 rounded-2xl px-5 text-base font-semibold transition-colors focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-violet disabled:cursor-default disabled:opacity-60'
const Main = ({ className, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement>) => <button type="button" className={cn(BTN, 'bg-violet text-white hover:bg-violet-dark', className)} {...p} />
const Plain = ({ className, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement>) => <button type="button" className={cn(BTN, 'border border-lilac bg-white text-ink hover:bg-tint', className)} {...p} />
const Err = ({ e }: { e: Error | null }) => (e ? <p role="alert" className="rounded-xl bg-danger/10 px-4 py-3 text-danger">{e.message}</p> : null)
const Text = ({ className, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement>) => <button type="button" className={cn('inline-flex min-h-11 cursor-pointer items-center gap-1.5 rounded font-semibold text-violet hover:underline focus-visible:outline-3 focus-visible:outline-violet', className)} {...p} />
const H2 = ({ children }: { children: ReactNode }) => <h2 className="text-xl font-semibold leading-7">{children}</h2>

/** What the client opens from the message: /proposal#key. No sign-in: the key in the link says which proposal. */
export function ProposalClientPage() {
  const [key] = useState(() => window.location.hash.slice(1))
  const { data: v, error, refetch } = useQuery<View>({ queryKey: ['client-proposal', key], queryFn: () => api(URL_, { body: { key } }), retry: false, refetchOnWindowFocus: false, staleTime: Infinity })
  const { data: logo } = useQuery({ queryKey: ['client-proposal-logo', key], enabled: !!v, retry: false, staleTime: Infinity, queryFn: async () => URL.createObjectURL(await api<Blob>(`${URL_}/logo`, { body: { key } })) })
  useEffect(() => { document.title = v ? `Proposal from ${v.firm.name}` : 'Proposal'; const m = document.createElement('meta'); m.name = 'robots'; m.content = 'noindex'; document.head.append(m); return () => m.remove() }, [v])
  return (
    <div className="min-h-screen bg-white text-base leading-6 text-ink">
      <div className="mx-auto max-w-[70rem] px-5 pb-16 md:px-8">
        <header className="flex min-h-20 items-center justify-between gap-4 py-4">{logo ? <img src={logo} alt={v?.firm.name} className="h-10 max-w-52 object-contain object-left md:h-12" /> : <span className="font-semibold">{v?.firm.name}</span>}<span className="text-sm text-dim">{v?.number}</span></header>
        {error ? <div className="mx-auto mt-16 max-w-md space-y-2 text-center"><h1 className="text-2xl font-semibold">This link is not open</h1><p className="text-dim">{error.message}</p></div>
          : !v ? <p role="status" className="py-24 text-center text-dim">Opening your proposal…</p>
          : v.status === 'accepted' ? <Accepted v={v} k={key} /> : v.status === 'declined' ? <div className="mx-auto mt-16 max-w-md space-y-3 text-center"><h1 className="text-2xl font-semibold">You declined this proposal</h1><p className="text-dim">To talk about it again, please contact {v.firm.name}.</p><Contact v={v} /></div>
          : <Read key={v.version} v={v} k={key} again={() => void refetch()} />}
      </div>
    </div>
  )
}

const Contact = ({ v }: { v: View }) => (v.firm.phone || v.firm.email ? <p className="text-sm text-dim">{v.firm.name}{v.firm.phone && <>, <a className="text-violet hover:underline" href={`tel:${v.firm.phone.replace(/[^\d+]/g, '')}`}>{v.firm.phone}</a></>}{v.firm.email && <>, <a className="text-violet hover:underline" href={`mailto:${v.firm.email}`}>{v.firm.email}</a></>}</p> : null)

function Pdf({ v, k, className }: { v: View; k: string; className?: string }) {
  const go = useMutation({ mutationFn: async () => saveBlob(await api<Blob>(`${URL_}/pdf`, { body: { key: k } }), `Proposal ${v.number.replaceAll('/', '-')}.pdf`) })
  return <div className={className}><Plain disabled={go.isPending} onClick={() => go.mutate()}><Download className="h-5 w-5" /> {go.isPending ? 'Getting it…' : v.status === 'accepted' ? 'Accepted proposal, PDF' : 'Full proposal, PDF'}</Plain><Err e={go.error} /></div>
}

function Read({ v, k, again }: { v: View; k: string; again: () => void }) {
  const [c, setC] = useState<Choice>(v.quote.choice)
  const [open, setOpen] = useState<'accept' | 'decline' | null>(null)
  const q = useQuery<Quote>({ queryKey: ['client-quote', k, v.version, c], queryFn: () => api(`${URL_}/quote`, { body: { key: k, choice: c } }), initialData: c === v.quote.choice ? v.quote : undefined, placeholderData: (x) => x, staleTime: Infinity, retry: 1 })
  const quote = q.data ?? v.quote
  const pack = v.pack
  const many = (pack?.options.length ?? 0) > 1
  const expired = v.status === 'expired'
  const chosen = pack?.options.find((o) => o.key === c.option)
  const fixed = v.services.filter((s) => !s.optional)
  const extra = v.services.filter((s) => s.optional)
  const go = (x: 'accept' | 'decline') => { setOpen(x); window.scrollTo(0, 0) }
  const names = [chosen?.name, ...(pack?.extras ?? []).filter((x) => c.extras[x.key]).map((x) => x.name + (c.extras[x.key] > 1 ? ` x ${c.extras[x.key]}` : '')), ...extra.filter((s) => c.services.includes(s.ref)).map((s) => s.name)].filter(Boolean)
  if (open) return <Answer v={v} k={k} quote={quote} names={names as string[]} how={open} back={() => setOpen(null)} again={() => { setOpen(null); again() }} />
  return (
    <>
      <h1 className="pt-4 text-[1.7rem] font-semibold leading-[2.15rem] tracking-tight md:text-[2.4rem] md:leading-[2.9rem]">{many ? 'Choose your package' : `Proposal for ${v.client}`}</h1>
      <p className="mt-2 text-dim">{many ? `${pack!.name}, for ${v.client}` : `From ${v.firm.name}`}. {expired ? 'This proposal has expired.' : `Valid until ${dmy(v.valid_until)}.`}</p>
      {expired && <div className="mt-5 rounded-2xl bg-saffron-soft p-5"><p className="font-semibold">It was valid until {dmy(v.valid_until)}.</p><p>You can still read it. To accept it, please ask for a new date.</p><Contact v={v} /></div>}
      {pack && many && <Packages pack={pack} c={c} set={(option) => setC({ ...c, option })} />}
      <div className="mt-8 grid items-start gap-10 lg:grid-cols-[1fr_23rem] lg:gap-14">
        <div className="min-w-0">
          {pack && !many && <Section title={`${pack.name}, ${pack.options[0].name}`}><p className="text-dim">{pack.options[0].about}</p><Included pack={pack} option={pack.options[0].key} /></Section>}
          {(!!pack?.extras.length || !!extra.length) && (
            <Section title={pack ? 'Add to your package' : 'You can also take'}>
              {pack?.extras.map((x) => <Add key={x.key} name={x.name} help={x.help} fee={[['', money(x.fee) + (x.many ? ' each' : '')]]} n={c.extras[x.key] ?? 0} many={x.many} set={(n) => setC({ ...c, extras: { ...c.extras, [x.key]: n } })} />)}
              {extra.map((s) => <Add key={s.ref} name={s.name} help={s.after ? `After ${s.after}` : ''} fee={s.fee} scope={s} n={c.services.includes(s.ref) ? 1 : 0} set={(n) => setC({ ...c, services: n ? [...c.services, s.ref] : c.services.filter((r) => r !== s.ref) })} />)}
            </Section>
          )}
          {!!fixed.length && <Section title={pack ? 'Also in this proposal' : 'What we will do'}>{fixed.map((s) => <Service key={s.ref} s={s} />)}</Section>}
          {!!quote.docs.length && <Section title="Documents we need"><p className="mb-4 text-dim">Each one is asked only once, even when two services need it.</p><Docs stages={quote.docs} /></Section>}
          {(v.remarks || pack?.excludes) && <Section title="Please note">{v.remarks && <p className="whitespace-pre-line">{v.remarks}</p>}{pack?.excludes && <p className={cn('text-dim', v.remarks && 'mt-3')}>Not in any package: {pack.excludes.replace(/^[A-Z](?=[a-z])/, (x) => x.toLowerCase())}</p>}</Section>}
          {!!v.terms.length && <Section title="Terms and conditions"><ol className="list-decimal space-y-1.5 pl-5">{v.terms.map((t, i) => <li key={i}>{t}</li>)}</ol></Section>}
        </div>
        <aside className="space-y-3.5 lg:sticky lg:top-6">
          <Totals v={v} q={quote} names={names as string[]} />
          <Err e={q.error} />
          {!expired && <><Main className="max-lg:hidden" onClick={() => go('accept')}>{many && !chosen ? 'Choose a package first' : 'Continue to accept'}</Main><Plain className="max-lg:hidden" onClick={() => go('decline')}>Decline</Plain></>}
          <Pdf v={v} k={k} />
          {quote.pay && <PayCard k={k} q={quote} />}
          <Contact v={v} />
        </aside>
      </div>
      {!expired && <div className="sticky bottom-0 -mx-5 mt-8 grid grid-cols-[1fr_1.6fr] gap-3 border-t border-hair bg-white px-5 py-3 md:-mx-8 md:px-8 lg:hidden"><p aria-hidden className="col-span-2 -mb-1 flex flex-wrap justify-center gap-x-4 text-sm text-dim">{sumRows(quote.totals).map(([l, a]) => <span key={l}>{l} <strong className="text-ink">{a}</strong></span>)}</p><Plain onClick={() => go('decline')}>Decline</Plain><Main onClick={() => go('accept')}>Accept</Main></div>}
    </>
  )
}

const Section = ({ title, children }: { title: string; children: ReactNode }) => <section className="border-t border-hair py-7 first:border-t-0 first:pt-0"><H2>{title}</H2><div className="mt-2">{children}</div></section>

type P = NonNullable<View['pack']>
const has = (p: P, o: string) => p.groups.flatMap((g) => g.lines).filter((l) => l.on.includes(o))

/** Side by side on a computer, one below the other on a phone. */
function Packages({ pack, c, set }: { pack: P; c: Choice; set: (o: string) => void }) {
  const cell = (o: Opt) => cn('px-4 text-center', o.key === c.option && 'bg-tint')
  return (
    <>
      <table className="mt-6 hidden w-full table-fixed border-separate border-spacing-0 md:table">
        <caption className="sr-only">What is in each package</caption>
        <thead><tr><th className="w-[36%]"><span className="sr-only">Line</span></th>{pack.options.map((o) => <th key={o.key} scope="col" className={cn(cell(o), 'rounded-t-2xl pb-5 pt-5 align-top font-normal')}><span className="block text-xl font-semibold">{o.name}</span><span className="mt-1 block min-h-10 text-sm leading-5 text-dim">{o.about}</span><span className="mb-3 mt-2 block text-xl font-semibold">{money(o.fee)}</span>{o.key === c.option ? <Main className="min-h-12 px-2" aria-pressed>Chosen</Main> : <Plain className="min-h-12 px-2" aria-pressed={false} aria-label={`Choose ${o.name}`} onClick={() => set(o.key)}>Choose</Plain>}</th>)}</tr></thead>
        {pack.groups.map((g) => (
          <tbody key={g.name}>
            <tr><th scope="colgroup" className="border-t border-hair px-4 pb-2 pt-6 text-left font-semibold">{g.name}</th>{pack.options.map((o) => <td key={o.key} className={cn(cell(o), 'border-t border-hair')} />)}</tr>
            {g.lines.map((l, i) => <tr key={i}><th scope="row" className="border-t border-hair px-4 py-2.5 text-left font-normal">{l.name}</th>{pack.options.map((o) => <td key={o.key} className={cn(cell(o), 'border-t border-hair')}>{l.on.includes(o.key) ? <Check aria-label="Included" className="mx-auto h-5 w-5 text-violet" /> : <Minus aria-label="Not included" className="mx-auto h-4 w-4 text-[#a9a2ba]" />}</td>)}</tr>)}
          </tbody>
        ))}
      </table>
      <div role="radiogroup" aria-label="Package" className="mt-5 space-y-3.5 md:hidden">
        {pack.options.map((o, i) => {
          const before = pack.options.slice(0, i).reverse().find((x) => has(pack, x.key).every((l) => l.on.includes(o.key)) && has(pack, x.key).length < has(pack, o.key).length)
          const mine = has(pack, o.key).filter((l) => !before || !l.on.includes(before.key))
          return <PackCard key={o.key} pack={pack} o={o} on={o.key === c.option} set={() => set(o.key)} before={before?.name} lines={mine.map((l) => l.name)} all={has(pack, o.key).length} />
        })}
      </div>
      {pack.note && <p className="mt-6 rounded-2xl bg-saffron-soft px-5 py-4">{pack.note}</p>}
    </>
  )
}

const Got = ({ children }: { children: ReactNode }) => <li className="flex gap-2.5 py-1"><Check aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-violet" /><span>{children}</span></li>

function PackCard({ pack, o, on, set, before, lines, all }: { pack: P; o: Opt; on: boolean; set: () => void; before?: string; lines: string[]; all: number }) {
  const [open, setOpen] = useState(false)
  return (
    <div className={cn('rounded-2xl border-2 p-4', on ? 'border-violet bg-tint' : 'border-hair')}>
      <button type="button" role="radio" aria-checked={on} onClick={set} className="flex w-full cursor-pointer items-start gap-3 rounded-lg text-left focus-visible:outline-3 focus-visible:outline-violet">
        <span aria-hidden className={cn('mt-0.5 h-6 w-6 shrink-0 rounded-full bg-white', on ? 'border-[7px] border-violet' : 'border-2 border-lilac')} />
        <span className="flex-1"><span className="flex justify-between gap-3 text-lg font-semibold"><span>{o.name}</span><span>{money(o.fee)}</span></span><span className="block text-sm leading-5 text-dim">{o.about}</span></span>
      </button>
      {open ? <Included pack={pack} option={o.key} /> : <ul className="mt-3">{before && <Got>Everything in {before}</Got>}{lines.slice(0, before ? 5 : 4).map((l) => <Got key={l}>{l}</Got>)}</ul>}
      <Text aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'See less' : `See all ${all} items`} <ChevronDown className={cn('h-4 w-4', open && 'rotate-180')} /></Text>
    </div>
  )
}

const Included = ({ pack, option }: { pack: P; option: string }) => (
  <div className="mt-3 space-y-4">{pack.groups.map((g) => { const l = g.lines.filter((x) => x.on.includes(option)); return !!l.length && <div key={g.name}><h3 className="font-semibold">{g.name}</h3><ul>{l.map((x, i) => <Got key={i}>{x.name}</Got>)}</ul></div> })}</div>
)

function Fees({ fee }: { fee: [string, string][] }) {
  return <div className="shrink-0 text-right">{fee.map(([l, a], i) => <p key={i} className={cn(fee.length > 1 && 'mb-1')}><span className="font-semibold">{a}</span>{l && <span className="block max-w-44 text-sm leading-5 text-dim">{l}</span>}</p>)}</div>
}

function ScopeOf({ s }: { s: Svc }) {
  const [open, setOpen] = useState(false)
  if (!s.scope.length) return null
  return <>{open && <div className="mt-2 space-y-3">{s.scope.map((g, i) => <div key={i}>{(g.name || g.often) && <p className="font-medium">{g.name}{g.often && <span className="font-normal text-dim">{g.name && ', '}{g.name ? g.often.toLowerCase() : g.often}</span>}</p>}<ul>{g.lines.map((l, j) => <Got key={j}>{l}</Got>)}</ul></div>)}</div>}<Text className="text-[0.95rem]" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? 'Hide the scope' : 'See the scope'} <ChevronDown className={cn('h-4 w-4', open && 'rotate-180')} /></Text></>
}

const Service = ({ s }: { s: Svc }) => (
  <div className="border-t border-hair py-4 first:border-t-0">
    <div className="flex justify-between gap-5"><div className="min-w-0"><h3 className="font-semibold">{s.name}</h3>{(s.after || s.start || s.note) && <p className="text-sm leading-5 text-dim">{[s.after && `After ${s.after}`, s.start && `From ${dmy(s.start)}`, s.note].filter(Boolean).join('. ')}</p>}</div><Fees fee={s.fee.length > 2 ? s.fee.slice(0, 1) : s.fee} /></div>
    {s.fee.length > 2 && <dl className="mt-3 rounded-xl bg-tint px-4 py-1.5 text-[0.95rem]">{s.fee.slice(1).map(([l, a], i) => <div key={i} className="flex justify-between gap-4 border-t border-hair py-2 first:border-t-0"><dt className="text-dim">{l}</dt><dd className="whitespace-nowrap font-semibold">{a}</dd></div>)}</dl>}
    <ScopeOf s={s} />
  </div>
)

function Add({ name, help, fee, n, many, set, scope }: { name: string; help: string; fee: [string, string][]; n: number; many?: boolean; set: (n: number) => void; scope?: Svc }) {
  const round = 'inline-flex h-11 w-11 cursor-pointer items-center justify-center rounded-full border border-lilac text-violet hover:bg-tint focus-visible:outline-3 focus-visible:outline-violet disabled:cursor-default disabled:opacity-40'
  return (
    <div className="border-t border-hair py-4 first:border-t-0">
      <div className="flex items-start gap-3.5">
        <label className="flex min-w-0 flex-1 cursor-pointer items-start gap-3.5"><input type="checkbox" checked={n > 0} onChange={(e) => set(e.target.checked ? 1 : 0)} className="mt-0.5 h-6 w-6 shrink-0 cursor-pointer accent-violet" /><span className="min-w-0"><span className="block font-semibold">{name}</span>{help && <span className="block text-sm leading-5 text-dim">{help}</span>}</span></label>
        <Fees fee={fee} />
      </div>
      {many && n > 0 && <div className="mt-2 flex items-center gap-3 pl-9.5"><button type="button" className={round} aria-label={`One ${name} less`} onClick={() => set(n - 1)}><Minus className="h-5 w-5" /></button><span aria-live="polite" className="min-w-6 text-center text-lg font-semibold">{n}</span><button type="button" className={round} aria-label={`One more ${name}`} disabled={n >= 50} onClick={() => set(n + 1)}><Plus className="h-5 w-5" /></button></div>}
      {scope && <div className="pl-9.5"><ScopeOf s={scope} /></div>}
    </div>
  )
}

const later = (s: string) => s !== 'now'
function Docs({ stages }: { stages: Stage[] }) {
  return (
    <div className={cn('grid items-start gap-4', stages.length > 1 && 'md:grid-cols-2')}>
      {stages.map((s) => (
        <div key={s.stage} className={cn('rounded-2xl px-5 pb-2 pt-4', later(s.stage) ? 'bg-tint' : 'bg-saffron-soft')}>
          <h3 className="font-semibold">{s.title}, {s.docs.length} {s.docs.length === 1 ? 'document' : 'documents'}</h3>
          <ul className="mt-1 divide-y divide-ink/10">{s.docs.map((d) => <li key={d.id} className="flex gap-3 py-3">{later(s.stage) ? <Clock aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-violet" /> : <FileText aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-violet" />}<span className="min-w-0">{d.name}<span className="block text-sm leading-5 text-dim">{d.help || (d.ours ? 'We will have this' : d.need.length ? `For ${d.need.join(' and ')}` : '')}</span></span></li>)}</ul>
        </div>
      ))}
    </div>
  )
}

function sumRows(t: Sums): [string, string][] {
  return ([['One time', t.once, false], ['Every month', t.month, t.grows], ['Every quarter', t.quarter, false], ['Every year', t.year, false]] as const).filter(([, a, g]) => Number(a) || g).map(([l, a, g]) => [l, (g ? 'from ' : '') + money(a)])
}

function Totals({ v, q, names }: { v: View; q: Quote; names: string[] }) {
  return (
    <div className="rounded-[1.4rem] bg-plum p-5.5 text-white" aria-live="polite">
      {names.length > 0 && <><p className="text-sm text-lilac">You have chosen</p><p className="mb-3 text-lg font-semibold leading-6">{names.join(' + ')}</p></>}
      <p className="text-sm text-lilac">Your fees, GST extra</p>
      <dl className="divide-y divide-white/15">{sumRows(q.totals).map(([l, a]) => <div key={l} className="flex items-baseline justify-between gap-3 py-2.5"><dt>{l}</dt><dd className="whitespace-nowrap text-xl font-semibold">{a}</dd></div>)}</dl>
      {Number(q.totals.once) > 0 && Number(v.gst_rate) > 0 && <p className="border-t border-white/15 pt-3 text-sm text-lilac">One-time fees with {v.gst_rate}% GST: {money(q.totals.once_total)}</p>}
    </div>
  )
}

// ---- paying ------------------------------------------------------------------------------------------------------------
function useQr(k: string, pay: Pay) {
  const own = useQuery({ queryKey: ['client-qr', k], enabled: pay.qr === 'own', staleTime: Infinity, retry: false, queryFn: async () => URL.createObjectURL(await api<Blob>(`${URL_}/qr`, { body: { key: k } })) })
  return pay.qr === 'own' ? own.data : pay.qr || undefined
}
const advanceText = (q: Quote) => (Number(q.totals.advance) ? `${money(q.totals.advance_total)}${Number(q.totals.advance_gst) ? ' with GST' : ''}` : '')

/** Which fees the advance is counted on, so that nobody has to guess. */
const Parts = ({ q }: { q: Quote }) => (q.totals.advance_parts.length > 1 ? <div className="mt-3 rounded-xl bg-tint px-4 py-2 text-sm"><p className="pt-1 text-dim">{q.totals.advance_for}</p><dl>{q.totals.advance_parts.map(([n, a], i) => <div key={i} className="flex justify-between gap-4 border-t border-hair py-2 first:border-t-0"><dt>{n}</dt><dd className="whitespace-nowrap font-semibold">{money(a)}</dd></div>)}</dl></div> : null)

function PayCard({ k, q }: { k: string; q: Quote }) {
  const pay = q.pay!
  const qr = useQr(k, pay)
  const row = (l: string, a: string) => a && <div><dt className="text-dim">{l}</dt><dd className="break-words font-semibold">{a}</dd></div>
  return (
    <div className="rounded-[1.2rem] border border-hair p-5">
      <h2 className="font-semibold">Payment details</h2>
      {advanceText(q) && <p className="text-sm text-dim">Advance on acceptance: {advanceText(q)}</p>}
      <Parts q={q} />
      <div className="mt-3 flex items-start gap-4 text-sm leading-5">{qr && <img src={qr} alt="UPI QR code" className="w-28 shrink-0" />}<dl className="min-w-0 space-y-1.5">{row('UPI ID', pay.upi)}{row('Account name', pay.account_name)}{row('Account number', pay.account_no)}{row('IFSC', pay.ifsc)}{row('Bank', pay.bank)}</dl></div>
    </div>
  )
}

function CopyRow({ label, value }: { label: string; value: string }) {
  const [done, setDone] = useState(false)
  if (!value) return null
  return <div className="flex items-center justify-between gap-4 border-t border-hair py-2.5 first:border-t-0"><div className="min-w-0"><p className="text-sm leading-5 text-dim">{label}</p><p className="break-words font-semibold">{value}</p></div><Text aria-label={`Copy the ${label}`} onClick={() => void navigator.clipboard.writeText(value.replace(/^([\d ]+)$/, (x) => x.replace(/ /g, ''))).then(() => { setDone(true); setTimeout(() => setDone(false), 1500) })}>{done ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />}{done ? 'Copied' : 'Copy'}</Text></div>
}

function Accepted({ v, k }: { v: View; k: string }) {
  const q = v.quote
  const pay = q.pay
  const qr = useQr(k, pay ?? { qr: '' } as Pay)
  const now = q.docs.find((s) => s.stage === 'now')?.docs.filter((d) => !d.ours).length ?? 0
  return (
    <div className="pt-4">
      <div className="flex gap-4 rounded-[1.4rem] bg-leaf-soft p-5 text-[#0c5434] md:p-6"><CheckCircle2 aria-hidden className="h-7 w-7 shrink-0" /><div><h1 className="text-xl font-semibold leading-7">Accepted. Thank you, {v.answer!.name.split(' ')[0]}.</h1><p>{now ? `Please send us the ${now === 1 ? 'document' : `${now} documents`} marked “Now”. ` : ''}We will be in touch about the next steps.</p></div></div>
      <div className="mt-8 grid items-start gap-10 lg:grid-cols-[1fr_23rem] lg:gap-14">
        <div className="order-2 lg:order-1">{!!q.docs.length && <Section title="Documents we need"><Docs stages={q.docs} /></Section>}</div>
        <aside className="order-1 space-y-4 lg:order-2">
          {pay && (
            <div className="rounded-[1.4rem] border border-hair p-5.5">
              <H2>{advanceText(q) ? 'Pay the advance' : 'Payment details'}</H2>
              {advanceText(q) && <><p className="mt-1 text-[2.1rem] font-semibold leading-10">{money(q.totals.advance_total)}</p><p className="text-sm text-dim">{q.totals.advance_for}{Number(q.totals.advance_gst) ? ', with GST' : ''}</p><Parts q={q} /></>}
              {pay.link && <a href={pay.link} className={cn(BTN, 'mt-4 bg-violet text-white hover:bg-violet-dark md:hidden')}>Pay with a UPI app</a>}
              {qr && <div className="mt-4 flex items-center gap-4"><img src={qr} alt="UPI QR code" className="w-32 shrink-0" /><p className="text-sm text-dim">Scan it with any UPI app.{pay.qr === 'own' && advanceText(q) ? ` Type the amount ${money(q.totals.advance_total)}.` : ''}{pay.upi_name && ` It shows the name ${pay.upi_name}.`}</p></div>}
              <div className="mt-3"><CopyRow label="UPI ID" value={pay.upi} /><CopyRow label="Account name" value={pay.account_name} /><CopyRow label="Account number" value={pay.account_no} /><CopyRow label="IFSC" value={pay.ifsc} /><CopyRow label="Bank" value={pay.bank} /></div>
              <p className="mt-2 text-sm text-dim">Please write {v.number} in the payment’s remarks.</p>
            </div>
          )}
          <Pdf v={v} k={k} />
          <Contact v={v} />
        </aside>
      </div>
    </div>
  )
}

// ---- yes or no ---------------------------------------------------------------------------------------------------------
function Answer({ v, k, quote, names, how, back, again }: { v: View; k: string; quote: Quote; names: string[]; how: 'accept' | 'decline'; back: () => void; again: () => void }) {
  const [name, setName] = useState(v.contact)
  const [role, setRole] = useState('')
  const [agree, setAgree] = useState(false)
  const [reason, setReason] = useState('')
  const yes = how === 'accept'
  const go = useMutation({ mutationFn: () => api(`${URL_}/${how}`, { body: yes ? { key: k, version: v.version, choice: quote.choice, name, designation: role, agree } : { key: k, version: v.version, reason } }), onSuccess: () => { window.scrollTo(0, 0); again() } })
  const none = yes && (v.pack?.options.length ?? 0) > 1 && !quote.choice.option
  const box = 'mt-1.5 block w-full rounded-xl border border-[#cfc6e4] bg-white px-4 py-3 text-base outline-none focus:border-violet focus:ring-3 focus:ring-violet/20'
  return (
    <div className="mx-auto max-w-xl pt-4">
      <h1 className="text-[1.7rem] font-semibold leading-[2.15rem] tracking-tight">{yes ? 'Accept this proposal' : 'Decline this proposal'}</h1>
      {none ? <div className="mt-5 space-y-4"><p>Please choose a package first.</p><Main onClick={back}>See the packages</Main></div> : (
        <form className="mt-5 space-y-5" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
          {yes ? (
            <>
              <Totals v={v} q={quote} names={names} />
              <label className="block font-medium">Your name<input required minLength={2} maxLength={200} autoComplete="name" className={box} value={name} onChange={(e) => setName(e.target.value)} /></label>
              <label className="block font-medium">Designation <span className="font-normal text-dim">(optional)</span><input maxLength={300} autoComplete="organization-title" className={box} value={role} onChange={(e) => setRole(e.target.value)} /></label>
              <label className="flex cursor-pointer items-start gap-3.5"><input type="checkbox" required checked={agree} onChange={(e) => setAgree(e.target.checked)} className="mt-0.5 h-6 w-6 shrink-0 accent-violet" /><span>I accept this proposal, its fees and its terms for {v.client}.</span></label>
            </>
          ) : <label className="block font-medium">Tell us why <span className="font-normal text-dim">(optional)</span><textarea rows={4} maxLength={500} className={box} value={reason} onChange={(e) => setReason(e.target.value)} /></label>}
          <Err e={go.error} />
          {go.isError && <Plain onClick={again}>Open the proposal again</Plain>}
          <div className="grid gap-3"><Main type="submit" disabled={go.isPending}>{go.isPending ? 'One moment…' : yes ? 'Accept the proposal' : 'Decline the proposal'}</Main><Plain onClick={back}>Go back</Plain></div>
          {yes && <p className="text-sm text-dim">We keep your name, the date and time, and a copy of the proposal you accepted.</p>}
        </form>
      )}
    </div>
  )
}
