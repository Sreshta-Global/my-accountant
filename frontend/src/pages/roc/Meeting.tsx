import { useMutation, useQuery } from '@tanstack/react-query'
import { ArrowDown, ArrowLeft, ArrowUp, Download, Pencil, Trash2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { Link, useLocation, useNavigate, useParams } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { dmy } from '@/lib/drafting'
import { inr, today } from '@/lib/roc'
import type { Item, MeetData, MeetingPage, Piece, There, Words } from '@/lib/rocYear'
import { Dialog } from '../Registrations'
import { Head, Refused, Said } from '../payroll/shared'
import { AREA, AddPaper, EditLine, EditPassed, Field, Papers, Remove, Tabs, useEditing, useFresh, useSave, useSuper } from './shared'
import { Box, Checks, Docs, Read } from './yearParts'

const NEW: Item = { key: 'own', title: null, note: null, minutes: null, resolution: null, kind: 'ordinary', by: null, second: null, result: 'unanimous', dissent: '', interested: [] }
const PARTS = ['title', 'note', 'minutes', 'resolution'] as const

export function RocMeetingPage() {
  const { id } = useParams()
  const { client, setClientOrg } = useAuth()
  const nav = useNavigate()
  const { data: d, error } = useQuery<MeetingPage>({ queryKey: ['roc-meeting', id], queryFn: () => api(`/api/roc/meetings/${id}`), retry: false })
  const [seen, setSeen] = useState(0)
  useEffect(() => { // the top bar follows the meeting, and choosing another company there leaves it
    if (!d) return
    if (seen !== d.client) { setSeen(d.client); if (client?.id !== d.client) setClientOrg(d.client) } else if (client && client.id !== d.client) nav('/roc/compliances/year')
  }, [d, client, seen, setClientOrg, nav])
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Meeting" /><Refused e={error as Error | null} /></div>
  return <Loaded key={`${d.id} ${d.held} ${d.files.length}`} d={d} />
}

type Opt = { id: number; name: string }
const Who = ({ label, v, go, ids, people }: { label: string; v: number | null; go: (i: number | null) => void; ids: number[]; people: Opt[] }) => <Select aria-label={label} value={v ?? ''} onChange={(e) => go(Number(e.target.value) || null)}><option value="">Choose</option>{[...new Set(v ? [...ids, v] : ids)].map((i) => <option key={i} value={i}>{people.find((p) => p.id === i)?.name}</option>)}</Select>

function Loaded({ d }: { d: MeetingPage }) {
  const nav = useNavigate()
  const fresh = useFresh()
  const board = d.type === 'Board', url = `/api/roc/meetings/${d.id}`, back = `/roc/compliances/year?fy=${d.year}&tab=${board ? 'board' : 'agm'}`
  const [tab, setTab] = useState<'meeting' | 'minutes'>(d.held ? 'minutes' : 'meeting')
  const [on, setOn] = useState(d.on)
  const [f, setF] = useState<MeetData>(d.data)
  const [dirty, setDirty] = useState(false)
  const [said, setSaid] = useState('')
  const [edit, setEdit] = useState<number | null>(null)
  const [ask, setAsk] = useState<null | 'held' | 'undo'>(null)
  const [sure, setSure] = useState(false)
  const editing = useEditing()
  const [reason, setReason] = useState('')
  const signed = d.files.length > 0, passed = d.held || signed, can = d.can.prepare && (!passed || !!editing.why)
  const { start } = editing, asked = (useLocation().state as { why?: string } | null)?.why
  useEffect(() => { // the reason was given on the page of its resolutions
    if (asked) { start(asked); setTab('meeting'); nav('.', { replace: true, state: null }) }
  }, [asked, nav, start])
  const set = (x: Partial<MeetData>) => { setSaid(''); setDirty(true); setF((v) => ({ ...v, ...x })) }
  const name = (i: number | null) => d.people.find((p) => p.id === i)?.name ?? ''
  const save = useMutation({ mutationFn: (x: MeetData) => api(url, { method: 'PUT', body: { on, data: x, why: editing.why } }), onSuccess: async () => { const r = await api<MeetingPage>(url); await fresh(); setF(r.data); setDirty(false); setSaid('Saved.') } })
  const boss = useSuper()
  const act = useMutation({ mutationFn: () => (ask === 'undo' ? api(`${url}/undo`, { body: { reason } }) : api(`${url}/held`, { body: { really: sure } })), onSuccess: async () => { setAsk(null); await fresh() } })
  const change = (items: Item[]) => save.mutate({ ...f, items })
  const row = (i: number, x: Partial<There>) => set({ present: f.present.map((p, j) => (j === i ? { ...p, ...x } : p)) })
  const own = (i: number, x: Partial<Item>) => set({ items: f.items.map((p, j) => (j === i ? { ...p, ...x } : p)) })
  const off = d.should.length !== f.present.length || d.should.some((i) => !f.present.some((p) => p.who === i))
  const ids = f.present.map((p) => p.who), here = f.present.filter((p) => p.how !== 'absent').map((p) => p.who)
  const left = d.library.filter((l) => l.key === 'own' || l.key === 'related' || l.key === 'director' || !f.items.some((x) => x.key === l.key))
  const shown = (i: number): Words | undefined => (save.isPending ? undefined : d.told[i])
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title={board ? `Board ${d.title.toLowerCase().replace('no.', 'No.').replace('board ', '')}` : d.title} about={`${d.name}, ${dmy(d.on)}`}>
        <Button variant="outline" onClick={() => nav(back)}><ArrowLeft className="h-4 w-4" /> Annual filing</Button>
        <Remove of={d.delete} what="this meeting" url={url} info={d.held ? 'Its agenda, words and signed papers are deleted for good. Its entry in the company record is cancelled with your reason, and stays to be seen there.' : 'Its agenda and words are deleted for good.'} after={() => nav(back, { replace: true })} />
        {passed && !editing.why && <EditPassed go={(why) => { editing.start(why); setSaid(''); setTab('meeting') }} />}
        {signed ? <Badge tone="high">Minutes signed</Badge> : d.held ? <Badge tone="info">Held</Badge> : d.can.approve && <Button disabled={dirty || d.on > today()} title={dirty ? 'Save first' : d.on > today() ? 'The day of the meeting is still to come' : undefined} onClick={() => { act.reset(); setSure(false); setAsk('held') }}>Record as held</Button>}
      </Head>
      <Tabs label="Parts of the meeting" tabs={[['meeting', 'Meeting'], ['minutes', 'Minutes and extract']] as const} at={tab} go={setTab} />
      <EditLine edit={editing} of={d.edited} stop={() => { save.reset(); setF(d.data); setOn(d.on); setDirty(false) }} /><Said text={said} /><Refused e={save.error as Error | null} />
      <div className="grid items-start gap-4 lg:grid-cols-[1fr_21rem]">
        {tab === 'meeting' ? <fieldset disabled={!can} className="min-w-0 space-y-4">
          <Box title="Day and place"><div className="grid gap-3 sm:grid-cols-3">
            <Field label="Date"><Input type="date" max={d.held ? today() : undefined} value={on} onChange={(e) => { setSaid(''); setDirty(true); setOn(e.target.value) }} /></Field><Field label="Started at"><Input type="time" value={f.start ?? ''} onChange={(e) => set({ start: e.target.value || null })} /></Field><Field label="Ended at"><Input type="time" value={f.end ?? ''} onChange={(e) => set({ end: e.target.value || null })} /></Field>
            {board && <Field label="Meeting number"><Input maxLength={30} value={f.no} onChange={(e) => set({ no: e.target.value })} /></Field>}<Field label="Notice sent on"><Input type="date" value={f.notice_on ?? ''} onChange={(e) => set({ notice_on: e.target.value || null })} /></Field><Field label="Notice signed by"><Who people={d.people} label="Notice signed by" v={f.notice_by} go={(i) => set({ notice_by: i })} ids={board ? ids : d.people.map((p) => p.id)} /></Field>
            <div className="sm:col-span-3"><Field label="Place. Left empty, it is the registered office"><Input maxLength={600} value={f.place} onChange={(e) => set({ place: e.target.value })} /></Field></div>
            <label className="flex items-start gap-2 text-sm sm:col-span-3"><input type="checkbox" className="mt-0.5" checked={f.shorter} onChange={(e) => set({ shorter: e.target.checked })} /><span>Called at shorter notice<span className="block text-xs text-muted-foreground">{board ? 'For urgent business, with less than 7 days of notice.' : 'With less than 21 clear days. Members holding 95% must agree, and a consent is made for each.'}</span></span></label></div></Box>
          <Box tight title={board ? 'Directors' : 'Members'} side={off && can && <Button size="sm" variant="outline" type="button" onClick={() => set({ present: d.should.map((i) => f.present.find((p) => p.who === i) ?? { who: i, how: 'person', by: '' }) })}>Use the list in the company record</Button>}>
            <div className="divide-y divide-border">{f.present.map((p, i) => <div key={p.who} className="flex flex-wrap items-center gap-3 px-4 py-2 text-sm"><span className="min-w-40 flex-1 font-medium">{name(p.who)}{!board && <span className="block text-xs font-normal text-muted-foreground">{inr(d.shares[p.who] ?? 0)} shares</span>}</span>
              <Select className="w-44" aria-label={`How ${name(p.who)} was present`} value={p.how} onChange={(e) => row(i, { how: e.target.value as There['how'] })}><option value="person">In person</option><option value="video">By video</option>{!board && <><option value="proxy">By proxy</option><option value="representative">By representative</option></>}<option value="absent">Absent</option></Select>
              {(p.how === 'proxy' || p.how === 'representative') && <Input className="w-44" maxLength={200} placeholder="Name of that person" aria-label={`Who came for ${name(p.who)}`} value={p.by} onChange={(e) => row(i, { by: e.target.value })} />}</div>)}{!f.present.length && <p className="p-4 text-sm text-muted-foreground">Nobody in the company record on this day. Add {board ? 'Directors' : 'shareholders'} there first.</p>}</div>
            <div className="grid gap-3 border-t border-border p-4 sm:grid-cols-2"><Field label="In the chair"><Who people={d.people} label="In the chair" v={f.chair} go={(i) => set({ chair: i })} ids={here} /></Field><Field label="Others who attended, one on a line: name, as what"><textarea rows={2} className={AREA} placeholder="Ravi Kumar, Partner of the Auditors" value={f.others} onChange={(e) => set({ others: e.target.value })} /></Field></div></Box>
          <Box tight title={board ? 'Agenda' : 'Business'} side={<span className="text-xs text-muted-foreground">Each item brings its own words</span>}>
            <div className="divide-y divide-border">{f.items.map((x, i) => { const w = shown(i); return <div key={i} className="space-y-2 px-4 py-3 text-sm"><div className="flex items-start gap-2"><div className="min-w-0 flex-1"><p className="font-medium">{w?.title || x.title || d.library.find((l) => l.key === x.key)?.label}</p>{!w?.resolution && w && <p className="text-xs text-muted-foreground">To be noted, without a resolution</p>}{x.work && <Link className="text-xs text-primary hover:underline" to={x.key === 'transfer' ? `/roc/compliances/transfer/${x.work}?tab=board` : `/roc/compliances/appointment/${x.work}?tab=${d.type === 'Board' ? 'board' : 'members'}`}>{x.key === 'transfer' ? 'Open the share transfer' : 'Open the appointment'}</Link>}</div>
              {can && <div className="flex shrink-0"><Button type="button" size="icon" variant="ghost" aria-label="Move up" disabled={!i || save.isPending} onClick={() => { const y = [...f.items];[y[i - 1], y[i]] = [y[i], y[i - 1]]; change(y) }}><ArrowUp className="h-4 w-4" /></Button><Button type="button" size="icon" variant="ghost" aria-label="Move down" disabled={i + 1 === f.items.length || save.isPending} onClick={() => { const y = [...f.items];[y[i + 1], y[i]] = [y[i], y[i + 1]]; change(y) }}><ArrowDown className="h-4 w-4" /></Button>
                <Button type="button" size="icon" variant="ghost" aria-label="Change the words" disabled={!w} onClick={() => setEdit(i)}><Pencil className="h-4 w-4" /></Button><Button type="button" size="icon" variant="ghost" aria-label="Take out" disabled={save.isPending} onClick={() => change(f.items.filter((_, j) => j !== i))}><Trash2 className="h-4 w-4" /></Button></div>}</div>
              {(!board || w?.resolution) && <div className="grid gap-2 sm:grid-cols-3">{!board && <><Field label="Proposed by"><Who people={d.people} label="Proposed by" v={x.by} go={(v) => own(i, { by: v })} ids={here} /></Field><Field label="Seconded by"><Who people={d.people} label="Seconded by" v={x.second} go={(v) => own(i, { second: v })} ids={here.filter((y) => y !== x.by)} /></Field></>}
                <Field label="Result"><Select value={x.result} onChange={(e) => own(i, { result: e.target.value as Item['result'] })}><option value="unanimous">Passed unanimously</option><option value="majority">Passed by majority</option><option value="lost">Not passed</option></Select></Field>
                {!board && x.key === 'own' && <Field label="Kind of resolution"><Select value={x.kind} onChange={(e) => own(i, { kind: e.target.value as Item['kind'] })}><option value="ordinary">Ordinary</option><option value="special">Special</option></Select></Field>}
                {x.result === 'majority' && <Field label="Who was against, or did not vote"><Input maxLength={500} value={x.dissent} onChange={(e) => own(i, { dissent: e.target.value })} /></Field>}
                {board && <Field label="Interested Director, if any"><Who people={d.people} label="Interested Director" v={x.interested[0] ?? null} go={(v) => own(i, { interested: v ? [v] : [] })} ids={here} /></Field>}</div>}</div> })}</div>
            {can && <div className="border-t border-border p-4"><Select className="w-80" aria-label="Add an item" value="" disabled={save.isPending} onChange={(e) => { if (e.target.value) change([...f.items, { ...NEW, key: e.target.value }]) }}><option value="">Add an item</option>{left.map((l) => <option key={l.key} value={l.key}>{l.label}</option>)}</Select></div>}</Box>
          {can && <div className="sticky bottom-0 flex items-center justify-end gap-3 border-t border-border bg-background/95 py-3"><div className="flex items-center gap-3">{dirty && <span className="text-sm text-muted-foreground">Not saved yet</span>}<Button type="button" disabled={!dirty || save.isPending} onClick={() => save.mutate(f, { onSuccess: editing.end })}>{save.isPending ? 'Saving…' : 'Save'}</Button></div></div>}
        </fieldset> : <Minutes d={d} dirty={dirty} />}
        <div className="space-y-4">
          <Box title="Checks"><Checks rows={d.checks} /></Box>
          <Box tight title="Documents">{dirty && <p className="px-4 pt-3 text-xs text-muted-foreground">Save first, so the papers have your changes.</p>}<Docs rows={d.papers} url={url} name={`${d.name} ${d.on}`} off={dirty} /></Box>
          {d.held && <Box title="Signed minutes"><div className="space-y-2 text-sm">{d.dates!.map((x) => <div key={x.text} className="flex justify-between gap-3"><span className="text-muted-foreground">{x.text}</span><span className={x.late ? 'whitespace-nowrap text-danger' : 'whitespace-nowrap'}>By {dmy(x.by)}</span></div>)}<Papers files={d.files} canDrop={boss} />{d.can.prepare && <div className="-ml-2.5"><AddPaper url={`${url}/files`} label="Add signed copy" /></div>}<p className="text-xs text-muted-foreground">Only a Super Admin can edit the minutes of a meeting that is held, or take a signed copy away.</p>
            {boss && !signed && <button type="button" className="cursor-pointer text-xs text-danger hover:underline" onClick={() => { act.reset(); setReason(''); setAsk('undo') }}>It was recorded by mistake</button>}</div></Box>}
        </div>
      </div>
      {edit !== null && d.told[edit] && <ItemForm key={edit} d={d} i={edit} item={f.items[edit]} board={board} close={() => setEdit(null)} save={(x) => { change(f.items.map((y, j) => (j === edit ? x : y))); setEdit(null) }} />}
      {ask && <Dialog title={ask === 'held' ? 'Record this meeting as held' : 'Recorded by mistake'} close={() => setAsk(null)}><form className="space-y-4 text-sm" onSubmit={(e) => { e.preventDefault(); act.mutate() }}>
        {ask === 'held' && <><p>It goes into the company record, and the last dates of the forms follow it. After that, only a Super Admin can edit it.</p><label className="flex items-start gap-2"><input type="checkbox" required className="mt-0.5" checked={sure} onChange={(e) => setSure(e.target.checked)} /><span>The meeting was really held on {dmy(d.on)}, with the persons marked as present.</span></label></>}
        {ask === 'undo' && <><p>The entry in the company record is cancelled, and stays there with the reason.</p><Field label="Reason"><Input required minLength={3} maxLength={500} value={reason} onChange={(e) => setReason(e.target.value)} /></Field></>}
        <Refused e={act.error as Error | null} /><div className="flex justify-end"><Button variant={ask === 'held' ? 'default' : 'danger'} disabled={act.isPending}>{ask === 'held' ? 'Record as held' : 'Cancel the entry'}</Button></div></form></Dialog>}
      <p className="text-xs text-muted-foreground"><Link className="text-primary hover:underline" to={`/roc/compliances/year?fy=${d.year}&tab=documents`}>All documents of FY {d.year}</Link></p>
    </div>
  )
}

