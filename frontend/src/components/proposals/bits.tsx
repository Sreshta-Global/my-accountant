import { GripVertical, Pencil, Plus, Trash2 } from 'lucide-react'
import { useEffect, useRef, useState, type KeyboardEvent, type PointerEvent, type ReactNode, type TextareaHTMLAttributes } from 'react'
import { Input } from '@/components/ui/input'
import { move } from '@/lib/proposals'
import { cn } from '@/lib/utils'

export const Area = ({ className, ...p }: TextareaHTMLAttributes<HTMLTextAreaElement>) => (
  <textarea className={cn('w-full rounded-md border border-border bg-card px-3 py-2 text-sm outline-none focus:border-primary focus:ring-2 focus:ring-primary/20', className)} {...p} />
)

export function Field({ label, hint, note, className, children }: { label: string; hint?: string; note?: ReactNode; className?: string; children: ReactNode }) {
  return (
    <div className={className}>
      <label className="block"><span className="mb-1 block text-xs font-medium text-muted-foreground">{label}{hint && <span className="ml-1 font-normal">({hint})</span>}</span>{children}</label>
      {note && <p className="mt-1 text-xs text-muted-foreground">{note}</p>}
    </div>
  )
}

const plain = (v: string) => (Number(v) ? String(Number(v)) : '')
const commas = (v: string) => { const [a, b] = v.split('.'); return a ? Number(a).toLocaleString('en-IN') + (b === undefined ? '' : `.${b}`) : '' }
/** An amount in rupees, with commas as one types. Empty is 0. */
export function Money({ value, onChange, className, unit = '₹', ...p }: { value: string; onChange: (v: string) => void; className?: string; unit?: string; 'aria-label'?: string; placeholder?: string }) {
  const [text, setText] = useState(plain(value))
  if (Number(text || 0) !== Number(value || 0)) setText(plain(value)) // changed from outside
  return (
    <span className={cn('relative block', className)}>
      <span aria-hidden className="absolute left-3 top-2 text-sm text-muted-foreground">{unit}</span>
      <Input {...p} inputMode="decimal" value={commas(text)} className="pl-7" onChange={(e) => {
        const v = e.target.value.replace(/[^\d.]/g, '')
        if (!/^\d{0,9}(\.\d{0,2})?$/.test(v)) return
        setText(v)
        onChange(v && v !== '.' ? v : '0')
      }} />
    </span>
  )
}

export const Tick = ({ on, set, label, children, className, disabled }: { on: boolean; set: (v: boolean) => void; label?: string; children?: ReactNode; className?: string; disabled?: boolean }) => (
  <label className={cn('flex cursor-pointer items-start gap-2.5 text-sm', className)}><input type="checkbox" aria-label={label} checked={on} disabled={disabled} onChange={(e) => set(e.target.checked)} className="mt-0.5 h-4 w-4 shrink-0 cursor-pointer accent-[var(--color-primary)]" />{children && <span className="min-w-0">{children}</span>}</label>
)

export const Link2 = ({ className, ...p }: React.ButtonHTMLAttributes<HTMLButtonElement>) => <button type="button" className={cn('inline-flex cursor-pointer items-center gap-1.5 rounded text-sm font-medium text-primary hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary disabled:opacity-50', className)} {...p} />
const ICON = 'inline-flex h-8 w-8 shrink-0 cursor-pointer items-center justify-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary'
export const PencilButton = ({ label, onClick }: { label: string; onClick: () => void }) => <button type="button" title={label} aria-label={label} className={ICON} onClick={onClick}><Pencil className="h-4 w-4" /></button>
export const BinButton = ({ label, onClick }: { label: string; onClick: () => void }) => <button type="button" title={label} aria-label={label} className={ICON} onClick={onClick}><Trash2 className="h-4 w-4" /></button>

