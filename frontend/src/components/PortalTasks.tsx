import { CalendarDays, ChevronRight, FileText, IdCard, Paperclip, Plus, X } from 'lucide-react'
import { useRef, useState } from 'react'
import { ACCEPT, BTN, FOCUS, H1, H2, STEPS, Steps, Tag, dayMonth, plural, sizeText, type Props, type Stage } from '@/components/PortalHome'
import { cn, fmtDate } from '@/lib/utils'

export type TFile = { id: number; filename: string; size: number; sent_at: string }
export type PTask = { id: number; title: string; details: string | null; due_on: string; stage: Stage | 'cancelled' | 'closed'; note: string | null; ref_number: string | null; completed_on: string | null; created_at: string; files: TFile[] }
export type NewTask = { title: string; details: string; due_on: string; files: File[] }
/** Each rejects with what went wrong. */
export type TaskActions = { create: (t: NewTask) => Promise<unknown>; addFiles: (t: PTask, files: File[]) => Promise<unknown>; cancel: (t: PTask) => Promise<unknown> }

const LIGHT = 'bg-white text-violet shadow-[inset_0_0_0_1.5px_#cdbdf0] hover:bg-tint'
const BOX = 'w-full rounded-xl border border-[#cfc6e2] bg-white px-4 text-base focus-visible:outline-3 focus-visible:outline-offset-2 focus-visible:outline-[#a57efd]'
const IDEAS = ['Form 145 / 146', 'Provisional financials', 'Turnover certificate', 'Projected financials for a loan', 'Reply to a notice']
const inDays = (n: number) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toLocaleDateString('en-CA') }
const open = (t: PTask) => !['done', 'cancelled', 'closed'].includes(t.stage)
const Oops = ({ e }: { e: string }) => (e ? <p role="alert" className="rounded-xl bg-danger/10 px-4 py-3 text-danger">{e}</p> : null)

const LABEL: Partial<Record<PTask['stage'], string>> = { sent: 'Sent', new: 'Received', cancelled: 'Cancelled', closed: 'Closed' }
const LINE: Partial<Record<PTask['stage'], string>> = {
  sent: 'We have your task. It reaches our team within a minute or two.',
  new: 'Our team has your task and will start on it soon.',
  progress: 'We are working on this. Nothing is needed from you now.',
  review: 'The work is done and is being checked.',
  you: 'We need something from you to go ahead. Please talk to us if you are not sure what.',
}

export function TasksPage({ data, onTaskFile, tasks, registration, onRegistration }: Props & { onRegistration: (id: number) => void }) {
  const [making, setMaking] = useState(false)
  const now = data.tasks.filter(open)
  const over = data.tasks.filter((t) => !open(t))
  const [shown, setShown] = useState<number | null>(() => (now.find((t) => t.stage === 'you') ?? now[0])?.id ?? null)
  if (making) return <NewTaskForm tasks={tasks} register={data.level === 'admin' && registration.edit ? async () => onRegistration(await registration.edit!.start()) : undefined} onDone={() => { setMaking(false); setShown(null); window.scrollTo(0, 0) }} />
  return (
    <>
      <div className="flex flex-wrap items-start justify-between gap-x-4 @2xl:mb-2">
        <H1 sub="Ask us for any work, and see how far it is">Tasks</H1>
        {data.tasks_on && <button className={cn(BTN, 'mb-5 w-full bg-violet text-white hover:bg-violet-dark @2xl:w-auto')} disabled={!tasks} onClick={() => setMaking(true)}><Plus className="h-5 w-5" /> New task</button>}
      </div>
      {!data.tasks.length && (
        <div className="rounded-2xl bg-tint p-6 @2xl:p-8">
          <h2 className="text-[19px] font-bold tracking-tight">Need something from us?</h2>
          <p className="mt-1 max-w-xl text-dim">Create a task for a certificate, a report, a notice or any other work. It goes straight to the person who handles your company.</p>
          <ul className="mt-4 flex flex-wrap gap-2">{IDEAS.map((x) => <li key={x} className="rounded-full bg-white px-3.5 py-1.5 text-[13.5px] font-medium text-plum">{x}</li>)}</ul>
        </div>
      )}
      {now.length > 0 && <H2 note={<span className="text-dim">{plural(now.length, 'task')}</span>}>Open</H2>}
      {now.map((t) => <Row key={t.id} t={t} isOpen={shown === t.id} onToggle={() => setShown(shown === t.id ? null : t.id)} tasks={tasks} onTaskFile={onTaskFile} />)}
      {over.length > 0 && <div className="mt-7"><H2 note={<span className="text-dim">{plural(over.length, 'task')}</span>}>Finished</H2></div>}
      {over.map((t) => <Row key={t.id} t={t} isOpen={shown === t.id} onToggle={() => setShown(shown === t.id ? null : t.id)} onTaskFile={onTaskFile} />)}
    </>
  )
}

