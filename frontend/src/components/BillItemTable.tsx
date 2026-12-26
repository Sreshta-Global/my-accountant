import { ChevronDown, CircleX, MoreVertical, Plus, Search } from 'lucide-react'
import { type KeyboardEvent, type ReactNode, useEffect, useMemo, useRef, useState } from 'react'
import { Input, Select } from '@/components/ui/input'
import type { BillLineT, BillSuggestT, LedgerT } from '@/lib/types'
import { cn, money } from '@/lib/utils'

/** The bill's item table, laid out as Zoho Books lays out its own bill entry: Item Details, Account, Quantity, Rate, Tax, Amount. */

export type BillRow = BillLineT & {
  uid: number
  /** Which suggestion from the server belongs to this row (rows can be added, copied and removed). */
  sug: number | null
}

let uid = 0
export const toRow = (l: BillLineT, sug: number | null = null): BillRow => ({ ...l, uid: ++uid, sug })
export const fromRow = ({ uid: _u, sug: _s, ...l }: BillRow): BillLineT => l
export const r2 = (n: number) => Math.round(n * 100) / 100
const num = (v: unknown) => Number(v) || 0

function useClickAway(open: boolean, close: () => void) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const h = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node)) close() }
    document.addEventListener('mousedown', h)
    return () => document.removeEventListener('mousedown', h)
  })
  return ref
}

/** Account picker with a search box, grouped by account type. Only accounts from the Chart of Accounts can be picked. */
export function AccountPicker({ accounts, value, onChange, placeholder = 'Select an account', warn = true, label = 'Account' }: {
  accounts: LedgerT[]; value: number | null; onChange: (v: number) => void; placeholder?: string; warn?: boolean; label?: string
}) {
  const [open, setOpen] = useState(false)
  const [q, setQ] = useState('')
  const [at, setAt] = useState(0)
  const button = useRef<HTMLButtonElement>(null)
  const listRef = useRef<HTMLDivElement>(null)
  const close = (focus = false) => { setOpen(false); setQ(''); if (focus) button.current?.focus() }
  const ref = useClickAway(open, () => close())
  const shown = useMemo(() => {
    if (!open) return []
    const s = q.trim().toLowerCase()
    const first = (t: string) => (/expense|cost of goods/i.test(t) ? 0 : /asset/i.test(t) ? 1 : 2)
    return accounts
      .filter((a) => (a.is_active || a.id === value) && (!s || a.name.toLowerCase().includes(s) || (a.account_type ?? '').toLowerCase().includes(s)))
      .map((a) => ({ ...a, type: a.account_type ?? 'Other' }))
      .sort((a, b) => first(a.type) - first(b.type) || a.type.localeCompare(b.type) || a.name.localeCompare(b.name))
  }, [accounts, value, q, open])
  useEffect(() => { listRef.current?.querySelector('[data-at=true]')?.scrollIntoView({ block: 'nearest' }) }, [at, open])
  const pick = (id: number) => { onChange(id); close(true) }
  const start = () => { setAt(0); setOpen(true) }
  function keys(e: KeyboardEvent) {
    if (e.key === 'ArrowDown') { e.preventDefault(); setAt((n) => Math.min(n + 1, shown.length - 1)) }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setAt((n) => Math.max(n - 1, 0)) }
    else if (e.key === 'Enter') { e.preventDefault(); if (shown[at]) pick(shown[at].id) }
    else if (e.key === 'Escape') { e.preventDefault(); close(true) }
    else if (e.key === 'Tab') close()
  }
  const name = accounts.find((a) => a.id === value)?.name
  return (
    <div ref={ref} className="relative">
      <button ref={button} type="button" aria-label={label} aria-haspopup="listbox" aria-expanded={open} title={name} onClick={() => (open ? close() : start())}
        onKeyDown={(e) => { if (!open && e.key === 'ArrowDown') { e.preventDefault(); start() } }}
        className={cn('flex h-8 w-full cursor-pointer items-center gap-1 rounded-md border border-border bg-card px-2 text-left text-xs outline-none focus:border-primary disabled:cursor-default',
          !value && warn && 'border-warning')}>
        <span className={cn('min-w-0 flex-1 truncate', !name && 'text-muted-foreground')}>{name ?? placeholder}</span>
        <ChevronDown className="h-3.5 w-3.5 shrink-0 text-muted-foreground" />
      </button>
      {open && (
        <div className="absolute left-0 top-full z-30 mt-1 w-full min-w-64 rounded-md border border-border bg-card shadow-lg">
          <div className="relative p-1.5">
            <Search className="absolute left-3.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-muted-foreground" />
            <Input autoFocus className="h-8 pl-7 text-xs" placeholder="Search" value={q} aria-label="Search accounts" onKeyDown={keys} onChange={(e) => { setQ(e.target.value); setAt(0) }} />
          </div>
          <div ref={listRef} role="listbox" aria-label="Accounts" className="max-h-60 overflow-y-auto pb-1">
            {shown.map((a, i) => (
              <div key={a.id}>
                {a.type !== shown[i - 1]?.type && <div className="px-3 pb-0.5 pt-2 text-xs font-semibold">{a.type}</div>}
                <button type="button" role="option" aria-selected={a.id === value} data-at={i === at} tabIndex={-1} onMouseMove={() => setAt(i)} onClick={() => pick(a.id)}
                  className={cn('block w-full cursor-pointer px-4 py-1.5 text-left text-xs', i === at ? 'bg-primary text-primary-foreground' : a.id === value && 'bg-primary/10')}>{a.name}</button>
              </div>
            ))}
            {!shown.length && <p className="px-3 py-2 text-xs text-muted-foreground">No account with that name. Add it in the books first, then sync.</p>}
          </div>
        </div>
      )}
    </div>
  )
}

