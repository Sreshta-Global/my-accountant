import { Plus } from 'lucide-react'
import { Fragment, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input, Select } from '@/components/ui/input'
import { newKey, type Extra, type Group, type Option, type Pack, type PackTask } from '@/lib/proposals'
import { cn } from '@/lib/utils'
import { Dialog } from '@/pages/Registrations'
import { Area, BinButton, Field, LineEdit, Link2, Money, PencilButton, Tick, useDrag, useUndo } from './bits'

/** A package set: which line is in which package, the fees, and the tasks each group makes. here = inside one proposal. */
export function PackTable({ pack, set, here }: { pack: Pack; set: (p: Pack) => void; here?: boolean }) {
  const { change, undo } = useUndo(pack, set)
  const [edit, setEdit] = useState('') // the key of the line or group being changed; new:<group> a new line
  const [box, setBox] = useState<{ option?: string; tasks?: string } | null>(null)
  const { options, groups } = pack
  const group = (key: string, x: Partial<Group>, deleted?: string) => change({ ...pack, groups: groups.map((g) => (g.key === key ? { ...g, ...x } : g)) }, deleted)
  const home = (id: string) => groups.find((g) => g.lines.some((l) => l.key === id))
  const drop = (id: string, on: string) => {
    if (groups.some((g) => g.key === id)) {
      const to = groups.find((g) => g.key === on) ?? home(on)
      if (!to || to.key === id) return
      const rest = groups.filter((g) => g.key !== id)
      rest.splice(groups.indexOf(to), 0, groups.find((g) => g.key === id)!)
      return change({ ...pack, groups: rest })
    }
    const from = home(id)
    const to = groups.find((g) => g.key === on) ?? home(on)
    if (!from || !to) return
    const line = from.lines.find((l) => l.key === id)!
    const at = to.lines.findIndex((l) => l.key === on)
    change({ ...pack, groups: groups.map((g) => {
      if (g !== from && g !== to) return g
      const lines = g.lines.filter((l) => l !== line)
      if (g === to) lines.splice(at < 0 ? 0 : at, 0, from === to ? line : { ...line, task: '' })
      return { ...g, lines }
    }) })
  }
  const step = (id: string, by: number) => {
    const all = groups.flatMap((g) => [g.key, ...g.lines.map((l) => l.key)])
    if (groups.some((g) => g.key === id)) { const n = groups[groups.findIndex((g) => g.key === id) + by]; if (n) drop(id, n.key); return }
    const next = all[all.indexOf(id) + by]
    if (next && all.indexOf(next) > 0) drop(id, next)
  }
  const { handle, mark } = useDrag(drop, step)
  const wide = options.length + 2
  const taskText = (g: Group) => (g.tasks.length === 1 ? g.tasks[0].title : g.tasks.length ? `${g.tasks.length} tasks` : g.name)

  return (
    <div className="space-y-4">
      <Card className="overflow-x-auto">
        <table className="w-full min-w-[44rem] text-sm">
          <thead>
            <tr className="border-b border-border align-bottom">
              <th className="px-4 py-3 text-left text-xs font-medium text-muted-foreground">Line</th>
              {options.map((o) => (
                <th key={o.key} className={cn('w-32 px-2 py-3 font-normal', o.off && 'opacity-50')}>
                  <div className="mb-1 flex items-center justify-center font-semibold">{o.name}<PencilButton label={`Change the package ${o.name}`} onClick={() => setBox({ option: o.key })} /></div>
                  {o.best && <div className="mb-1 text-xs text-primary">Suggested</div>}
                  {o.off ? <div className="h-9 pt-2 text-xs">Not offered</div> : <Money aria-label={`Fee of ${o.name}`} placeholder="Fee" value={o.fee} onChange={(fee) => change({ ...pack, options: options.map((x) => (x === o ? { ...x, fee } : x)) })} />}
                </th>
              ))}
              <th className="w-20"><span className="sr-only">Change or delete</span></th>
            </tr>
          </thead>
          <tbody>
            {groups.map((g) => (
              <Fragment key={g.key}>
                <tr data-drop={g.key} className={cn('border-b border-border bg-muted', mark(g.key))}>
                  <td colSpan={wide - 1} className="py-1.5 pl-2 pr-3">
                    <div className="flex items-center gap-1.5">
                      {handle(g.key, g.name)}
                      {edit === g.key ? <LineEdit label="Name of the group" value={g.name} done={(name) => { setEdit(''); if (name && name !== g.name) group(g.key, { name }) }} />
                        : <><span className="font-semibold">{g.name}</span><button type="button" title="Tasks in Work Tracker" onClick={() => setBox({ tasks: g.key })} className="ml-2 cursor-pointer rounded-full focus-visible:outline-2 focus-visible:outline-primary"><Badge tone="info" className="hover:underline">{taskText(g)}</Badge></button><Link2 className="ml-auto" onClick={() => setEdit(`new:${g.key}`)}><Plus className="h-4 w-4" /> Add a line</Link2></>}
                    </div>
                  </td>
                  <td className="whitespace-nowrap pr-2 text-right"><PencilButton label={`Change the name ${g.name}`} onClick={() => setEdit(g.key)} /><BinButton label={`Delete ${g.name} and its lines`} onClick={() => change({ ...pack, groups: groups.filter((x) => x !== g) }, g.name)} /></td>
                </tr>
                {g.lines.map((l) => (
                  <tr key={l.key} data-drop={l.key} className={cn('border-b border-border', mark(l.key))}>
                    <td className="py-1 pl-2 pr-3">
                      <div className="flex items-center gap-1.5">
                        {handle(l.key, l.name)}
                        {edit === l.key ? <LineEdit label="Line" value={l.name} done={(name) => { setEdit(''); if (name && name !== l.name) group(g.key, { lines: g.lines.map((x) => (x.key === l.key ? { ...x, name } : x)) }) }}
                          extra={g.tasks.length > 1 && <Select aria-label="Task in Work Tracker" className="w-48" value={l.task || g.tasks[0].key} onChange={(e) => group(g.key, { lines: g.lines.map((x) => (x.key === l.key ? { ...x, task: e.target.value } : x)) })}>{g.tasks.map((t) => <option key={t.key} value={t.key}>{t.title}</option>)}</Select>} />
                          : <span className="min-w-0">{l.name}</span>}
                      </div>
                    </td>
                    {options.map((o) => <td key={o.key} className={cn('text-center', o.off && 'opacity-50')}><Tick className="justify-center p-1.5" label={`${l.name}, in ${o.name}`} on={l.on.includes(o.key)} set={(v) => group(g.key, { lines: g.lines.map((x) => (x === l ? { ...x, on: options.map((y) => y.key).filter((k) => (k === o.key ? v : l.on.includes(k))) } : x)) })} /></td>)}
                    <td className="whitespace-nowrap pr-2 text-right"><PencilButton label={`Change ${l.name}`} onClick={() => setEdit(l.key)} /><BinButton label={`Delete ${l.name}`} onClick={() => group(g.key, { lines: g.lines.filter((x) => x !== l) }, l.name)} /></td>
                  </tr>
                ))}
                {edit === `new:${g.key}` && <tr className="border-b border-border"><td colSpan={wide} className="px-4 py-1"><LineEdit label="New line" value="" done={(name) => { setEdit(''); if (name) group(g.key, { lines: [...g.lines, { key: newKey(), name, on: g.lines[g.lines.length - 1]?.on ?? options.map((o) => o.key), task: '' }] }) }} /></td></tr>}
              </Fragment>
            ))}
          </tbody>
        </table>
        <div className="flex flex-wrap gap-6 px-4 py-3">
          <Link2 onClick={() => { const key = newKey(); change({ ...pack, groups: [...groups, { key, name: 'New group', lines: [], tasks: [] }] }); setEdit(key) }}><Plus className="h-4 w-4" /> Add a group</Link2>
          {options.length < 6 && <Link2 onClick={() => { const key = newKey(); const last = options[options.length - 1]?.key; change({ ...pack, options: [...options, { key, name: 'New package', about: '', fee: '0', best: false, off: false }], groups: groups.map((g) => ({ ...g, lines: g.lines.map((l) => (l.on.includes(last) ? { ...l, on: [...l.on, key] } : l)) })) }); setBox({ option: key }) }}><Plus className="h-4 w-4" /> Add a package</Link2>}
        </div>
      </Card>
      {undo}

      <Card className="p-4">
        <h3 className="text-sm font-semibold">The client can add</h3>
        <div className="mt-2 divide-y divide-border">
          {pack.extras.map((x) => {
            const put = (y: Partial<Extra>) => change({ ...pack, extras: pack.extras.map((z) => (z === x ? { ...z, ...y } : z)) })
            return (
              <div key={x.key} className="grid items-end gap-3 py-3 sm:grid-cols-[1fr_1fr_8rem_auto_auto]">
                <Field label="Name"><Input maxLength={300} value={x.name} onChange={(e) => put({ name: e.target.value })} /></Field><Field label="Help" hint="optional"><Input maxLength={200} value={x.help} onChange={(e) => put({ help: e.target.value })} /></Field>
                <Field label={x.many ? 'Fee for each' : 'Fee'}><Money value={x.fee} onChange={(fee) => put({ fee })} placeholder="0" /></Field><Tick className="h-9 items-center" on={x.many} set={(many) => put({ many })}>More than one</Tick><BinButton label={`Delete ${x.name}`} onClick={() => change({ ...pack, extras: pack.extras.filter((z) => z !== x) }, x.name)} />
              </div>
            )
          })}
        </div>
        <Link2 className="mt-2" onClick={() => change({ ...pack, extras: [...pack.extras, { key: newKey(), name: 'New item', help: '', fee: '0', many: false }] })}><Plus className="h-4 w-4" /> Add an item</Link2>
      </Card>
      <Card className="grid gap-4 p-4 md:grid-cols-2">
        <Field label="Note under the packages" hint="optional"><Area rows={3} maxLength={600} value={pack.note} onChange={(e) => change({ ...pack, note: e.target.value })} /></Field>
        <Field label="Not in any package" hint="optional"><Area rows={3} maxLength={600} value={pack.excludes} onChange={(e) => change({ ...pack, excludes: e.target.value })} /></Field>
      </Card>
      {box?.option && options.some((o) => o.key === box.option) && <OptionBox pack={pack} o={options.find((o) => o.key === box.option)!} here={here} close={() => setBox(null)} change={change} />}
      {box?.tasks && <TasksBox pack={pack} g={groups.find((g) => g.key === box.tasks)!} close={() => setBox(null)} save={(tasks) => group(box.tasks!, { tasks })} />}
    </div>
  )
}

