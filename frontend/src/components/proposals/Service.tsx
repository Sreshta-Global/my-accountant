import { Plus } from 'lucide-react'
import { useState } from 'react'
import { Input, Select } from '@/components/ui/input'
import { FEES, type Fee, type Scope, type SetupDoc } from '@/lib/proposals'
import { cn } from '@/lib/utils'
import { BinButton, Field, LineEdit, Lines, Link2, Money, PencilButton, useUndo } from './bits'

/** What is done in a service: headings, how often, and the lines under each. */
export function ScopeEditor({ value, set }: { value: Scope[]; set: (v: Scope[]) => void }) {
  const { change, undo } = useUndo(value, set)
  const [naming, setNaming] = useState<number | null>(null)
  const put = (i: number, x: Partial<Scope>, deleted?: string) => change(value.map((y, j) => (j === i ? { ...y, ...x } : y)), deleted)
  return (
    <div className="space-y-3">
      {value.map((g, i) => (
        <section key={i} className="overflow-hidden rounded-lg border border-border">
          <header className="flex min-h-12 flex-wrap items-center gap-2 bg-muted px-4 py-1.5">
            {naming === i ? <LineEdit label="Heading" value={g.name} done={(v) => { setNaming(null); put(i, { name: v }) }} />
              : <><h4 className="min-w-0 flex-1 text-sm font-semibold">{g.name || 'No heading'}</h4><PencilButton label={`Change the heading ${g.name}`} onClick={() => setNaming(i)} /><BinButton label={`Delete ${g.name} and its lines`} onClick={() => change(value.filter((_, j) => j !== i), g.name)} /></>}
            <Input aria-label={`How often: ${g.name}`} placeholder="How often" maxLength={60} value={g.often} onChange={(e) => put(i, { often: e.target.value })} className="w-36" />
          </header>
          <Lines value={g.lines} what="Line" add="Add a line" set={(lines, deleted) => put(i, { lines }, deleted)} />
        </section>
      ))}
      <Link2 onClick={() => { change([...value, { name: '', often: '', lines: [] }]); setNaming(value.length) }}><Plus className="h-4 w-4" /> Add a group</Link2>
      {undo}
    </div>
  )
}