function RowMenu({ onClone, onInsert }: { onClone: () => void; onInsert: () => void }) {
  const [open, setOpen] = useState(false)
  const ref = useClickAway(open, () => setOpen(false))
  const item = (t: string, go: () => void) => (
    <button type="button" className="block w-full cursor-pointer whitespace-nowrap px-3 py-1.5 text-left text-xs hover:bg-primary hover:text-primary-foreground" onClick={() => { go(); setOpen(false) }}>{t}</button>
  )
  return (
    <div ref={ref} className="relative" onKeyDown={(e) => { if (e.key === 'Escape') setOpen(false) }}>
      <button type="button" aria-label="More for this row" aria-expanded={open} className="cursor-pointer rounded p-0.5 text-muted-foreground hover:bg-muted" onClick={() => setOpen(!open)}><MoreVertical className="h-4 w-4" /></button>
      {open && <div className="absolute right-0 top-full z-30 mt-1 rounded-md border border-border bg-card py-1 shadow-lg">{item('Clone', onClone)}{item('Insert new row', onInsert)}</div>}
    </div>
  )
}

const ITC_OPTIONS = [['eligible', 'Eligible for ITC'], ['ineligible_section17', 'Ineligible: section 17(5)'], ['ineligible_others', 'Ineligible: others']] as const