function OptionBox({ pack, o, here, close, change }: { pack: Pack; o: Option; here?: boolean; close: () => void; change: (p: Pack, deleted?: string) => void }) {
  const put = (x: Partial<Option>) => change({ ...pack, options: pack.options.map((y) => (y.key === o.key ? { ...y, ...x } : x.best ? { ...y, best: false } : y)) })
  return (
    <Dialog title="Package" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); close() }}>
        <Field label="Name"><Input required maxLength={300} value={o.name} onChange={(e) => put({ name: e.target.value })} /></Field>
        <Field label="In one line" hint="optional"><Input maxLength={200} value={o.about} onChange={(e) => put({ about: e.target.value })} /></Field>
        <Tick on={o.best} set={(best) => put({ best })}>Suggest this one. It is chosen when the client opens the page.</Tick>
        {here && <Tick on={!o.off} set={(v) => put({ off: !v })}>Offer it in this proposal</Tick>}
        <div className="flex items-center justify-between"><Button type="submit">Done</Button>{pack.options.length > 1 && <Button type="button" variant="danger" onClick={() => { change({ ...pack, options: pack.options.filter((x) => x.key !== o.key), groups: pack.groups.map((g) => ({ ...g, lines: g.lines.map((l) => ({ ...l, on: l.on.filter((k) => k !== o.key) })) })) }, o.name); close() }}>Delete this package</Button>}</div>
      </form>
    </Dialog>
  )
}