function Row({ t, isOpen, onToggle, tasks, onTaskFile }: { t: PTask; isOpen: boolean; onToggle: () => void; tasks?: TaskActions } & Pick<Props, 'onTaskFile'>) {
  const input = useRef<HTMLInputElement>(null)
  const [busy, setBusy] = useState(false)
  const [sure, setSure] = useState(false)
  const [err, setErr] = useState('')
  const run = async (f: () => Promise<unknown>) => {
    setBusy(true)
    setErr('')
    try { await f(); setSure(false) } catch (e) { setErr((e as Error).message) } finally { setBusy(false) }
  }
  const gone = t.stage === 'cancelled' || t.stage === 'closed'
  const step = { sent: 0, new: 1, progress: 2, you: 2, review: 3, done: 4, cancelled: 0, closed: 0 }[t.stage]
  const waits = t.stage === 'you'
  return (
    <article className={cn('mb-3 overflow-hidden rounded-2xl border', waits ? 'border-saffron ring-1 ring-saffron' : 'border-hair')}>
      <button aria-expanded={isOpen} onClick={onToggle} className={cn('grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-1 px-4 py-3.5 text-left @3xl:px-5', FOCUS)}>
        <span className="min-w-0"><b className="block break-words text-base font-semibold">{t.title}</b><span className="text-[13.5px] text-dim">{t.stage === 'done' ? t.completed_on && `Completed ${dayMonth(t.completed_on)}` : gone ? `Created ${dayMonth(t.created_at.slice(0, 10))}` : `Due ${dayMonth(t.due_on)}`}{t.files.length > 0 && `, ${plural(t.files.length, 'file')}`}</span></span>
        {gone ? <span className="rounded-full bg-[#efedf4] px-3 py-1 text-[13px] font-semibold text-[#544c69]">{LABEL[t.stage]}</span> : <Tag stage={t.stage as Stage}>{LABEL[t.stage]}</Tag>}
      </button>
      {isOpen && (
        <div className="grid gap-4.5 px-4 pb-5 pt-1 @3xl:px-5">
          {!gone && <Steps names={['Sent', 'Received', ...STEPS.slice(1)]} step={step} />}
          {!gone && t.stage !== 'done' && (
            <div className={cn('rounded-xl px-4 py-3.5', waits ? 'bg-saffron-soft text-[#5e3a00]' : 'bg-tint')}>
              <b className={cn('mb-0.5 block font-semibold', waits && 'text-ink')}>{waits ? 'What we need from you' : 'Where it stands'}</b>
              <span className="whitespace-pre-line break-words">{t.note ?? LINE[t.stage]}</span>
            </div>
          )}
          {t.stage === 'closed' && <p className="text-dim">Your accountant closed this task. Please talk to them if you still need it.</p>}
          {t.ref_number && <p>Reference number: <b className="break-all font-semibold">{t.ref_number}</b></p>}
          {t.details && <div><b className="block font-semibold">Details</b><p className="whitespace-pre-line break-words text-dim">{t.details}</p></div>}
          {t.files.length > 0 && (
            <ul aria-label="Files" className="grid gap-1.5">
              {t.files.map((f) => <li key={f.id} className="flex items-center gap-2 text-[13.5px] text-dim"><FileText className="h-4 w-4 shrink-0" /><button className={cn('min-h-9 break-all text-left font-medium text-violet hover:underline', FOCUS)} onClick={() => onTaskFile(f)}>{f.filename}</button><span className="whitespace-nowrap">{sizeText(f.size)}</span></li>)}
            </ul>
          )}
          <Oops e={err} />
          {!gone && t.stage !== 'done' && (sure ? (
            <div className="flex flex-wrap items-center gap-3 rounded-xl bg-[#efedf4] px-4 py-3">
              <span className="flex-1 basis-52">Cancel this task? Our team will not work on it.</span>
              <button className={cn(BTN, 'bg-danger text-white hover:opacity-90')} disabled={busy} onClick={() => run(() => tasks!.cancel(t))}>Yes, cancel it</button>
              <button className={cn(BTN, LIGHT)} disabled={busy} onClick={() => setSure(false)}>Keep it</button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <input ref={input} type="file" multiple hidden accept={ACCEPT} onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; if (f.length) void run(() => tasks!.addFiles(t, f)) }} />
              <button className={cn(BTN, waits ? 'bg-violet text-white hover:bg-violet-dark' : LIGHT)} disabled={!tasks || busy} onClick={() => input.current?.click()}><Paperclip className="h-4.5 w-4.5" /> {busy ? 'Sending…' : waits ? 'Send files' : 'Add files'}</button>
              {(t.stage === 'sent' || t.stage === 'new') && <button className={cn('min-h-11 px-2 font-semibold text-dim underline underline-offset-4 disabled:opacity-50', FOCUS)} disabled={!tasks || busy} onClick={() => setSure(true)}>Cancel task</button>}
            </div>
          ))}
        </div>
      )}
    </article>
  )
}

