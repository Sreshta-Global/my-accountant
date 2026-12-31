import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { ChevronRight, Download, FileText, Trash2, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { BTN, FOCUS, H1, H2, Steps, Tick, dayMonth, plural, sizeText } from '@/components/PortalHome'
import { RegForm } from '@/components/RegForm'
import type { Choices, Details, PReg, PRegRow } from '@/lib/registration'
import { cn, fmtDate } from '@/lib/utils'

export type RegActions = {
  load: (id: number) => Promise<PReg & { choices: Choices }>
  /** The rest is left out in "View as client". */
  edit?: {
    start: () => Promise<number>
    answer: (id: number, body: { details: Details; rev: number; done: boolean }) => Promise<unknown>
    send: (item: number, files: File[]) => Promise<unknown>
    drop: (file: number) => Promise<unknown>
    letter: (item: number, name: string) => Promise<unknown>
    otp: (id: number, code: { mobile: string; email: string }) => Promise<unknown>
  }
}
type Item = PReg['items'][number]
const LIGHT = 'bg-white text-violet shadow-[inset_0_0_0_1.5px_#cdbdf0] hover:bg-tint'
const SOLID = 'bg-violet text-white hover:bg-violet-dark'
const NAMES = ['Your details', 'Documents', 'Applied', 'Registered']
const Oops = ({ e }: { e: Error | null }) => (e ? <p role="alert" className="mt-3 rounded-xl bg-danger/10 px-4 py-3 text-danger">{e.message}</p> : null)

/** On the client's home page: the OTP first, then what is still needed. */
export function RegCard({ r, onOpen }: { r: PRegRow; onOpen: () => void }) {
  return (
    <button onClick={onOpen} className={cn('mb-4 flex min-h-13 w-full items-center gap-3 rounded-2xl px-5 py-3.5 text-left', FOCUS, r.otp ? 'bg-saffron text-saffron-ink' : 'bg-tint hover:bg-[#e9e1fa]')}>
      <span className="min-w-0 flex-1"><b className="block font-semibold">{r.otp ? 'OTP needed now for your GST registration' : r.title}</b><span className={cn('block text-[13.5px]', !r.otp && 'text-dim')}>{r.otp ? 'Tap here and type the code' : r.gstin ? `Registered. GSTIN ${r.gstin}` : r.todo ? `${plural(r.todo, 'thing')} needed from you` : r.stage === 2 ? 'Applied. Waiting for the GST officer' : 'Nothing is needed from you now'}</span></span>
      <ChevronRight className={cn('h-5 w-5 shrink-0', !r.otp && 'text-violet')} />
    </button>
  )
}

export function RegistrationPage({ rows, firm, act, at, onOpen }: { rows: PRegRow[]; firm: string; act: RegActions; at: number | null; onOpen: (id: number) => void }) {
  const row = rows.find((r) => r.id === at) ?? rows[0]
  if (!row) return <H1>GST registration</H1>
  return (
    <>
      {rows.length > 1 && <div className="mb-5 flex flex-wrap gap-2">{rows.map((r) => <button key={r.id} aria-pressed={r.id === row.id} onClick={() => onOpen(r.id)} className={cn('min-h-11 rounded-xl px-4 font-medium', FOCUS, r.id === row.id ? 'bg-plum text-white' : 'bg-tint text-plum')}>{r.title}</button>)}</div>}
      <One key={row.id} id={row.id} firm={firm} act={act} />
    </>
  )
}

function One({ id, firm, act }: { id: number; firm: string; act: RegActions }) {
  const qc = useQueryClient()
  const key = ['portal-registration', id]
  const { data: r, error } = useQuery({ queryKey: key, queryFn: () => act.load(id), refetchInterval: 10_000 })
  const fresh = () => Promise.all([qc.invalidateQueries({ queryKey: key }), qc.invalidateQueries({ queryKey: ['portal-home'] })])
  if (!r) return error ? <Oops e={error} /> : <p className="text-dim">Opening…</p>
  const asked = r.items.filter((i) => !i.paper), papers = r.items.filter((i) => i.paper)
  return (
    <div className="grid gap-6 [&>*]:min-w-0">
      <div>
        <H1 sub={r.gstin ? 'Your business is registered.' : r.arn ? 'The application is filed. Nothing is needed from you now.' : r.todo.length ? `We need ${r.todo.length === 1 ? 'one more thing' : `${r.todo.length} more things`} from you.${r.needed_by ? ` Please send by ${dayMonth(r.needed_by)}.` : ''}` : 'Nothing is needed from you now.'}>{r.title}</H1>
        <Steps names={NAMES} step={r.stage} />
      </div>
      {r.otp && <OtpBox key={r.otp.until} r={r} act={act} done={fresh} />}
      {r.gstin && <div className="rounded-2xl bg-leaf-soft p-5"><p className="text-dim">GSTIN</p><p className="break-all text-2xl font-bold tracking-wide text-leaf">{r.gstin}</p><p className="mt-1 text-dim">You will find the certificate in Master Documents once we add it.</p></div>}
      {r.arn && !r.gstin && <div className="rounded-2xl bg-tint p-5"><p className="text-dim">Application number (ARN)</p><p className="break-all text-lg font-bold">{r.arn}</p>{r.arn_on && <p className="text-dim">Filed on {fmtDate(r.arn_on)}</p>}</div>}
      {r.questions && <Questions r={r} q={r.questions} firm={firm} act={act} done={fresh} />}
      {papers.length > 0 && <section><H2>Letters to sign</H2><p className="-mt-1 mb-3 text-dim">Download, print, sign, and send a clear scan of the whole page.</p>{papers.map((i) => <Doc key={i.id} i={i} act={act} done={fresh} filed={!!r.arn} />)}</section>}
      {asked.length > 0 && <section><H2>Your documents</H2>{asked.map((i) => <Doc key={i.id} i={i} act={act} done={fresh} filed={!!r.arn} />)}</section>}
    </div>
  )
}

function OtpBox({ r, act, done }: { r: PReg; act: RegActions; done: () => Promise<unknown> }) {
  const o = r.otp!
  const need = (['mobile', 'email'] as const).filter((k) => (o.wanted === k || o.wanted === 'both') && !o[k])
  const [code, setCode] = useState({ mobile: '', email: '' })
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(t) }, [])
  const go = useMutation({ mutationFn: () => act.edit!.otp(r.id, code), onSuccess: async () => { setCode({ mobile: '', email: '' }); await done() } })
  const left = Math.max(0, Math.round((new Date(o.until).getTime() - now) / 1000))
  if (!left) return null
  if (!need.length) return <div role="status" className="flex items-center gap-3 rounded-2xl bg-leaf-soft p-5"><Tick /><p><b className="font-semibold">Thank you. We have the code.</b><br /><span className="text-dim">Nothing else is needed now.</span></p></div>
  return (
    <form className="rounded-2xl border-2 border-saffron bg-saffron-soft p-5 @2xl:p-6" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
      <h2 className="text-xl font-bold tracking-tight">OTP needed now</h2>
      <p className="mt-0.5">Type the {need.length > 1 ? 'two codes' : 'code'} the GST portal has just sent to your {need.join(' and your ')}.</p>
      <div className="mt-4 grid gap-4 @2xl:grid-cols-2">
        {need.map((k) => <label key={k} className="block"><span className="mb-1.5 block font-semibold">{k === 'mobile' ? 'Code on your mobile' : 'Code in your email'}</span><input inputMode="numeric" autoComplete="one-time-code" maxLength={8} disabled={!act.edit} value={code[k]} onChange={(e) => setCode({ ...code, [k]: e.target.value.replace(/\D/g, '') })} className="h-14 w-full rounded-xl border border-[#cfc6e2] bg-white text-center text-2xl font-bold tracking-[0.3em] focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-[#a57efd]" /></label>)}
      </div>
      <button className={cn(BTN, SOLID, 'mt-4 min-h-12 w-full @2xl:w-auto @2xl:px-8')} disabled={!act.edit || go.isPending || !need.some((k) => code[k].length >= 4)}>{go.isPending ? 'Sending…' : 'Send the code'}</button>
      <Oops e={go.error} />
      <p className="mt-3 text-[13.5px] text-dim">Valid for {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')} minutes. Type it only here. Never tell an OTP to an unknown caller.</p>
    </form>
  )
}