export function BillItemTable({ rows, onRows, accounts, billAccount, onAllAccounts, rates, interState, lineDiscount, showItc, suggest, editable, options, note }: {
  rows: BillRow[]; onRows: (r: BillRow[]) => void
  accounts: LedgerT[]
  /** The account of rows that don't carry their own. */
  billAccount: number | null
  /** One account for every row, now and for rows added later. */
  onAllAccounts: (id: number) => void
  rates: string[]; interState: boolean; lineDiscount: boolean; showItc: boolean
  suggest: (r: BillRow) => BillSuggestT
  editable: boolean
  /** What sits over the table: reverse charge, inter-state, discount level. */
  options: ReactNode
  note?: ReactNode
}) {
  const [bulk, setBulk] = useState(false)
  const many = rows.length > 1
  const taxName = (r: string) => `${interState ? 'IGST' : 'GST'}${r} [${r}%]`
  const accName = (id: number) => accounts.find((a) => a.id === id)?.name
  const change = (id: number, p: Partial<BillRow>) => onRows(rows.map((x) => {
    if (x.uid !== id) return x
    const n = { ...x, ...p }
    if ('unit_rate' in p && num(n.unit_rate) > 0 && !n.qty) n.qty = '1'
    if (('qty' in p || 'unit_rate' in p) && num(n.qty) > 0 && num(n.unit_rate) > 0) n.taxable = String(r2(num(n.qty) * num(n.unit_rate)))
    return n
  }))
  const setAccount = (r: BillRow, id: number) => (many ? change(r.uid, { account_id: id }) : onAllAccounts(id))
  const blank = () => toRow({ taxable: '', rate: rows[rows.length - 1]?.rate ?? null })
  const insert = (i: number, r: BillRow) => onRows([...rows.slice(0, i + 1), r, ...rows.slice(i + 1)])

  // A table when there is room for one; when the document sits beside it, each row folds into two or three lines.
  const cols = lineDiscount
    ? '@min-[740px]:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)_50px_88px_72px_128px_92px_44px]'
    : '@min-[740px]:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)_60px_92px_126px_104px_44px]'
  const narrow = lineDiscount ? 'grid-cols-[3fr_5fr_4fr_6fr_5fr]' : 'grid-cols-[3fr_5fr_6fr_5fr]'
  const cell = 'min-w-0 @min-[740px]:border-l @min-[740px]:border-border @min-[740px]:p-2'
  const full = 'col-span-full @min-[740px]:col-span-1'
  const small = (t: string) => <span className="mb-0.5 block text-[11px] text-muted-foreground @min-[740px]:hidden" aria-hidden>{t}</span>
  const figure = 'h-8 px-1.5 text-right text-xs tabular-nums'

  return (
    <div className="@container">
      <div className="mb-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs">{options}</div>
      {note}
      <div className="rounded-md border border-border">
        <div className="flex items-center rounded-t-md bg-muted px-3 py-2">
          <span className="text-sm font-semibold">Item table</span>
          {editable && many && <button type="button" aria-expanded={bulk} className="ml-auto cursor-pointer text-xs text-primary hover:underline" onClick={() => setBulk(!bulk)}>{bulk ? 'Close bulk actions' : 'Bulk actions'}</button>}
        </div>
        {bulk && editable && many && (
          <div className="grid items-center gap-2 border-t border-border bg-primary/5 px-3 py-2 text-xs @min-[740px]:grid-cols-[auto_minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)]">
            <span>Set on all {rows.length} rows:</span>
            <AccountPicker accounts={accounts} value={null} warn={false} placeholder="Account…" label="Account for all rows" onChange={onAllAccounts} />
            <Select className="h-8 text-xs" value="" aria-label="Tax for all rows" onChange={(e) => onRows(rows.map((r) => ({ ...r, rate: e.target.value })))}>
              <option value="" disabled>Tax…</option>
              {rates.map((r) => <option key={r} value={r}>{taxName(r)}</option>)}
            </Select>
            {showItc && <Select className="h-8 text-xs" value="" aria-label="ITC for all rows" onChange={(e) => onRows(rows.map((r) => ({ ...r, itc: e.target.value as BillLineT['itc'] })))}>
              <option value="" disabled>ITC…</option>
              {ITC_OPTIONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
            </Select>}
          </div>
        )}
        <div className={cn('hidden border-t border-border text-[11px] font-semibold uppercase tracking-wide text-muted-foreground @min-[740px]:grid', cols)}>
          {([['Item details'], ['Account'], ['Quantity', 1], ['Rate', 1], ...(lineDiscount ? [['Disc. ₹', 1]] : []), ['Tax'], ['Amount', 1]] as [string, 1?][])
            .map(([t, right], i) => <div key={t} className={cn('truncate px-2 py-1.5', i > 0 && 'border-l border-border', right && 'text-right')} title={t}>{t === 'Quantity' ? 'Qty' : t}</div>)}
        </div>
        {rows.map((l, i) => {
          const own = l.account_id ?? billAccount
          const s = suggest(l)
          const worked = r2(num(l.qty) * num(l.unit_rate))
          const off = worked > 0 && Math.abs(worked - num(l.taxable)) > 0.05
          const actions = <>
            <RowMenu onClone={() => insert(i, toRow(fromRow(l), l.sug))} onInsert={() => insert(i, blank())} />
            {many && <button type="button" aria-label="Remove row" className="cursor-pointer rounded p-0.5 text-danger hover:bg-danger/10" onClick={() => onRows(rows.filter((x) => x.uid !== l.uid))}><CircleX className="h-4 w-4" /></button>}
          </>
          return (
            <div key={l.uid} role="group" aria-label={`Row ${i + 1}`} className={cn('grid gap-x-2 gap-y-2 border-t border-border p-2 @min-[740px]:gap-0 @min-[740px]:p-0', narrow, cols)}>
              <div className={cn(cell, full, 'flex gap-1 @min-[740px]:border-l-0')}>
                <div className="min-w-0 flex-1">
                  <textarea rows={2} value={l.description ?? ''} aria-label="Item details" placeholder="Type the item or service bought"
                    onChange={(e) => change(l.uid, { description: e.target.value })}
                    className="block max-h-32 w-full resize-none rounded-md border border-transparent bg-transparent px-1.5 py-1 text-xs leading-snug outline-none [field-sizing:content] hover:border-border focus:border-primary focus:bg-card" />
                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 px-1.5 text-[11px] text-muted-foreground">
                    <label className="flex items-center gap-1">HSN/SAC:
                      <input value={l.hsn ?? ''} aria-label="HSN/SAC" placeholder="add" inputMode="numeric" onChange={(e) => change(l.uid, { hsn: e.target.value.replace(/[^0-9]/g, '') })}
                        className="w-16 border-b border-dashed border-border bg-transparent font-mono text-foreground outline-none focus:border-primary" /></label>
                    {showItc && <select value={l.itc ?? 'eligible'} aria-label="ITC eligibility" onChange={(e) => change(l.uid, { itc: e.target.value as BillLineT['itc'] })}
                      className={cn('max-w-full cursor-pointer border-b border-dashed border-border bg-transparent outline-none focus:border-primary', l.itc && l.itc !== 'eligible' && 'text-danger')}>
                      {ITC_OPTIONS.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
                    </select>}
                  </div>
                </div>
                {editable && <div className="flex shrink-0 items-start @min-[740px]:hidden">{actions}</div>}
              </div>
              <div className={cn(cell, full)}>
                <AccountPicker accounts={accounts} value={own} onChange={(id) => setAccount(l, id)} />
                {s && (own === s.id
                  ? <p className="mt-1 line-clamp-2 text-[11px] leading-snug text-muted-foreground" title={`${s.reason} (${s.score})`}>{s.reason}</p>
                  : <p className="mt-1 text-[11px] leading-snug text-muted-foreground" title={`${s.reason} (${s.score})`}>Suggested: {accName(s.id)}
                    {editable && <button type="button" className="ml-1 cursor-pointer text-primary hover:underline" onClick={() => setAccount(l, s.id)}>use</button>}</p>)}
              </div>
              <div className={cell}>{small('Qty')}
                <Input className={figure} inputMode="decimal" placeholder="1" value={l.qty ?? ''} aria-label="Quantity" onChange={(e) => change(l.uid, { qty: e.target.value })} /></div>
              <div className={cell}>{small('Rate')}
                <Input className={figure} inputMode="decimal" placeholder={l.taxable || '0.00'} value={l.unit_rate ?? ''} aria-label="Rate" onChange={(e) => change(l.uid, { unit_rate: e.target.value })} /></div>
              {lineDiscount && <div className={cell}>{small('Discount ₹')}
                <Input className={figure} inputMode="decimal" placeholder="0" value={l.discount ?? ''} aria-label="Row discount" onChange={(e) => change(l.uid, { discount: e.target.value })} /></div>}
              <div className={cell}>{small('Tax')}
                <Select className={cn('h-8 px-1 text-xs', l.rate === null && 'border-warning')} value={l.rate ?? ''} aria-label="Tax" onChange={(e) => change(l.uid, { rate: e.target.value || null })}>
                  <option value="">Select a tax</option>
                  {rates.map((r) => <option key={r} value={r}>{taxName(r)}</option>)}
                </Select></div>
              <div className={cell}>{small('Amount')}
                <Input className={cn(figure, 'font-semibold @min-[740px]:border-transparent @min-[740px]:hover:border-border @min-[740px]:focus:border-primary')} inputMode="decimal" placeholder="0.00" value={l.taxable} aria-label="Amount"
                  onChange={(e) => change(l.uid, { taxable: e.target.value })} />
                {num(l.discount) > 0 && <p className="mt-0.5 px-2 text-right text-[11px] tabular-nums text-muted-foreground">net {money(r2(num(l.taxable) - num(l.discount)))}</p>}
                {off && <p className="mt-0.5 text-right text-[11px] leading-snug text-[oklch(0.45_0.1_70)]" title="The amount is what gets posted, as quantity 1">qty × rate is {money(worked)}</p>}
              </div>
              {editable && <div className="hidden items-start justify-center border-l border-border py-3 @min-[740px]:flex">{actions}</div>}
            </div>
          )
        })}
      </div>
      {editable && <button type="button" className="mt-2 inline-flex cursor-pointer items-center gap-1.5 rounded-md bg-primary/10 px-3 py-1.5 text-xs font-medium text-primary hover:bg-primary/15"
        onClick={() => onRows([...rows, blank()])}><Plus className="h-3.5 w-3.5" /> Add new row</button>}
    </div>
  )
}