function NewTaskForm({ tasks, register, onDone }: { tasks?: TaskActions; /** starts a GST registration and opens it */ register?: () => Promise<void>; onDone: () => void }) {
  const [f, setF] = useState<NewTask>({ title: '', details: '', due_on: '', files: [] })
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const quick = [{ label: 'In 3 days', d: inDays(3) }, { label: 'In a week', d: inDays(7) }, { label: 'In 2 weeks', d: inDays(14) }]
  const send = async () => {
    setBusy(true)
    setErr('')
    try { await tasks!.create(f); onDone() } catch (e) { setErr((e as Error).message); setBusy(false) }
  }
  return (
    <form className="max-w-2xl" onSubmit={(e) => { e.preventDefault(); void send() }}>
      <H1 sub="It goes to the person who handles your company">New task</H1>
      {register && (
        <button type="button" disabled={busy} onClick={() => { setBusy(true); setErr(''); register().catch((e: Error) => { setErr(e.message); setBusy(false) }) }} className={cn('mb-6 flex w-full items-center gap-4 rounded-2xl bg-tint px-5 py-4 text-left hover:bg-[#e9e1fa]', FOCUS)}>
          <IdCard className="h-6 w-6 shrink-0 text-violet" /><span className="min-w-0 flex-1"><b className="block font-semibold">New GST registration</b><span className="text-[13.5px] text-dim">Answer a few questions, and we tell you which documents are needed</span></span><ChevronRight className="h-5 w-5 shrink-0 text-violet" />
        </button>
      )}
      <div className="grid gap-6">
        <div>
          <label htmlFor="t-title" className="mb-1.5 block font-semibold">What do you need?</label>
          <input id="t-title" autoFocus required maxLength={200} placeholder="For example, Net worth certificate" value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} className={cn(BOX, 'h-12')} />
          {!f.title && <div className="mt-2.5 flex flex-wrap gap-2">{IDEAS.map((x) => <button key={x} type="button" onClick={() => setF({ ...f, title: x })} className={cn('min-h-9 rounded-full bg-tint px-3.5 text-[13.5px] font-medium text-plum hover:bg-[#e9e1fa]', FOCUS)}>{x}</button>)}</div>}
        </div>
        <div>
          <label htmlFor="t-details" className="mb-1.5 block font-semibold">Details <span className="font-normal text-dim">(optional)</span></label>
          <textarea id="t-details" rows={4} maxLength={1000} placeholder="What it is for, and anything we should know" value={f.details} onChange={(e) => setF({ ...f, details: e.target.value })} className={cn(BOX, 'py-3')} />
        </div>
        <div>
          <label htmlFor="t-due" className="mb-1.5 block font-semibold">When do you need it?</label>
          <div className="flex flex-wrap items-center gap-2">
            {quick.map((x) => <button key={x.label} type="button" aria-pressed={f.due_on === x.d} onClick={() => setF({ ...f, due_on: x.d })} className={cn('min-h-11 rounded-xl px-4 font-medium', FOCUS, f.due_on === x.d ? 'bg-plum text-white' : 'bg-tint text-plum hover:bg-[#e9e1fa]')}>{x.label}</button>)}
            <input id="t-due" type="date" required min={inDays(0)} value={f.due_on} onChange={(e) => setF({ ...f, due_on: e.target.value })} className={cn(BOX, 'h-11 w-auto')} />
          </div>
          {f.due_on && <p className="mt-2 flex items-center gap-1.5 text-[13.5px] text-dim"><CalendarDays className="h-4 w-4" /> {fmtDate(f.due_on)}. We will tell you here if it needs more time.</p>}
        </div>
        <div>
          <span className="mb-1.5 block font-semibold">Files <span className="font-normal text-dim">(optional)</span></span>
          <input ref={input} type="file" multiple hidden accept={ACCEPT} onChange={(e) => { const x = [...(e.target.files ?? [])]; e.target.value = ''; setF((o) => ({ ...o, files: [...o.files, ...x.filter((n) => !o.files.some((h) => h.name === n.name && h.size === n.size))].slice(0, 20) })) }} />
          {f.files.length > 0 && (
            <ul className="mb-2.5 grid gap-1.5">
              {f.files.map((x, k) => <li key={x.name + x.size} className="flex items-center gap-2.5 rounded-xl bg-tint py-1 pl-4 pr-1"><FileText className="h-4 w-4 shrink-0 text-violet" /><span className="min-w-0 flex-1 truncate">{x.name}</span><span className="whitespace-nowrap text-[13.5px] text-dim">{sizeText(x.size)}</span><button type="button" aria-label={`Remove ${x.name}`} onClick={() => setF({ ...f, files: f.files.filter((_, i) => i !== k) })} className={cn('grid h-10 w-10 place-items-center rounded-lg hover:bg-white', FOCUS)}><X className="h-4 w-4" /></button></li>)}
            </ul>
          )}
          <button type="button" className={cn(BTN, LIGHT)} onClick={() => input.current?.click()}><Paperclip className="h-4.5 w-4.5" /> {f.files.length ? 'Add more files' : 'Add files'}</button>
        </div>
        <Oops e={err} />
        <div className="flex flex-wrap gap-3">
          <button className={cn(BTN, 'min-w-40 bg-violet text-white hover:bg-violet-dark')} disabled={busy || !f.title.trim() || !f.due_on}>{busy ? 'Sending…' : 'Send task'}</button>
          <button type="button" className={cn(BTN, LIGHT)} disabled={busy} onClick={onDone}>Go back</button>
        </div>
      </div>
    </form>
  )
}
