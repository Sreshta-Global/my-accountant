import { useMutation } from '@tanstack/react-query'
import { Check, Copy, Download } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { today } from '@/lib/roc'
import type { PlacePart } from '@/lib/rocPlace'
import type { Appointment, SeatMeeting } from '@/lib/rocSeat'
import { cn } from '@/lib/utils'
import { Refused } from '../payroll/shared'
import { AddPaper, Field, Papers, useFresh, useSave, useSuper } from './shared'
import { Box, Say } from './yearParts'

// Parts of the page of a work that goes to a meeting: an appointment, a Director who leaves, a resolution.

export const Paras = ({ text }: { text: string }) => <div className="space-y-2.5 text-justify text-sm leading-relaxed">{text.split('\n').map((y, i) => <p key={i}><Say text={y.replace(/^(RESOLVED (?:FURTHER )?THAT)/i, '**$1**')} /></p>)}</div>

export function StepList({ steps, go }: { steps: Appointment['steps']; go: (t: string) => void }) {
  return <Box tight title="What to do"><ol className="divide-y divide-border">{steps.map((s, i) => <li key={s.text} className="flex items-start gap-3 px-4 py-3 text-sm"><span className={cn('grid h-6 w-6 shrink-0 place-items-center rounded-full text-xs font-semibold', s.done ? 'bg-success/15 text-success' : s.late ? 'bg-danger/15 text-danger' : 'bg-muted text-muted-foreground')}>{s.done ? <Check aria-label="Done" className="h-3.5 w-3.5" /> : i + 1}</span>
      <div className="min-w-0 flex-1"><p className="font-medium">{s.text}</p><p className="text-xs text-muted-foreground">{s.note}{s.by && !s.done && <span className={cn(s.late && 'text-danger')}>{s.note && '. '}Last date {dmy(s.by)}</span>}</p></div><Button size="sm" variant="outline" onClick={() => go(s.tab)}>Open</Button></li>)}</ol></Box>
}

export function Kept({ d, url, only }: { d: Pick<Appointment, 'kept' | 'can' | 'delete'>; url: string; only?: string[] }) {
  const boss = useSuper()
  const rows = d.kept.filter((k) => !only || only.includes(k.key))
  return rows.length ? <Box tight title="Signed papers"><ul className="divide-y divide-border text-sm">{rows.map((k) => <li key={k.key} className="px-4 py-2.5"><div className="flex items-center justify-between gap-3"><span className="font-medium">{k.name}</span>{d.can.prepare && <AddPaper url={`${url}/files/${k.key}`} label="Add" />}</div><Papers files={k.files} canDrop={d.can.approve && (boss || !d.delete.done)} /></li>)}</ul></Box> : null
}

type Meets<P extends PlacePart> = { can: Appointment['can']; marks: Partial<Record<P, string>>; meetings: Record<P, { id: number; on: string; no: string; held: boolean }[]> } & Record<P, SeatMeeting | null>

export function MeetingBox<P extends PlacePart>({ d, part, url }: { d: Meets<P>; part: P; url: string }) {
  const fresh = useFresh()
  const m = d[part] as SeatMeeting | null, board = part !== 'general', mark = d.marks[part]
  const [pick, setPick] = useState('')
  const [on, setOn] = useState('')
  const put = useMutation({ mutationFn: () => api(`${url}/${part}/meeting`, { body: pick && pick !== 'new' ? { meeting: Number(pick) } : { on } }), onSuccess: fresh })
  const off = useMutation({ mutationFn: () => api(`${url}/${part}/meeting`, { method: 'DELETE' }), onSuccess: async () => { setPick(''); await fresh() } })
  return <Box title={m ? `${m.type === 'Board' ? 'Board meeting' : m.title} of ${dmy(m.on)}${m.no ? `, No. ${m.no}` : ''}` : board ? 'Which Board meeting?' : 'Which meeting of the members?'} side={m?.held && <Badge tone="info">Held</Badge>}>{m ? <div className="space-y-3 text-sm">
      <p>{m.ready ? `Notice ${m.notice_on ? `sent on ${dmy(m.notice_on)}` : 'date not typed'}. ${m.came[0]} of ${m.came[1]} ${board ? 'Directors' : 'members'} marked as present.` : 'Open the meeting to type its time, the chair, the notice date and who was present.'}</p>{m.extra.length > 0 && <p className="text-muted-foreground">Also on the agenda: {m.extra.join(', ')}</p>}<div className="flex flex-wrap gap-2"><Link to={`/roc/compliances/meeting/${m.id}`}><Button type="button" size="sm" variant={m.ready ? 'outline' : 'default'}>Open the meeting</Button></Link>{d.can.prepare && !mark && !m.held && <Button size="sm" variant="outline" disabled={off.isPending} onClick={() => off.mutate()}>Take it off this agenda</Button>}</div><Refused e={off.error as Error | null} /></div>
      : d.can.prepare ? <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => { e.preventDefault(); put.mutate() }}><Field label="Meeting"><Select required className="w-72" value={pick} onChange={(e) => setPick(e.target.value)}><option value="">Choose</option><option value="new">{board ? 'A new Board meeting' : 'A separate meeting, EGM'}</option>{d.meetings[part].map((x) => <option key={x.id} value={x.id}>{dmy(x.on)}{x.no ? `, ${board ? 'No. ' : ''}${x.no}` : ''}{x.held ? ', held' : ''}</option>)}</Select></Field>{pick === 'new' && <Field label="Date of the meeting"><Input required type="date" value={on} onChange={(e) => setOn(e.target.value)} /></Field>}<Button disabled={put.isPending}>Put it on the agenda</Button><Refused e={put.error as Error | null} /></form> : <p className="text-sm text-muted-foreground">Not on the agenda of a meeting yet.</p>}</Box>
}