function ItemForm({ d, i, item, board, close, save }: { d: MeetingPage; i: number; item: Item; board: boolean; close: () => void; save: (x: Item) => void }) {
  const clean = (t: string) => (/^(RESOLVED THAT )?\[(what the item is|the resolution)\]$/.test(t) ? '' : t)
  const [w, setW] = useState<Words>(() => Object.fromEntries(PARTS.map((k) => [k, clean(d.told[i][k])])) as Words)
  const label = { title: 'Title', note: board ? 'Note for the agenda' : item.key === 'own' || item.key === 'director' ? 'Explanatory statement' : 'Words in the notice', minutes: 'Discussion, for the minutes', resolution: 'Resolution. A new line starts a new paragraph' }
  const done = (x: Words) => save({ ...item, ...Object.fromEntries(PARTS.map((k) => [k, x[k].trim() === clean(d.auto[i][k]) ? null : x[k].trim()])) })
  return <Dialog wide title="Words of this item" close={close}><form className="space-y-4" onSubmit={(e) => { e.preventDefault(); done(w) }}>
    {PARTS.map((k) => <Field key={k} label={label[k]}>{k === 'title' ? <Input required maxLength={300} value={w[k]} onChange={(e) => setW({ ...w, [k]: e.target.value })} /> : <textarea rows={k === 'resolution' ? 7 : 4} maxLength={6000} className={AREA} placeholder={k === 'resolution' ? `RESOLVED THAT …${board ? ' Leave it empty if the item is only to be noted.' : ''}` : undefined} value={w[k]} onChange={(e) => setW({ ...w, [k]: e.target.value })} />}</Field>)}
    <div className="flex justify-between">{PARTS.some((k) => d.told[i][k] !== d.auto[i][k]) && item.key !== 'own' ? <Button type="button" variant="outline" onClick={() => save({ ...item, title: null, note: null, minutes: null, resolution: null })}>Back to the app's words</Button> : <span />}<Button>Save</Button></div></form></Dialog>
}

function Minutes({ d, dirty }: { d: MeetingPage; dirty: boolean }) {
  const { data, error } = useQuery<Piece[]>({ queryKey: ['roc-minutes', d.id], queryFn: () => api(`/api/roc/meetings/${d.id}/text`) })
  const get = useSave()
  const able = d.told.map((w, i) => ({ i, title: w.title, on: !!w.resolution.trim() && d.data.items[i].result !== 'lost' })).filter((x) => x.on)
  const [pick, setPick] = useState<number[]>([])
  const [by, setBy] = useState('')
  const [on, setOn] = useState(today())
  const file = (k: 'docx' | 'pdf') => get.mutate({ url: `/api/roc/meetings/${d.id}/extract.${k}?items=${pick.join(',')}${by ? `&by=${by}` : ''}${on ? `&on=${on}` : ''}`, name: `Extract ${d.type} ${d.on} ${d.name}.${k}` })
  const dirs = d.type === 'Board' ? d.should : d.people.map((p) => p.id)
  return <div className="min-w-0 space-y-4">
    {d.held ? <Box title="Extract, certified true copy"><div className="space-y-3 text-sm"><p className="text-muted-foreground">Choose the resolutions it should have.</p>
      <div className="space-y-1.5">{able.map((x) => <label key={x.i} className="flex items-center gap-2"><input type="checkbox" checked={pick.includes(x.i)} onChange={(e) => setPick((p) => (e.target.checked ? [...p, x.i].sort((a, b) => a - b) : p.filter((y) => y !== x.i)))} /> {x.title}</label>)}{!able.length && <p>No resolution was passed.</p>}</div>
      <div className="grid gap-3 sm:grid-cols-2"><Field label="Certified by"><Select value={by} onChange={(e) => setBy(e.target.value)}><option value="">Choose, or leave for the pen</option>{d.people.filter((p) => dirs.includes(p.id)).map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field><Field label="Date of the copy"><Input type="date" min={d.on} max={today()} value={on} onChange={(e) => setOn(e.target.value)} /></Field></div>
      <div className="flex gap-2">{(['docx', 'pdf'] as const).map((k) => <Button key={k} variant={k === 'docx' ? 'default' : 'outline'} disabled={!pick.length || get.isPending} onClick={() => file(k)}><Download className="h-4 w-4" /> Extract in {k === 'docx' ? 'Word' : 'PDF'}</Button>)}</div><Refused e={get.error as Error | null} />
      {!d.files.length && <p className="text-xs text-muted-foreground">Give an extract only after the minutes are signed or entered in the book.</p>}</div></Box> : <p className="rounded-md border border-border bg-card px-4 py-3 text-sm">This is how the minutes will read. They can be downloaded after the meeting is recorded as held.</p>}
    <Box title="Full minutes" side={dirty && <span className="text-xs text-muted-foreground">As saved last</span>}><Refused e={error as Error | null} />{data && <Read of={data} />}</Box>
  </div>
}