const DUE: [PackTask['due'], string][] = [['days', 'Days after it starts'], ['agm', 'By 31 December, after the first financial year'], ['june30', 'By 30 June, after the first 31 March']]

function TasksBox({ pack, g, close, save }: { pack: Pack; g: Group; close: () => void; save: (t: PackTask[]) => void }) {
  const [tasks, setTasks] = useState<PackTask[]>(g.tasks.length ? g.tasks : [{ key: 'main', title: g.name, days: 15, waits: '', due: 'days', company: false }])
  const put = (i: number, x: Partial<PackTask>) => setTasks(tasks.map((t, j) => (j === i ? { ...t, ...x } : t)))
  const others = pack.groups.flatMap((x) => (x.tasks.length ? x.tasks : [{ key: 'main', title: x.name }]).map((t) => ({ key: `${x.key}.${t.key}`, title: t.title })))
  return (
    <Dialog wide title={`Tasks in Work Tracker: ${g.name}`} close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save(tasks); close() }}>
        <p className="text-sm text-muted-foreground">These are made when the client accepts. The lines of the group become the steps of the task. With more than one task, press the pencil on a line to say which task it belongs to.</p>
        {tasks.map((t, i) => (
          <div key={t.key} className="space-y-3 rounded-lg border border-border p-4">
            <div className="flex items-end gap-2"><Field className="flex-1" label="Task"><Input required maxLength={200} value={t.title} onChange={(e) => put(i, { title: e.target.value })} /></Field>{tasks.length > 1 && <BinButton label={`Delete the task ${t.title}`} onClick={() => setTasks(tasks.filter((_, j) => j !== i))} />}</div>
            <div className="grid gap-3 sm:grid-cols-3">
              <Field label="Starts"><Select value={t.waits} onChange={(e) => put(i, { waits: e.target.value })}><option value="">When the client accepts</option>{others.filter((x) => x.key !== `${g.key}.${t.key}`).map((x) => <option key={x.key} value={x.key}>After {x.title}</option>)}</Select></Field>
              <Field label="Due"><Select value={t.due} onChange={(e) => put(i, { due: e.target.value as PackTask['due'] })}>{DUE.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
              {t.due === 'days' && <Field label="Days"><Input type="number" min={1} max={1500} required value={t.days || ''} onChange={(e) => put(i, { days: Number(e.target.value) })} /></Field>}
            </div>
            <Tick on={t.company} set={(company) => put(i, { company })}>The company is formed by this task. Work Tracker asks for the date of incorporation, CIN and PAN when it is completed.</Tick>
          </div>
        ))}
        <div className="flex items-center justify-between"><Link2 onClick={() => setTasks([...tasks, { key: newKey(), title: '', days: 30, waits: tasks[0]?.waits ?? '', due: 'days', company: false }])}><Plus className="h-4 w-4" /> Add a task</Link2><Button type="submit">Done</Button></div>
      </form>
    </Dialog>
  )
}