function Questions({ r, q, firm, act, done }: { r: PReg & { choices: Choices }; q: NonNullable<PReg['questions']>; firm: string; act: RegActions; done: () => Promise<unknown> }) {
  const [edit, setEdit] = useState<{ d: Details; rev: number } | null>(null)
  const [open, setOpen] = useState(!q.answered)
  const [said, setSaid] = useState('')
  const box = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!edit) return
    const stay = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stay)
    return () => window.removeEventListener('beforeunload', stay)
  }, [edit])
  const save = useMutation({
    mutationFn: (fin: boolean) => act.edit!.answer(r.id, { details: edit?.d ?? q.details, rev: edit?.rev ?? q.rev, done: fin }),
    onSuccess: async (_, fin) => { await done(); setEdit(null); setSaid(fin ? '' : 'Saved. You can come back and finish it later.'); if (fin) { setOpen(false); box.current?.scrollIntoView({ block: 'start' }) } },
  })
  return (
    <section ref={box}>
      {!open ? (
        <div className="flex flex-wrap items-center gap-3 rounded-2xl bg-leaf-soft p-5"><Tick /><p className="min-w-0 flex-1 basis-52"><b className="font-semibold">Thank you. We have your answers.</b><br /><span className="text-dim">We will check them and send the list of documents.</span></p><button className={cn(BTN, LIGHT)} onClick={() => setOpen(true)}>Change an answer</button></div>
      ) : (
        <>
          <H2>About your business</H2>
          <p className="-mt-1 mb-4 text-dim">Answer what you know. {firm} will check everything with your papers before applying.</p>
          <div className="grid gap-4"><RegForm client off={!act.edit} d={edit?.d ?? q.details} set={(d) => { setSaid(''); setEdit({ d, rev: edit?.rev ?? q.rev }) }} choices={r.choices} /></div>
          <Oops e={save.error} />
          {said && <p role="status" className="mt-3 rounded-xl bg-leaf-soft px-4 py-3 text-leaf">{said}</p>}
          <div className="mt-5 grid gap-3 @2xl:flex"><button className={cn(BTN, SOLID, 'min-h-12')} disabled={!act.edit || save.isPending} onClick={() => save.mutate(true)}>{save.isPending ? 'Sending…' : 'Send my answers'}</button><button className={cn(BTN, LIGHT, 'min-h-12')} disabled={!act.edit || !edit || save.isPending} onClick={() => save.mutate(false)}>Save and finish later</button></div>
        </>
      )}
    </section>
  )
}