export function Extract({ name, by, m }: { name: string; by: number | null; m: SeatMeeting }) {
  const get = useSave()
  if (!m.held || m.item === null || m.result === 'lost') return null
  return <><div className="flex items-start justify-between gap-3 border-t border-border px-4 py-2.5 text-sm"><div><p className="font-medium">Extract of the resolution</p><p className="text-xs text-muted-foreground">Certified true copy, dated today</p></div><div className="flex shrink-0 gap-1.5">{(['docx', 'pdf'] as const).map((k) => <Button key={k} size="sm" variant="outline" disabled={get.isPending} aria-label={`Extract, ${k === 'pdf' ? 'PDF' : 'Word'}`} onClick={() => get.mutate({ url: `/api/roc/meetings/${m.id}/extract.${k}?items=${m.item}&on=${today()}${by ? `&by=${by}` : ''}`, name: `Extract ${m.on} ${name}.${k}` })}><Download className="h-3.5 w-3.5" /> {k === 'pdf' ? 'PDF' : 'Word'}</Button>)}</div></div><Refused e={get.error as Error | null} /></>
}

export function FormRows({ title, rows }: { title: string; rows: [string, string][] }) {
  const [copied, setCopied] = useState('')
  const copy = async (k: string, v: string) => { try { await navigator.clipboard.writeText(v); setCopied(k) } catch { setCopied('') } }
  return <Box tight title={title}><div className="relative overflow-x-auto"><table className="w-full text-sm"><tbody className="divide-y divide-border">{rows.map(([k, v]) => <tr key={k}><td className="px-4 py-2 text-muted-foreground">{k}</td><td className="py-2 font-medium"><Say text={v} /></td><td className="px-4 py-2 text-right"><Button size="sm" variant="outline" aria-label={`Copy ${k}`} onClick={() => copy(k, v)}>{copied === k ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}</Button></td></tr>)}</tbody></table></div></Box>
}

export function FileIt({ d, f, wait }: { d: Pick<Appointment, 'client' | 'can'>; f: Omit<Appointment['forms'][number], 'part'>; wait: string }) {
  const fresh = useFresh()
  const [srn, setSrn] = useState('')
  const boss = useSuper()
  const [on, setOn] = useState(today())
  const mark = useMutation({ mutationFn: (undo: boolean) => (undo ? api(`/api/roc/clients/${d.client}/done/${f.key}`, { method: 'DELETE' }) : api(`/api/roc/clients/${d.client}/done`, { method: 'PUT', body: { key: f.key, on, srn } })), onSuccess: fresh })
  return <Box title="Filing">{!f.ready || !f.key ? <p className="text-sm text-muted-foreground">{wait}</p> : f.done ? <div className="space-y-2 text-sm"><p>Filed on {dmy(f.done.on)}, SRN {f.done.srn}.</p>{boss && <button type="button" className="cursor-pointer text-primary hover:underline" disabled={mark.isPending} onClick={() => mark.mutate(true)}>Take this mark away</button>}<Refused e={mark.error as Error | null} /></div>
    : <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); mark.mutate(false) }}><p>Last date <b className={cn(f.by! < today() && 'text-danger')}>{dmy(f.by!)}</b></p>{d.can.prepare && <><Field label="SRN"><Input required maxLength={30} value={srn} onChange={(e) => setSrn(e.target.value)} /></Field><Field label="Filed on"><Input required type="date" max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field><Button disabled={mark.isPending}>Mark as filed</Button></>}<Refused e={mark.error as Error | null} /></form>}</Box>
}
