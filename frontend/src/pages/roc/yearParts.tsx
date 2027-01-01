import { AlertTriangle, CheckCircle2, CircleDashed, Download } from 'lucide-react'
import type { ReactNode } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import type { Check, Doc, Piece } from '@/lib/rocYear'
import { Refused } from '../payroll/shared'
import { useSave } from './shared'

export const Box = ({ title, side, children, tight }: { title: string; side?: ReactNode; children: ReactNode; tight?: boolean }) => <Card><CardHeader><CardTitle>{title}</CardTitle>{side}</CardHeader><CardContent className={tight ? 'p-0' : 'p-4'}>{children}</CardContent></Card>

export const Checks = ({ rows }: { rows: Check[] }) => <ul className="space-y-2 text-sm">{rows.map((c) => <li key={c.text} className="flex gap-2">{c.ok ? <CheckCircle2 aria-label="Fine" className="mt-0.5 h-4 w-4 shrink-0 text-success" /> : c.ok === false ? <AlertTriangle aria-label="To look at" className="mt-0.5 h-4 w-4 shrink-0 text-warning" /> : <CircleDashed aria-label="Later" className="mt-0.5 h-4 w-4 shrink-0 text-muted-foreground" />}<span>{c.text}</span></li>)}</ul>

/** A paper with its two downloads, and what it still lacks. */
export function Docs({ rows, url, name, off }: { rows: Omit<Doc, 'group'>[]; url: string; name: string; off?: boolean }) {
  const get = useSave()
  return <><ul className="divide-y divide-border text-sm">{rows.map((p) => (
    <li key={p.key} className="flex items-start justify-between gap-3 px-4 py-2.5"><div className="min-w-0"><p className="font-medium">{p.name}</p>
      {p.later ? <p className="text-xs text-muted-foreground">{p.later}</p> : p.left.length > 0 && <details className="text-xs"><summary className="cursor-pointer text-[oklch(0.45_0.1_70)]">{p.left.length} to fill in</summary><ul className="mt-1 list-disc pl-4 text-muted-foreground">{p.left.map((x) => <li key={x}>{x}</li>)}</ul></details>}</div>
      {!p.later && <div className="flex shrink-0 gap-1.5">{(['docx', 'pdf'] as const).map((k) => <Button key={k} size="sm" variant="outline" disabled={off || get.isPending} title={off ? 'Save first' : undefined} aria-label={`${p.name}, ${k === 'pdf' ? 'PDF' : 'Word'}`} onClick={() => get.mutate({ url: `${url}/papers/${p.key}.${k}`, name: `${p.name} ${name}.${k}` })}><Download className="h-3.5 w-3.5" /> {k === 'pdf' ? 'PDF' : 'Word'}</Button>)}</div>}</li>))}</ul><Refused e={get.error as Error | null} /></>
}

/** Words with **bold** parts, and what is not known yet marked. */
export const Say = ({ text }: { text: string }) => <>{text.split('**').map((x, i) => x.split(/(\[[^[\]]{3,120}\])/).map((y, j) => { const z = j % 2 ? <mark key={`${i}-${j}`} className="rounded-sm bg-warning/30 px-0.5">{y}</mark> : y; return i % 2 ? <strong key={`${i}-${j}`}>{z}</strong> : z }))}</>

export const Grid = ({ rows, right = [] }: { rows: string[][]; right?: number[] }) => <div className="overflow-x-auto"><table className="w-full border border-border text-sm"><tbody>{rows.map((r, i) => <tr key={i} className={i ? '' : 'bg-muted font-medium'}>{r.map((c, j) => <td key={j} className={`whitespace-pre-line border border-border px-2 py-1 align-top ${right.includes(j) ? 'text-right tabular-nums' : ''}`}><Say text={c} /></td>)}</tr>)}</tbody></table></div>

/** A paper to read on the screen. */
export const Read = ({ of }: { of: Piece[] }) => <div className="space-y-2.5 text-sm leading-relaxed">{of.map((e, i) => e.kind === 't' ? <Grid key={i} rows={e.rows} right={e.right} /> : e.kind === 'sign' ? <div key={i} className="grid grid-cols-2 gap-6 pt-6">{e.rows.map((r, j) => <div key={j}>{r.map((x, k) => <p key={k}><Say text={x} /></p>)}</div>)}</div> : e.kind === 'c' ? <p key={i} className="text-center font-semibold"><Say text={e.text} /></p> : e.kind === 'h' || e.kind === 'H' ? <h3 key={i} className="pt-2 font-semibold"><Say text={e.text} /></h3> : e.text ? <p key={i} className="whitespace-pre-line text-justify" style={{ paddingLeft: `${e.indent * 1.2}rem` }}><Say text={e.text} /></p> : null)}</div>
