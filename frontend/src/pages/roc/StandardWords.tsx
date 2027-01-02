import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { api } from '@/lib/api'
import type { Book, StandardRow } from '@/lib/rocPass'
import { Dialog } from '../Registrations'
import { Refused } from '../payroll/shared'
import { AREA, Field, useFresh } from './shared'
import { Box } from './yearParts'

/** The words of the standard resolutions, for the whole firm. */
export function StandardWords() {
  const { data: b, error } = useQuery<Book>({ queryKey: ['roc-standard'], queryFn: () => api('/api/roc/standard') })
  const [see, setSee] = useState<StandardRow | null>(null)
  return <><p className="text-sm text-muted-foreground">{b?.can_change ? 'A change here counts for every company, in every resolution not passed yet.' : 'Only a Super Admin can change these words.'} For one company only, change the words in its own resolution.</p><Refused e={error as Error | null} />
    {b && <div className="grid items-start gap-4 lg:grid-cols-2">{[...new Set(b.rows.map((r) => r.group))].map((g) => <Box key={g} tight title={b.groups[g]}><ul className="divide-y divide-border text-sm">{b.rows.filter((r) => r.group === g).map((r) => <li key={r.key} className="flex items-center justify-between gap-3 px-4 py-2"><div><p className="font-medium">{r.title}</p>{r.changed && <Badge tone="info">In the words of the firm</Badge>}</div><Button size="sm" variant="outline" aria-label={`Words of ${r.title}`} onClick={() => setSee(r)}>Words</Button></li>)}</ul></Box>)}</div>}
    {see && b && <Edit key={see.key} r={see} can={b.can_change} close={() => setSee(null)} />}</>
}

function Edit({ r, can, close }: { r: StandardRow; can: boolean; close: () => void }) {
  const fresh = useFresh()
  const [f, setF] = useState({ title: r.title, text: r.text, note: r.note, minutes: r.minutes })
  const after = async () => { await fresh(); close() }
  const save = useMutation({ mutationFn: () => api(`/api/roc/standard/${r.key}`, { method: 'PUT', body: f }), onSuccess: after })
  const back = useMutation({ mutationFn: () => api(`/api/roc/standard/${r.key}`, { method: 'DELETE' }), onSuccess: after })
  const area = (k: 'text' | 'note' | 'minutes', label: string, rows: number, max: number) => <Field label={label}><textarea rows={rows} maxLength={max} readOnly={!can} className={AREA} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} /></Field>
  return <Dialog wide title={r.title} close={close}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
    <Field label="Title"><Input required readOnly={!can} maxLength={300} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></Field>{area('text', 'The resolution', 9, 6000)}{area('note', 'Note in the agenda', 2, 2000)}{area('minutes', 'In the minutes, before the resolution', 3, 4000)}
    <div className="rounded-md bg-muted px-3 py-2 text-xs"><p className="font-medium">The app fills in these. Keep the brackets.</p><p className="mt-1 leading-relaxed text-muted-foreground">{Object.entries(r.names).map(([k, l]) => `{${k}} ${l}`).join(' · ')}</p><p className="mt-1 text-muted-foreground">A part between {'<<'} and {'>>'} is left out when nothing is typed for it.</p></div>
    <Refused e={(save.error ?? back.error) as Error | null} />
    {can && <div className="flex justify-between gap-2">{r.changed ? <Button type="button" variant="outline" disabled={back.isPending} onClick={() => back.mutate()}>Back to the words of the app</Button> : <span />}<Button disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save for the firm'}</Button></div>}</form></Dialog>
}