/** How the fee is charged, and how much. */
export function FeeFields({ fee, set, children }: { fee: Fee; set: (f: Fee) => void; children?: React.ReactNode }) {
  const put = (x: Partial<Fee>) => set({ ...fee, ...x })
  const slabs = fee.slabs.length ? fee.slabs : [{ to: null, rate: '0' }]
  const edges = (s: Fee['slabs']) => s.map((x, i) => (i === s.length - 1 ? { ...x, to: null } : x)) // the last one has no upper end
  let low = 1
  return (
    <div className="space-y-3">
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Field label="Fee is"><Select value={fee.kind} onChange={(e) => put({ kind: e.target.value as Fee['kind'], ...(e.target.value === 'employees' ? { slabs } : {}) })}>{FEES.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label={fee.kind === 'turnover' ? 'Every month' : fee.kind === 'employees' ? 'Every month, fixed' : 'Amount'}><Money value={fee.amount} onChange={(amount) => put({ amount })} placeholder="0" /></Field>
        {fee.kind === 'turnover' && <><Field label="For turnover up to, in crore"><Input inputMode="decimal" value={fee.upto} onChange={(e) => { if (/^\d{0,5}(\.\d{0,2})?$/.test(e.target.value)) put({ upto: e.target.value || '0' }) }} /></Field><Field label="Each further crore"><Money value={fee.each} onChange={(each) => put({ each })} placeholder="0" /></Field></>}
        {fee.kind !== 'once' && <Field label="Set-up, once"><Money value={fee.setup} onChange={(setup) => put({ setup })} placeholder="0" /></Field>}
        {children}
        <Field label="Remarks on the fee" className="col-span-2 lg:col-span-1"><Input maxLength={200} value={fee.note} onChange={(e) => put({ note: e.target.value })} placeholder="None" /></Field>
      </div>
      {fee.kind === 'employees' && (
        <div>
          <p className="mb-1 text-xs font-medium text-muted-foreground">Each employee, every month</p>
          <div className="flex flex-wrap gap-2">
            {slabs.map((s, i) => {
              const from = low
              low = (s.to ?? low) + 1
              const last = i === slabs.length - 1
              const slab = (x: Partial<Fee['slabs'][0]>) => put({ slabs: slabs.map((y, j) => (j === i ? { ...y, ...x } : y)) })
              return (
                <div key={i} className="w-40 space-y-1.5 rounded-md border border-border p-2">
                  <div className="flex h-8 items-center gap-1 text-xs text-muted-foreground">{last ? <span className="flex-1">{from === 1 ? 'Any number' : `Above ${from - 1}`}</span> : <><span className="whitespace-nowrap">{from} to</span><Input type="number" min={from} aria-label={`Slab ${i + 1}, up to`} value={s.to ?? ''} onChange={(e) => slab({ to: Number(e.target.value) || from })} className="h-7 px-1.5 [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none" /></>}{slabs.length > 1 && <BinButton label={`Delete slab ${i + 1}`} onClick={() => put({ slabs: edges(slabs.filter((_, j) => j !== i)) })} />}</div>
                  <Money aria-label={`Rate of slab ${i + 1}`} value={s.rate} onChange={(rate) => slab({ rate })} placeholder="0" />
                </div>
              )
            })}
            <Link2 onClick={() => put({ slabs: [...slabs.slice(0, -1), { ...slabs[slabs.length - 1], to: low + 9 }, { to: null, rate: '0' }] })}><Plus className="h-4 w-4" /> Add a slab</Link2>
          </div>
        </div>
      )}
    </div>
  )
}

/** The usual documents of a service or a package. */
export function DocsEditor({ value, set, groups }: { value: SetupDoc[]; set: (v: SetupDoc[]) => void; groups?: { key: string; name: string }[] }) {
  const { change, undo } = useUndo(value, set)
  const [at, setAt] = useState<number | null>(null)
  const put = (i: number, x: Partial<SetupDoc>) => change(value.map((y, j) => (j === i ? { ...y, ...x } : y)))
  return (
    <div>
      <ul className="divide-y divide-border">
        {value.map((x, i) => (
          <li key={i} className={cn('px-4 py-2 text-sm', at === i && 'bg-muted/50')}>
            {at === i ? (
              <div className="grid gap-3 py-1 sm:grid-cols-2">
                <Field label="Document"><Input autoFocus maxLength={300} value={x.name} onChange={(e) => put(i, { name: e.target.value })} /></Field>
                <Field label="Help for the client" hint="optional"><Input maxLength={200} value={x.help} onChange={(e) => put(i, { help: e.target.value })} /></Field>
                <Field label="Asked"><Select value={x.when} onChange={(e) => put(i, { when: e.target.value as SetupDoc['when'] })}><option value="now">When the work begins</option><option value="start">When the regular work starts</option></Select></Field>
                {groups && <Field label="For"><Select value={x.groups[0] ?? ''} onChange={(e) => put(i, { groups: e.target.value ? [e.target.value] : [] })}><option value="">The whole package</option>{groups.map((g) => <option key={g.key} value={g.key}>{g.name}</option>)}</Select></Field>}
                <div><Link2 onClick={() => { setAt(null); if (!x.name.trim()) set(value.filter((_, j) => j !== i)) }}>Done</Link2></div>
              </div>
            ) : (
              <div className="flex items-center gap-2"><span className="min-w-0 flex-1">{x.name}{(x.help || x.when === 'start') && <span className="block text-xs text-muted-foreground">{[x.when === 'start' ? 'When the regular work starts' : '', x.help].filter(Boolean).join('. ')}</span>}</span><PencilButton label={`Change ${x.name}`} onClick={() => setAt(i)} /><BinButton label={`Delete ${x.name}`} onClick={() => { setAt(null); change(value.filter((_, j) => j !== i), x.name) }} /></div>
            )}
          </li>
        ))}
      </ul>
      <Link2 className="px-4 py-2.5" onClick={() => { change([...value.filter((y) => y.name.trim()), { name: '', help: '', when: 'now', groups: [] }]); setAt(value.filter((y) => y.name.trim()).length) }}><Plus className="h-4 w-4" /> Add a document</Link2>
      {undo && <div className="px-4 pb-3">{undo}</div>}
    </div>
  )
}
