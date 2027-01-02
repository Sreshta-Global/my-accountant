import { useMutation, useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import type { RocRules } from '@/lib/roc'
import { Dialog } from '../Registrations'
import { Head, Refused } from '../payroll/shared'
import { Field, Table, Tabs, useFresh } from './shared'
import { McaKeyCard } from './FromMca'
import { StandardWords } from './StandardWords'

export function RocRulesPage() {
  const fresh = useFresh()
  const [q, setQ] = useSearchParams()
  const tab = (['words', 'mca'] as const).find((t) => t === q.get('tab')) ?? 'dates'
  const words = tab !== 'dates'
  const { data: d, error } = useQuery<RocRules>({ queryKey: ['roc-rules'], queryFn: () => api('/api/roc/rules') })
  const [edit, setEdit] = useState<RocRules['forms'][number] | null>(null)
  const [f, setF] = useState({ fy: '', on: '', source: '' })
  const save = useMutation({ mutationFn: () => api(`/api/roc/rules/${edit!.key}`, { method: 'PUT', body: { ...f, on: f.on || null } }), onSuccess: async () => { setEdit(null); await fresh() } })
  const check = useMutation({ mutationFn: () => api('/api/roc/rules/checked', { method: 'POST' }), onSuccess: fresh })
  const old = d ? Math.floor((Date.now() - new Date(d.checked.on).getTime()) / 86_400_000) : 0
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Forms and rules" about="The last date of each form, the words of the standard resolutions, and the key for MCA's open data." />
      <Tabs label="Parts of the rules" tabs={[['dates', 'Last dates'], ['words', 'Standard resolutions'], ['mca', 'MCA data']] as const} at={tab} go={(t) => setQ(t !== 'dates' ? { tab: t } : {}, { replace: true })} />
      {tab === 'words' && <StandardWords />}
      {tab === 'mca' && <McaKeyCard />}
      <Refused e={(error ?? check.error) as Error | null} />
      {d && !words && <>
        <Card className={old > 31 ? 'border-warning/50 bg-warning/10' : ''}><CardContent className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm"><div><p className="font-medium">{old > 31 ? 'These dates need to be checked again' : `Last checked on ${dmy(d.checked.on)}${d.checked.by ? ` by ${d.checked.by}` : ''}`}</p><p className="text-muted-foreground">{old > 31 && `Last checked on ${dmy(d.checked.on)}. `}The list was made from professional websites, as the MCA site could not be read. Compare it with mca.gov.in once a month.</p></div>{d.can_change && <Button variant="outline" disabled={check.isPending} onClick={() => check.mutate()}>I have checked it today</Button>}</CardContent></Card>
        <Table heads={['Form', 'For whom', 'Last date', 'Under', 'Later last date']} empty="" rows={d.forms.map((x) => [<><span className="font-medium">{x.form}</span><span className="block text-xs text-muted-foreground">{x.what}</span></>, x.who, x.when, x.law,
          x.later ? <div className="space-y-1">{x.later.map((l) => <p key={l.fy}>FY {l.fy}: {dmy(l.on)}<span className="block text-xs text-muted-foreground">{l.source}</span></p>)}{d.can_change && <button type="button" className="cursor-pointer whitespace-nowrap text-primary hover:underline" onClick={() => { const y = x.later![0]; setF({ fy: y?.fy ?? d.years[0], on: y?.on ?? '', source: y?.source ?? '' }); save.reset(); setEdit(x) }}>{x.later.length ? 'Change' : 'Add a later date'}</button>}</div> : ''])} />
      </>}
      {edit && d && <Dialog title={`Later last date, ${edit.form}`} close={() => setEdit(null)}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
        <div className="grid gap-3 sm:grid-cols-2"><Field label="Financial year"><Select value={f.fy} onChange={(e) => { const l = edit.later?.find((x) => x.fy === e.target.value); setF({ fy: e.target.value, on: l?.on ?? '', source: l?.source ?? '' }) }}>{d.years.map((y) => <option key={y} value={y}>{y}</option>)}</Select></Field><Field label="Last date without extra fee"><Input type="date" value={f.on} onChange={(e) => setF({ ...f, on: e.target.value })} /></Field><Field wide label="Circular or notification"><Input maxLength={300} value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })} /></Field></div>
        <p className="text-xs text-muted-foreground">It counts for every company. Leave the date empty to go back to the app's own date.</p><Refused e={save.error as Error | null} /><div className="flex justify-end"><Button disabled={save.isPending}>Save</Button></div></form></Dialog>}
    </div>
  )
}
