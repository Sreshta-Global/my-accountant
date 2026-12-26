import { ExternalLink, Minus, Plus, RotateCw } from 'lucide-react'
import { type ReactNode, useState } from 'react'
import { cn } from '@/lib/utils'

/** Where the bill / invoice document sits on the review screens, remembered on this browser. */
export type DocLayout = 'below' | 'side' | 'wide'
const KEY = 'review-doc-layout'

function initial(): DocLayout {
  const v = localStorage.getItem(KEY)
  if (v === 'below' || v === 'side' || v === 'wide') return v
  return window.innerWidth < 1600 ? 'below' : 'side'
}

export function useDocLayout(): [DocLayout, (l: DocLayout) => void] {
  const [l, setL] = useState<DocLayout>(initial)
  return [l, (x) => { localStorage.setItem(KEY, x); setL(x) }]
}

const LABEL: Record<DocLayout, string> = { below: 'Document below', side: 'Side by side', wide: 'Wide document' }

export function LayoutSwitch({ value, onChange }: { value: DocLayout; onChange: (l: DocLayout) => void }) {
  return (
    <span className="inline-flex overflow-hidden rounded-md border border-border text-xs" role="group" aria-label="Document layout">
      {(['below', 'side', 'wide'] as DocLayout[]).map((k) => (
        <button key={k} type="button" onClick={() => onChange(k)} aria-pressed={value === k}
          className={cn('cursor-pointer px-2 py-1', value === k ? 'bg-primary text-primary-foreground' : 'hover:bg-muted')}>{LABEL[k]}</button>
      ))}
    </span>
  )
}

/** The pane: the fields and the document, arranged by the layout. The document comes first in the markup for side/wide. */
export function DocPane({ layout, doc, form }: { layout: DocLayout; doc: ReactNode; form: ReactNode }) {
  if (layout === 'below') return <div className="grid gap-4">{form}{doc}</div>
  return (
    <div className={cn('grid gap-4', layout === 'wide' ? 'xl:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]' : 'xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]')}>
      {doc}{form}
    </div>
  )
}

/** A PDF, picture or text file with zoom, fit to width, rotate and open in a new window. */
export function DocFrame({ url, kind, text, title, tall, empty }: { url: string | null; kind: string; text: string; title: string; tall?: boolean; empty: ReactNode }) {
  const [zoom, setZoom] = useState(100)
  const [turn, setTurn] = useState(0)
  const h = tall ? 'h-[85vh]' : 'h-[70vh]'
  const pdf = kind === 'application/pdf'
  const img = kind.startsWith('image/')
  if (!url) return <p className="p-4 text-sm text-muted-foreground">Loading the file…</p>
  const tools = (pdf || img) && (
    <div className="flex items-center gap-1 border-b border-border bg-card px-2 py-1 text-xs">
      <button type="button" aria-label="Zoom out" className="cursor-pointer rounded p-1 hover:bg-muted" onClick={() => setZoom((z) => Math.max(50, z - 25))}><Minus className="h-3.5 w-3.5" /></button>
      <span className="w-10 text-center tabular-nums">{zoom}%</span>
      <button type="button" aria-label="Zoom in" className="cursor-pointer rounded p-1 hover:bg-muted" onClick={() => setZoom((z) => Math.min(400, z + 25))}><Plus className="h-3.5 w-3.5" /></button>
      <button type="button" className="cursor-pointer rounded px-1.5 py-1 hover:bg-muted" onClick={() => { setZoom(100); setTurn(0) }}>Fit width</button>
      {img && <button type="button" aria-label="Rotate" className="cursor-pointer rounded p-1 hover:bg-muted" onClick={() => setTurn((t) => (t + 90) % 360)}><RotateCw className="h-3.5 w-3.5" /></button>}
      {pdf && <span className="text-muted-foreground">· rotate with the PDF's own toolbar</span>}
      <button type="button" className="ml-auto inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-1 hover:bg-muted" onClick={() => window.open(url, '_blank', 'noopener')}>
        <ExternalLink className="h-3.5 w-3.5" /> Open in new window</button>
    </div>
  )
  return (
    <div>
      {tools}
      {pdf ? <iframe key={zoom} title={title} src={zoom === 100 ? `${url}#view=FitH` : `${url}#zoom=${zoom}`} className={cn(h, 'w-full')} />
        : img ? (
          <div className={cn(h, 'overflow-auto')}>
            <img alt={title} src={url} style={{ width: `${zoom}%`, transform: turn ? `rotate(${turn}deg)` : undefined, transformOrigin: 'center' }}
              className="mx-auto block max-w-none object-contain transition-transform" />
          </div>
        )
        : text ? <pre className={cn(h, 'overflow-auto p-3 text-xs')}>{text}</pre>
        : empty}
    </div>
  )
}