function Doc({ i, act, done, filed }: { i: Item; act: RegActions; done: () => Promise<unknown>; filed: boolean }) {
  const input = useRef<HTMLInputElement>(null)
  const send = useMutation({ mutationFn: (files: File[]) => act.edit!.send(i.id, files), onSuccess: done })
  const drop = useMutation({ mutationFn: (f: number) => act.edit!.drop(f), onSuccess: done })
  const get = useMutation({ mutationFn: () => act.edit!.letter(i.id, i.name.replace(/,? signed.*$/, '')) })
  const again = i.status === 'again', ok = i.status === 'ok', here = i.status === 'check'
  return (
    <div className={cn('mb-3 rounded-2xl border px-4 py-3.5 @2xl:px-5', again ? 'border-saffron ring-1 ring-saffron' : 'border-hair')}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <div className="min-w-0 flex-1 basis-56">
          <b className="block break-words font-semibold">{i.name}</b>
          <span className={cn('block text-[13.5px]', ok || here ? 'text-leaf' : again ? 'font-medium text-[#8a5200]' : 'text-dim')}>{ok ? 'Received and checked' : here ? 'Received. We are checking it' : again ? `Please send again: ${i.reply}` : [i.help, !i.must && 'This can come later.'].filter(Boolean).join(' ')}</span>
        </div>
        {ok ? <Tick /> : !filed && (
          <div className="grid w-full gap-2 @2xl:flex @2xl:w-auto">
            {i.paper && <button className={cn(BTN, LIGHT)} disabled={!act.edit || get.isPending} onClick={() => get.mutate()}><Download className="h-4.5 w-4.5" /> Download the letter</button>}
            <input ref={input} type="file" multiple hidden accept={i.photo ? '.jpg,.jpeg,.png' : '.pdf,.jpg,.jpeg,.png'} onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; if (f.length) send.mutate(f) }} />
            <button className={cn(BTN, here ? LIGHT : SOLID)} disabled={!act.edit || send.isPending} onClick={() => input.current?.click()}><Upload className="h-4.5 w-4.5" /> {send.isPending ? 'Sending…' : here ? 'Send more' : i.paper ? 'Send the signed copy' : 'Send'}</button>
          </div>
        )}
      </div>
      {i.files.length > 0 && !ok && <ul className="mt-2.5 grid gap-1 border-t border-hair pt-2.5">{i.files.map((f) => <li key={f.id} className="flex items-center gap-2 text-[13.5px]"><FileText className="h-4 w-4 shrink-0 text-violet" /><span className="min-w-0 flex-1 break-all">{f.filename} <span className="text-dim">{sizeText(f.size)}</span></span>{here && act.edit && !filed && <button aria-label={`Remove ${f.filename}`} disabled={drop.isPending} onClick={() => window.confirm(`Remove ${f.filename}?`) && drop.mutate(f.id)} className={cn('grid h-11 w-11 place-items-center rounded-xl text-dim hover:bg-tint hover:text-danger', FOCUS)}><Trash2 className="h-4 w-4" /></button>}</li>)}</ul>}
      <Oops e={send.error ?? drop.error ?? get.error} />
    </div>
  )
}