/** Drag by the handle, with a mouse or a finger, or press the arrow keys on it. The place to drop on has data-drop. */
export function useDrag(drop: (id: string, on: string) => void, step: (id: string, by: number) => void) {
  const [at, setAt] = useState<{ id: string; on: string } | null>(null)
  const under = (e: PointerEvent) => document.elementsFromPoint(e.clientX, e.clientY).map((x) => (x as HTMLElement).closest<HTMLElement>('[data-drop]')).find(Boolean)?.dataset.drop ?? ''
  const handle = (id: string, name: string) => (
    <button type="button" title="Drag to move" aria-label={`Move ${name}. Use the arrow keys.`} className="flex h-8 w-6 shrink-0 cursor-grab touch-none items-center justify-center rounded text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-primary active:cursor-grabbing"
      onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); setAt({ id, on: '' }) }}
      onPointerMove={(e) => { if (at) { const on = under(e); if (on !== at.on) setAt({ id, on }) } }}
      onPointerUp={() => { if (at?.on && at.on !== id) drop(id, at.on); setAt(null) }}
      onPointerCancel={() => setAt(null)}
      onKeyDown={(e: KeyboardEvent) => { if (e.key === 'ArrowUp' || e.key === 'ArrowDown') { e.preventDefault(); step(id, e.key === 'ArrowUp' ? -1 : 1) } }}
    ><GripVertical className="h-4 w-4" /></button>
  )
  const mark = (id: string) => cn(at?.id === id && 'opacity-50', at?.on === id && at.id !== id && 'bg-primary/10 outline-2 -outline-offset-2 outline-primary/40')
  return { handle, mark }
}

/** The text while it is changed. Enter or Done keeps it, Escape leaves it as it was; an empty one is given back as ''. */
export function LineEdit({ value, done, label, extra }: { value: string; done: (v: string) => void; label: string; extra?: ReactNode }) {
  const [v, setV] = useState(value)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => { box.current?.querySelector('input')?.focus() }, [])
  return (
    <div ref={box} className="flex min-w-0 flex-1 flex-wrap items-center gap-2 py-0.5">
      <Input aria-label={label} maxLength={300} value={v} onChange={(e) => setV(e.target.value)} className="min-w-40 flex-1" onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); done(v.trim()) } else if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); done(value) } }} />
      {extra}
      <Link2 className="px-1" onClick={() => done(v.trim())}>Done</Link2>
    </div>
  )
}

/** Something was deleted, and can come back until the next change. */
export function Undo({ text, undo }: { text: string; undo: () => void }) {
  return <div role="status" className="sticky bottom-4 z-10 flex w-fit max-w-full items-center gap-5 rounded-lg bg-foreground px-4 py-3 text-sm text-background shadow-lg"><span className="truncate">{text}</span><button type="button" onClick={undo} className="cursor-pointer font-semibold underline underline-offset-2">Undo</button></div>
}

/** A value whose last delete can be undone. */
export function useUndo<T>(value: T, set: (v: T) => void) {
  const [back, setBack] = useState<{ value: T; text: string } | null>(null)
  const change = (v: T, deleted?: string) => { setBack(deleted ? { value, text: `“${deleted}” deleted` } : null); set(v) }
  return { change, undo: back && <Undo text={back.text} undo={() => { set(back.value); setBack(null) }} /> }
}

/** Lines of text: change, delete, add, move. */
export function Lines({ value, set, add, what }: { value: string[]; set: (v: string[], deleted?: string) => void; add: string; what: string }) {
  const [at, setAt] = useState<number | null>(null) // -1 a new one
  const go = (from: number, to: number) => { if (to >= 0 && to < value.length) set(move(value, from, to)) }
  const { handle, mark } = useDrag((id, on) => go(Number(id), Number(on)), (id, by) => go(Number(id), Number(id) + by))
  return (
    <div>
      <ul className="divide-y divide-border">
        {value.map((x, i) => (
          <li key={`${i}${x}`} data-drop={i} className={cn('flex min-h-11 items-center gap-2 px-3 py-1 text-sm', mark(String(i)))}>
            {handle(String(i), x)}
            {at === i ? <LineEdit label={what} value={x} done={(v) => { setAt(null); if (v && v !== x) set(value.map((y, j) => (j === i ? v : y))) }} />
              : <><span className="min-w-0 flex-1 break-words">{x}</span><PencilButton label={`Change ${x}`} onClick={() => setAt(i)} /><BinButton label={`Delete ${x}`} onClick={() => set(value.filter((_, j) => j !== i), x)} /></>}
          </li>
        ))}
        {at === -1 && <li className="flex items-center gap-2 px-3 py-1"><LineEdit label={what} value="" done={(v) => { setAt(null); if (v) set([...value, v]) }} /></li>}
      </ul>
      {at !== -1 && <Link2 className="px-4 py-2.5" onClick={() => setAt(-1)}><Plus className="h-4 w-4" /> {add}</Link2>}
    </div>
  )
}
