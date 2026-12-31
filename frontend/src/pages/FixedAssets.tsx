import { useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Download, FileSpreadsheet, Plus, RefreshCw, Settings2, Trash2, X } from 'lucide-react'
import { Fragment, useState } from 'react'
import { FileDrop } from '@/components/FileDrop'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { companyLine, useAuth } from '@/lib/auth'
import { cn, fmtDate } from '@/lib/utils'

// ---- types ------------------------------------------------------------------------------------------
type Opt = { value: string; label: string; block?: string }
type AssetRow = { id: number; asset_no: string; name: string; cls: string; it_block: string; it_block_own: string | null; vendor: string | null
  bill_no: string | null; bill_date: string; put_to_use: string | null; cost: string; units: string | null; ledger_name: string | null; source: string
  opening: { as_at: string; acc_dep: string } | null; life_own: string | null; residual_own: string | null; rate_own: string | null
  disposal_date: string | null; sale_value: string | null; note: string | null
  open_cost: string; add: string; ded: string; close_cost: string; open_dep: string; dep: string; dep_out: string; close_dep: string
  gain: string; sale: string; life: string | null; residual: string | null; rate: string | null; rebuilt: boolean
  nbv_open: string; nbv_close: string; as_per_books: string | null }
type ClassTot = { cls: string; label: string; head: string; count: number; open_cost: string; add: string; ded: string; close_cost: string
  open_dep: string; dep: string; dep_out: string; close_dep: string; nbv_open: string; nbv_close: string }
type Block = { block: string; label: string; rate: string; open: string; add_full: string; add_half: string; ded: string; before: string
  dep_full: string; dep_half: string; dep: string; close: string; stcg: string; ceased: boolean }
type Check = { id: string; kind: 'cost' | 'open_dep' | 'close_dep' | 'dep'; what: string; far: string; books: string; diff: string; actions: string[]; hint: string }
type ImportRow = { key: number; kind: 'asset' | 'credit'; name: string; cls: string | null; vendor: string | null; bill_no: string | null
  bill_date: string | null; put_to_use: string | null; cost: string | null; ledger_name?: string | null; note?: string | null; keep: boolean
  problems: string[]; duplicate?: boolean; overlap?: { id: number; asset_no: string; name: string; source: string } | null; line_no?: number; opening_acc_dep?: string | null }
type Pending = { id: number; source: string; filename: string | null; rows: ImportRow[]; issues: string[] }
type BookRateT = { cls: string; from: string; life: string | null; residual: string | null; rate?: string | null; own: boolean }
type ItRateT = { block: string; from: string; rate: string; own: boolean }
type FaSettings = { book_method: 'slm' | 'wdv' | 'it'; book_rates: BookRateT[]; it_rates: ItRateT[]; it_opening: { from: string; wdv: Record<string, string> } | null }
type LedgerChoice = { key: string; name: string; type: string | null; sub: string | null; suggestion: { sub: string; why: string } | null; cur: string | null }
type Far = { scope: { org_id: number; client_id: number; period_from: string; period_to: string; set_id: number | null; set_status: string | null }; can_prepare: boolean; settings: FaSettings
  book_subs: Opt[]; ledgers: LedgerChoice[]; books_from: 'statements' | 'zoho' | null; books_at: string | null
  rates: { book: BookRateT[]; it: ItRateT[] }; classes_list: Opt[]; blocks_list: Opt[]; rows: AssetRow[]; classes: ClassTot[]
  total: Record<string, string>; it: { rebuilt: boolean; from: string; blocks: Block[] }; gain: string
  outside_year: { id: number; asset_no: string; name: string; cls: string; bill_date: string; disposal_date: string | null; cost: string }[]
  checks: Check[]; pending: Pending | null; zoho_linked: boolean; sources: Record<string, number>; zoho_from: string; zoho_to: string
  books_years: { at: string; years: Record<string, { cost: string; acc_dep: string; wdv: string }> } | null
  history: { years: { from: string; to: string; label: string }[]; assets: Record<string, Record<string, { cost: string; dep: string; wdv: string; add: string; ded: string }>>
    rates: Record<string, { first: string | null; now: string | null }> } }

const METHOD: Record<string, string> = { slm: 'Companies Act: straight line method (SLM)', wdv: 'Companies Act: written down value method (WDV)',
  it: 'Income Tax only: written down value at Income Tax rates' }

const n = (v: string | number | null | undefined) => {
  const x = Number(v ?? 0)
  if (!x) return '–'
  const s = Math.abs(x).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  return x < 0 ? `(${s})` : s
}

function Modal({ title, children, onClose, actions, wide }: { title: string; children: React.ReactNode; onClose: () => void; actions?: React.ReactNode; wide?: boolean }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" role="dialog" aria-modal="true" aria-label={title}>
      <div className={cn('flex max-h-[88vh] w-full flex-col rounded-lg border border-border bg-card shadow-xl', wide ? 'max-w-6xl' : 'max-w-2xl')}>
        <div className="flex items-center justify-between border-b border-border px-4 py-3">
          <h2 className="text-base font-semibold">{title}</h2>
          <button className="cursor-pointer text-muted-foreground hover:text-foreground" aria-label="Close" onClick={onClose}><X className="h-4 w-4" /></button>
        </div>
        <div className="flex-1 overflow-y-auto px-4 py-3 text-sm">{children}</div>
        {actions && <div className="flex justify-end gap-2 border-t border-border px-4 py-3">{actions}</div>}
      </div>
    </div>
  )
}

// ---- the tab ----------------------------------------------------------------------------------------------
export function FixedAssetsTab({ oid, from, to, clientId }: { oid: number; from: string; to: string; clientId: number }) {
  const qc = useQueryClient()
  const base = `/api/orgs/${oid}/far`
  const q = `f=${from}&t=${to}`
  const { data: f, error } = useQuery<Far>({ queryKey: ['far', oid, from, to], queryFn: () => api(`${base}?${q}`) })
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [editing, setEditing] = useState<AssetRow | 'new' | null>(null)
  const [rates, setRates] = useState(false)
  const [confirm, setConfirm] = useState<{ check: Check; action: string } | null>(null)
  const [view, setView] = useState<'book' | 'years' | 'it'>('years')
  const [dropSource, setDropSource] = useState<string | null>(null)
  const [zoho, setZoho] = useState(false)
  const refresh = () => { qc.invalidateQueries({ queryKey: ['far', oid] }); qc.invalidateQueries({ queryKey: ['fs-set'] }) }
  if (error) return <p className="text-sm text-danger">{(error as Error).message}</p>
  if (!f) return <p className="text-sm text-muted-foreground">Loading…</p>
  const edit = f.can_prepare
  const run = async (what: string, fn: () => Promise<unknown>) => {
    setMsg(''); setBusy(what)
    try { await fn(); refresh() } catch (e: any) { setMsg(e.message) } finally { setBusy('') }
  }
  const clsLabel = Object.fromEntries(f.classes_list.map((c) => [c.value, c.label]))
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {edit && f.zoho_linked && <Button onClick={() => setZoho(true)} disabled={!!busy}>
          <RefreshCw className={cn('h-4 w-4', busy === 'zoho' && 'animate-spin')} /> {busy === 'zoho' ? 'Reading Zoho…' : 'Read assets from Zoho'}</Button>}
        {edit && <Button variant="outline" onClick={() => setEditing('new')}><Plus className="h-4 w-4" /> Add an asset</Button>}
        <Button variant="outline" onClick={() => download('/api/fa/template', 'fixed-asset-register-template.xlsx').catch((e) => setMsg(e.message))}>
          <Download className="h-4 w-4" /> Excel template</Button>
        {f.rows.length > 0 && <Button variant="outline" onClick={() => download(`${base}/excel?${q}`, `fixed-asset-register-${to}.xlsx`).catch((e) => setMsg(e.message))}>
          <FileSpreadsheet className="h-4 w-4" /> Register as Excel</Button>}
        <Button variant="outline" onClick={() => setRates(true)}><Settings2 className="h-4 w-4" /> Method and rates</Button>
        <span className="text-xs text-muted-foreground">Prepared on: <b>{METHOD[f.settings.book_method]}</b></span>
      </div>
      {edit && (
        <div className="flex flex-wrap items-end gap-2">
          <div className="w-80"><FileDrop label="Upload the register (Excel)" hint="The template, or your own register in the same layout" file={file} onFile={setFile} /></div>
          <Button disabled={!file || !!busy} onClick={() => run('upload', async () => {
            const fd = new FormData(); fd.append('file', file!)
            await api(`${base}/upload?${q}`, { form: fd }); setFile(null)
          })}>{busy === 'upload' ? 'Reading…' : 'Read the sheet'}</Button>
        </div>
      )}
      {msg && <p className="text-sm text-danger">{msg}</p>}
      {(f.sources?.zoho ?? 0) > 0 && (f.sources?.upload ?? 0) > 0 && (
        <div className="flex flex-wrap items-center gap-3 rounded-md border border-[oklch(0.8_0.12_75)] bg-[oklch(0.97_0.04_85)] px-3 py-2 text-sm dark:bg-[oklch(0.3_0.05_75)]">
          <AlertTriangle className="h-4 w-4 shrink-0 text-[oklch(0.6_0.14_75)]" />
          <span className="flex-1">The register holds {f.sources.zoho} asset{f.sources.zoho === 1 ? '' : 's'} read from Zoho and {f.sources.upload} from an uploaded sheet. If both cover the same assets, they are counted twice and the figures won't agree with your register.</span>
          {edit && <><Button variant="outline" onClick={() => setDropSource('zoho')}>Remove the {f.sources.zoho} from Zoho</Button>
            <Button variant="outline" onClick={() => setDropSource('upload')}>Remove the {f.sources.upload} from the sheet</Button></>}
        </div>
      )}
      {dropSource && (
        <Modal title="Remove these assets from the register?" onClose={() => setDropSource(null)} actions={<>
          <Button variant="outline" onClick={() => setDropSource(null)}>Cancel</Button>
          <Button variant="danger" onClick={() => { const src = dropSource; setDropSource(null)
            run('drop', () => api(`${base}/assets?${q}&source=${src}`, { method: 'DELETE' })) }}>Yes, remove {f.sources[dropSource]}</Button></>}>
          <p>All {f.sources[dropSource]} assets that came {dropSource === 'zoho' ? 'from Zoho' : 'from the uploaded sheet'} are taken out of the register, with any figures kept on them. Nothing in Zoho changes. You can read them in again later.</p>
        </Modal>
      )}
      <AssetLedgers f={f} edit={edit} base={base} q={q} onDone={refresh} />
      <div className="flex flex-wrap items-center gap-1">
        {([['years', 'Year by year'], ['book', `Movement ${f.scope.period_to.slice(0, 4)}`], ['it', 'Income Tax blocks']] as const).map(([v, l]) => (
          <button key={v} onClick={() => setView(v)} className={cn('cursor-pointer rounded-md px-3 py-1 text-sm', view === v ? 'bg-primary text-primary-foreground' : 'bg-muted')}>{l}</button>
        ))}
        {view === 'years' && edit && f.zoho_linked && f.history.years.length > 0 && <Button size="sm" variant="outline" className="ml-auto" disabled={!!busy}
          onClick={() => run('books', () => api(`${base}/books-years?${q}`, { method: 'POST' }))}>
          <RefreshCw className={cn('h-3.5 w-3.5', busy === 'books' && 'animate-spin')} /> {busy === 'books' ? 'Reading Zoho TB…' : 'Compare WDV with Zoho TB'}</Button>}
      </div>
      {view === 'years' && <YearByYear f={f} clsLabel={clsLabel} edit={edit} onEdit={setEditing} />}
      {view === 'book' && <Register f={f} clsLabel={clsLabel} edit={edit} onEdit={setEditing} />}
      {view === 'it' && <ItChart f={f} />}
      {zoho && <ZohoModal f={f} onClose={() => setZoho(false)} onGo={(qs) => { setZoho(false); run('zoho', () => api(`${base}/zoho?${q}&${qs}`, { method: 'POST' })) }} />}
      {f.pending && <PendingModal f={f} p={f.pending} onDone={(kept) => { const z = kept && f.pending?.source === 'zoho'; refresh()
        if (z) run('books', () => api(`${base}/books-years?${q}`, { method: 'POST' })) }} />}
      {editing && <AssetModal f={f} base={base} q={q} a={editing === 'new' ? null : editing} onClose={() => setEditing(null)} onDone={() => { setEditing(null); refresh() }} />}
      {rates && <RatesModal f={f} clientId={clientId} onClose={() => setRates(false)} onDone={() => { setRates(false); refresh() }} />}
      {confirm && (
        <Modal title="Change the register?" onClose={() => setConfirm(null)} actions={<>
          <Button variant="outline" onClick={() => setConfirm(null)}>Cancel</Button>
          <Button onClick={() => { const c = confirm; setConfirm(null)
            run('resolve', () => api(`${base}/resolve?${q}`, { body: { check: c.check.id, action: c.action } })) }}>Yes, go ahead</Button></>}>
          <p className="mb-2 font-medium">{confirm.check.what}: register {n(confirm.check.far)}, books {n(confirm.check.books)}.</p>
          {confirm.action === 'use_books' && <p>The books' figure ({n(confirm.check.books)}) replaces the register's, spread over the assets in proportion to the register's own figures. Each asset shows "as per books", and you can go back to the register's figure on the asset.</p>}
          {confirm.action === 'balancing_item' && <p>An asset "difference as per books" of {n(confirm.check.diff)} is added to the register so it agrees with the books. Replace it with the actual assets when you know them.</p>}
        </Modal>
      )}
    </div>
  )
}

// ---- every year: cost, depreciation and WDV per asset ---------------------------------------------------------
function YearByYear({ f, clsLabel, edit, onEdit }: { f: Far; clsLabel: Record<string, string>; edit: boolean; onEdit: (a: AssetRow) => void }) {
  const years = f.history.years
  const all = [...f.rows]
  const ids = new Set(all.map((r) => String(r.id)))
  const gone = f.outside_year.filter((a) => !ids.has(String(a.id)) && f.history.assets[String(a.id)] && Object.keys(f.history.assets[String(a.id)]).length)
  if (!years.length) return <p className="text-sm text-muted-foreground">No assets in the register yet. {f.zoho_linked ? 'Read them from Zoho, upload the template, or add them one by one.' : 'Upload the Excel template, or add them one by one.'}</p>
  const num = 'px-2 py-1.5 text-right tabular-nums whitespace-nowrap'
  const pct = (v: string | null | undefined) => (v == null ? '' : `${Number(v)}%`)
  const list = [...all.map((r) => ({ id: String(r.id), no: r.asset_no, name: r.name, cls: r.cls, put: r.put_to_use, cost: r.cost, row: r as AssetRow | null })),
    ...gone.map((a) => ({ id: String(a.id), no: a.asset_no, name: a.name, cls: a.cls, put: a.bill_date, cost: a.cost, row: null }))]
  const by = f.books_years
  const tot = (k: 'cost' | 'dep' | 'wdv', y: string) => list.reduce((s, a) => s + Number(f.history.assets[a.id]?.[y]?.[k] ?? 0), 0)
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="text-xs">
        <thead className="bg-muted/60 text-left">
          <tr>
            <th rowSpan={2} className="sticky left-0 bg-muted px-2 py-2">No</th><th rowSpan={2} className="sticky left-12 min-w-48 bg-muted px-2 py-2">Asset</th>
            <th rowSpan={2} className="px-2 py-2">Category</th><th rowSpan={2} className="px-2 py-2">Put to use</th><th rowSpan={2} className={num}>Total cost</th>
            <th rowSpan={2} className={num}>Rate (first / now)</th>
            {years.map((y) => <th key={y.to} colSpan={3} className="border-l border-border px-2 py-1 text-center">{y.label}</th>)}
          </tr>
          <tr>{years.map((y) => <Fragment key={y.to}><th className={cn(num, 'border-l border-border')}>Cost</th><th className={num}>Depreciation</th><th className={num}>WDV {fmtDate(y.to)}</th></Fragment>)}</tr>
        </thead>
        <tbody>
          {list.map((a) => {
            const rt = f.history.rates[a.id]
            return (
              <tr key={a.id} className={cn('border-t border-border', edit && a.row && 'cursor-pointer hover:bg-muted/40')} onClick={() => edit && a.row && onEdit(a.row)}>
                <td className="sticky left-0 bg-card px-2 py-1.5 whitespace-nowrap">{a.no}</td><td className="sticky left-12 bg-card px-2 py-1.5">{a.name}</td>
                <td className="px-2 py-1.5 whitespace-nowrap">{clsLabel[a.cls] ?? ''}</td><td className="px-2 py-1.5 whitespace-nowrap">{fmtDate(a.put)}</td>
                <td className={num}>{n(a.cost)}</td><td className={num}>{rt ? `${pct(rt.first)} / ${pct(rt.now)}` : ''}</td>
                {years.map((y) => { const v = f.history.assets[a.id]?.[y.to]; return (
                  <Fragment key={y.to}><td className={cn(num, 'border-l border-border')}>{v ? n(v.cost) : ''}</td><td className={num}>{v ? n(v.dep) : ''}</td><td className={num}>{v ? n(v.wdv) : ''}</td></Fragment>) })}
              </tr>
            )
          })}
          <tr className="border-t-2 border-border bg-muted/40 font-semibold">
            <td className="sticky left-0 bg-muted px-2 py-2" /><td className="sticky left-12 bg-muted px-2 py-2">Total</td><td colSpan={4} />
            {years.map((y) => <Fragment key={y.to}><td className={cn(num, 'border-l border-border')}>{n(tot('cost', y.to))}</td><td className={num}>{n(tot('dep', y.to))}</td><td className={num}>{n(tot('wdv', y.to))}</td></Fragment>)}
          </tr>
          {by && <tr className="border-t border-border bg-muted/20">
            <td className="sticky left-0 bg-card px-2 py-1.5" /><td className="sticky left-12 bg-card px-2 py-1.5 font-medium">As per Zoho TB</td><td colSpan={4} className="px-2 py-1.5 text-muted-foreground">read {new Date(by.at).toLocaleString('en-IN')}</td>
            {years.map((y) => { const b = by.years[y.to]; return <Fragment key={y.to}><td className={cn(num, 'border-l border-border')}>{b ? n(b.cost) : ''}</td><td className={num} /><td className={num}>{b ? n(b.wdv) : ''}</td></Fragment> })}
          </tr>}
          {by && <tr className="border-t border-border font-semibold">
            <td className="sticky left-0 bg-card px-2 py-1.5" /><td className="sticky left-12 bg-card px-2 py-1.5">Difference</td><td colSpan={4} />
            {years.map((y) => { const b = by.years[y.to]; const dc = b ? tot('cost', y.to) - Number(b.cost) : 0; const dw = b ? tot('wdv', y.to) - Number(b.wdv) : 0
              const red = (d: number) => (Math.abs(d) > 1 ? 'bg-danger/10 text-danger' : 'text-[oklch(0.42_0.12_150)]')
              return <Fragment key={y.to}><td className={cn(num, 'border-l border-border', b && red(dc))}>{b ? n(dc) : ''}</td><td className={num} /><td className={cn(num, b && red(dw))}>{b ? n(dw) : ''}</td></Fragment> })}
          </tr>}
        </tbody>
      </table>
    </div>
  )
}

// ---- the register ------------------------------------------------------------------------------------------------
function Register({ f, clsLabel, edit, onEdit }: { f: Far; clsLabel: Record<string, string>; edit: boolean; onEdit: (a: AssetRow) => void }) {
  if (!f.rows.length) return <p className="text-sm text-muted-foreground">No assets in the register for this year yet. {f.zoho_linked ? 'Read them from Zoho, upload the template, or add them one by one.' : 'Upload the Excel template, or add them one by one.'}</p>
  const byCls = f.classes.map((c) => ({ c, rows: f.rows.filter((r) => r.cls === c.cls) }))
  const num = 'px-2 py-1.5 text-right tabular-nums'
  return (
    <div className="overflow-x-auto rounded-lg border border-border">
      <table className="w-full text-xs">
        <thead className="bg-muted/60 text-left">
          <tr>
            <th className="px-2 py-2">No</th><th className="px-2 py-2">Description</th><th className="px-2 py-2">Vendor / bill</th><th className="px-2 py-2">Put to use</th>
            <th className={num}>Cost at start</th><th className={num}>Additions</th><th className={num}>Deletions</th><th className={num}>Cost at end</th>
            <th className={num}>Dep. at start</th><th className={num}>For the year</th><th className={num}>On deletions</th><th className={num}>Dep. at end</th><th className={num}>WDV at end</th>
          </tr>
        </thead>
        <tbody>
          {byCls.map(({ c, rows }) => (
            <Fragment key={c.cls}>
              <tr className="bg-muted/30"><td colSpan={13} className="px-2 py-1.5 font-semibold">{clsLabel[c.cls]}</td></tr>
              {rows.map((r) => (
                <tr key={r.id} className={cn('border-t border-border', edit && 'cursor-pointer hover:bg-muted/40')} onClick={() => edit && onEdit(r)}>
                  <td className="px-2 py-1.5 whitespace-nowrap">{r.asset_no}</td>
                  <td className="px-2 py-1.5">{r.name}
                    <div className="flex flex-wrap gap-1">
                      {r.as_per_books && <Badge tone="info">{r.as_per_books}</Badge>}
                      {r.disposal_date && <Badge tone="neutral">Sold {fmtDate(r.disposal_date)}</Badge>}
                      {r.rebuilt && Number(r.open_cost) > 0 && !r.as_per_books && <span className="text-[10px] text-muted-foreground">worked out from {fmtDate(r.put_to_use)}</span>}
                    </div></td>
                  <td className="px-2 py-1.5">{r.vendor}{r.bill_no ? ` · ${r.bill_no}` : ''}<div className="text-muted-foreground">{fmtDate(r.bill_date)}</div></td>
                  <td className="px-2 py-1.5 whitespace-nowrap">{fmtDate(r.put_to_use)}</td>
                  <td className={num}>{n(r.open_cost)}</td><td className={num}>{n(r.add)}</td><td className={num}>{n(r.ded)}</td><td className={num}>{n(r.close_cost)}</td>
                  <td className={num}>{n(r.open_dep)}</td><td className={num}>{n(r.dep)}</td><td className={num}>{n(r.dep_out)}</td><td className={num}>{n(r.close_dep)}</td><td className={num}>{n(r.nbv_close)}</td>
                </tr>
              ))}
              <tr className="border-t border-border font-semibold">
                <td colSpan={4} className="px-2 py-1.5">Total: {clsLabel[c.cls]}</td>
                {(['open_cost', 'add', 'ded', 'close_cost', 'open_dep', 'dep', 'dep_out', 'close_dep', 'nbv_close'] as const).map((k) => <td key={k} className={num}>{n(c[k])}</td>)}
              </tr>
            </Fragment>
          ))}
          <tr className="border-t-2 border-border bg-muted/40 font-semibold">
            <td colSpan={4} className="px-2 py-2">Total</td>
            {['open_cost', 'add', 'ded', 'close_cost', 'open_dep', 'dep', 'dep_out', 'close_dep', 'nbv_close'].map((k) => <td key={k} className={num}>{n(f.total[k])}</td>)}
          </tr>
        </tbody>
      </table>
      {Number(f.gain) !== 0 && <p className="px-3 py-2 text-xs">{Number(f.gain) > 0 ? 'Profit' : 'Loss'} on sale of assets: {n(Math.abs(Number(f.gain)))}</p>}
      {f.outside_year.length > 0 && <p className="px-3 py-2 text-xs text-muted-foreground">{f.outside_year.length} asset{f.outside_year.length > 1 ? 's are' : ' is'} not in this year (bought later or sold earlier).</p>}
    </div>
  )
}

function ItChart({ f }: { f: Far }) {
  const rows = f.it.blocks.filter((b) => [b.open, b.add_full, b.add_half, b.ded, b.close, b.stcg].some((v) => Number(v)))
  const num = 'px-2 py-1.5 text-right tabular-nums'
  return (
    <div className="space-y-2">
      {f.it.rebuilt && <p className="flex items-center gap-2 text-xs text-[oklch(0.5_0.14_75)]"><AlertTriangle className="h-4 w-4" />
        No opening WDV was entered, so the blocks are rebuilt from the register from {fmtDate(f.it.from)}. Enter last year's closing WDV per block in Method and rates if the tax computation differs.</p>}
      <div className="overflow-x-auto rounded-lg border border-border">
        <table className="w-full text-xs">
          <thead className="bg-muted/60 text-left"><tr>
            <th className="px-2 py-2">Block</th><th className={num}>Rate</th><th className={num}>WDV at start</th><th className={num}>Added (180 days +)</th><th className={num}>Added (&lt; 180 days)</th>
            <th className={num}>Sales</th><th className={num}>Depreciation</th><th className={num}>WDV at end</th><th className={num}>STCG / (loss)</th></tr></thead>
          <tbody>
            {rows.map((b) => (
              <tr key={b.block} className="border-t border-border">
                <td className="px-2 py-1.5">{b.label}{b.ceased && <Badge tone="neutral" className="ml-1">block ceased</Badge>}</td>
                <td className={num}>{Number(b.rate)}%</td><td className={num}>{n(b.open)}</td><td className={num}>{n(b.add_full)}</td><td className={num}>{n(b.add_half)}</td>
                <td className={num}>{n(b.ded)}</td><td className={num}>{n(b.dep)}</td><td className={num}>{n(b.close)}</td><td className={num}>{n(b.stcg)}</td>
              </tr>
            ))}
            {!rows.length && <tr><td colSpan={9} className="px-3 py-4 text-center text-muted-foreground">Nothing for this year.</td></tr>}
            {rows.length > 0 && <tr className="border-t-2 border-border bg-muted/40 font-semibold"><td className="px-2 py-2" colSpan={2}>Total</td>
              {(['open', 'add_full', 'add_half', 'ded', 'dep', 'close', 'stcg'] as const).map((k) => <td key={k} className={num}>{n(rows.reduce((s, b) => s + Number(b[k]), 0))}</td>)}</tr>}
          </tbody>
        </table>
      </div>
    </div>
  )
}

// ---- before reading Zoho: from when, and on which method --------------------------------------------------------
function ZohoModal({ f, onClose, onGo }: { f: Far; onClose: () => void; onGo: (qs: string) => void }) {
  const empty = Object.values(f.sources ?? {}).reduce((s, x) => s + x, 0) === 0
  const [mode, setMode] = useState<'inception' | 'date'>(empty ? 'inception' : 'date')
  const [from, setFrom] = useState(f.zoho_from)
  const [to, setTo] = useState(f.zoho_to)
  const [method, setMethod] = useState(f.settings.book_method)
  const qs = `mode=${mode}&end=${to}&method=${method}` + (mode === 'date' ? `&start=${from}` : '')
  return (
    <Modal title="Read assets from Zoho" onClose={onClose} actions={<>
      <Button variant="outline" onClick={onClose}>Cancel</Button>
      <Button onClick={() => onGo(qs)} disabled={!to || (mode === 'date' && !from)}>Read from Zoho</Button></>}>
      <div className="space-y-3">
        <div>
          <p className="mb-1 font-medium">Read the asset ledgers</p>
          <label className="flex items-start gap-2"><input type="radio" checked={mode === 'inception'} onChange={() => setMode('inception')} className="mt-1" />
            <span>From inception<span className="block text-xs text-muted-foreground">Zoho gives at most 10 years, so anything older comes in as Zoho's opening balance.</span></span></label>
          <label className="mt-1 flex items-start gap-2"><input type="radio" checked={mode === 'date'} onChange={() => setMode('date')} className="mt-1" />
            <span>From a date<span className="block text-xs text-muted-foreground">{empty ? 'What the ledgers held the day before comes in as an opening line per ledger, with accumulated depreciation from the depreciation ledger.' : 'Only the assets bought in the period are added to the register.'}</span></span></label>
          <div className="mt-2 flex flex-wrap items-center gap-2 pl-6 text-xs">
            {mode === 'date' && <><span>From</span><Input type="date" value={from} onChange={(e) => setFrom(e.target.value)} className="h-8 w-40 text-xs" /></>}
            <span>To</span><Input type="date" value={to} onChange={(e) => setTo(e.target.value)} className="h-8 w-40 text-xs" />
          </div>
        </div>
        <div>
          <p className="mb-1 font-medium">Method of depreciation</p>
          <Select value={method} onChange={(e) => setMethod(e.target.value as FaSettings['book_method'])}>
            {Object.entries(METHOD).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
        </div>
        <p className="text-xs text-muted-foreground">Only the cost comes from Zoho: additions from bills, expenses and journals, and credits to an asset ledger for you to match to the asset sold. Depreciation and WDV are worked out for every year, and the WDV is then set against Zoho's trial balance at each year end.</p>
      </div>
    </Modal>
  )
}

// ---- the pop-up after reading Zoho or a sheet ---------------------------------------------------------------
function PendingModal({ f, p, onDone }: { f: Far; p: Pending; onDone: (kept?: boolean) => void }) {
  const [rows, setRows] = useState(p.rows.map((r) => ({ ...r, dispose_of: null as number | null, sale_value: '' })))
  const [err, setErr] = useState('')
  const set = (k: number, patch: Partial<(typeof rows)[number]>) => setRows((rs) => rs.map((r) => (r.key === k ? { ...r, ...patch } : r)))
  const existing = [...f.rows.map((r) => ({ id: r.id, label: `${r.asset_no} ${r.name}` })), ...f.outside_year.map((r) => ({ id: r.id, label: `${r.asset_no} ${r.name}` }))]
  const kept = rows.filter((r) => r.keep && r.kind === 'asset').length
  const inRegister = Object.values(f.sources ?? {}).reduce((s, x) => s + x, 0)
  const replaces = p.source === 'upload' && inRegister > 0
  const [sure, setSure] = useState(false)
  const keep = async () => {
    setErr('')
    if (replaces && !sure) { setSure(true); return }
    try {
      await api(`/api/fa-imports/${p.id}/keep`, { body: { rows: rows.map((r) => ({ key: r.key, keep: r.kind === 'credit' ? !!r.dispose_of : r.keep, cls: r.cls, name: r.name,
        put_to_use: r.put_to_use || null, dispose_of: r.dispose_of, sale_value: r.sale_value || null })) } })
      onDone(true)
    } catch (e: any) { setErr(e.message) }
  }
  const discard = async () => { try { await api(`/api/fa-imports/${p.id}`, { method: 'DELETE' }); onDone() } catch (e: any) { setErr(e.message) } }
  return (
    <Modal wide title={`Check the assets read from ${p.source === 'zoho' ? 'Zoho' : p.filename ?? 'the sheet'}`} onClose={discard} actions={<>
      <Button variant="outline" onClick={discard}>Discard</Button>
      <Button onClick={keep} disabled={!f.can_prepare} variant={sure ? 'danger' : undefined}>{sure ? `Yes, replace the ${inRegister} with these ${kept}` : `Keep ${kept} asset${kept === 1 ? '' : 's'}`}</Button></>}>
      {replaces && <p className={cn('mb-2 flex items-start gap-2 rounded-md px-2 py-1.5 text-sm', sure ? 'bg-danger/10 text-danger' : 'bg-muted')}><AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
        Keeping this sheet replaces the whole register: the {inRegister} asset{inRegister === 1 ? '' : 's'} in it now (from Zoho, earlier sheets or added by hand) are taken out, with any figures kept on them.{sure ? ' Press the button again to go ahead.' : ''}</p>}
      {p.issues.map((t, i) => <p key={i} className="mb-1 flex items-start gap-2 text-xs"><AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[oklch(0.6_0.14_75)]" />{t}</p>)}
      <p className="mb-2 text-xs text-muted-foreground">Nothing is in the register until you keep it. Untick what isn't a fixed asset, fix the class or the date it was put to use, and for credits to an asset ledger pick the asset that was sold.</p>
      {err && <p className="mb-2 text-sm text-danger">{err}</p>}
      <table className="w-full text-xs">
        <thead className="bg-muted/60 text-left"><tr><th className="px-2 py-1.5">Keep</th><th className="px-2 py-1.5">Description</th><th className="px-2 py-1.5">Class</th>
          <th className="px-2 py-1.5">Vendor / bill</th><th className="px-2 py-1.5">Bill date</th><th className="px-2 py-1.5">Put to use</th><th className="px-2 py-1.5 text-right">Cost</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key} className={cn('border-t border-border align-top', r.problems.length > 0 && 'bg-danger/5')}>
              <td className="px-2 py-1.5">{r.kind === 'asset' && <input type="checkbox" checked={r.keep} disabled={r.duplicate || (p.source === 'upload' && r.problems.length > 0)} onChange={(e) => set(r.key, { keep: e.target.checked })} />}</td>
              <td className="px-2 py-1.5">
                {r.kind === 'asset' ? <Input value={r.name ?? ''} onChange={(e) => set(r.key, { name: e.target.value })} className="h-7 text-xs" /> : <span className="font-medium">Credit: {r.name}</span>}
                {r.problems.map((t, i) => <div key={i} className="text-danger">{t}</div>)}
                {r.overlap && <div className="text-[oklch(0.55_0.14_75)]">Looks like {r.overlap.asset_no} {r.overlap.name}, already in the register ({r.overlap.source === 'zoho' ? 'from Zoho' : r.overlap.source === 'upload' ? 'from a sheet' : 'added by hand'}).</div>}
                {r.note && <div className="text-muted-foreground">{r.note}</div>}
                {r.kind === 'credit' && (
                  <div className="mt-1 flex flex-wrap gap-2">
                    <Select value={r.dispose_of ?? ''} onChange={(e) => set(r.key, { dispose_of: e.target.value ? Number(e.target.value) : null })} className="h-7 text-xs">
                      <option value="">Not a sale (leave it)</option>
                      {existing.map((a) => <option key={a.id} value={a.id}>Sold / discarded: {a.label}</option>)}
                    </Select>
                    {r.dispose_of && <Input placeholder="Sale value" value={r.sale_value} onChange={(e) => set(r.key, { sale_value: e.target.value })} className="h-7 w-32 text-xs" />}
                  </div>
                )}
              </td>
              <td className="px-2 py-1.5">{r.kind === 'asset' && <Select value={r.cls ?? ''} onChange={(e) => set(r.key, { cls: e.target.value })} className="h-7 text-xs">
                <option value="">Pick…</option>{f.classes_list.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select>}</td>
              <td className="px-2 py-1.5">{r.vendor}{r.bill_no ? ` · ${r.bill_no}` : ''}</td>
              <td className="px-2 py-1.5 whitespace-nowrap">{fmtDate(r.bill_date)}</td>
              <td className="px-2 py-1.5">{r.kind === 'asset' && <Input type="date" value={r.put_to_use ?? ''} onChange={(e) => set(r.key, { put_to_use: e.target.value })} className="h-7 text-xs" />}</td>
              <td className="px-2 py-1.5 text-right tabular-nums">{n(r.cost)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </Modal>
  )
}

// ---- one asset ------------------------------------------------------------------------------------------------------
function AssetModal({ f, base, q, a, onClose, onDone }: { f: Far; base: string; q: string; a: AssetRow | null; onClose: () => void; onDone: () => void }) {
  const [v, setV] = useState({
    name: a?.name ?? '', cls: a?.cls ?? '', it_block: a?.it_block_own ?? '', vendor: a?.vendor ?? '', bill_no: a?.bill_no ?? '',
    bill_date: a?.bill_date ?? '', put_to_use: a?.put_to_use ?? '', cost: a?.cost ?? '', units: a?.units ?? '', opening_as_at: a?.opening?.as_at ?? '',
    opening_acc_dep: a?.opening?.acc_dep ?? '', life: a?.life_own ?? '', residual: a?.residual_own ?? '', rate: a?.rate_own ?? '',
    disposal_date: a?.disposal_date ?? '', sale_value: a?.sale_value ?? '', note: a?.note ?? '' })
  const [err, setErr] = useState('')
  const [del, setDel] = useState(false)
  const put = (k: keyof typeof v) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setV({ ...v, [k]: e.target.value })
  const body = Object.fromEntries(Object.entries(v).map(([k, x]) => [k, x === '' ? null : x]))
  const save = async () => {
    setErr('')
    try {
      if (a) await api(`/api/fa-assets/${a.id}`, { method: 'PUT', body })
      else await api(`${base}/assets?${q}`, { body })
      onDone()
    } catch (e: any) { setErr(e.message) }
  }
  const back = async () => { try { await api(`/api/fa-assets/${a!.id}/books/${f.scope.period_to}`, { method: 'DELETE' }); onDone() } catch (e: any) { setErr(e.message) } }
  const remove = async () => { try { await api(`/api/fa-assets/${a!.id}`, { method: 'DELETE' }); onDone() } catch (e: any) { setErr(e.message) } }
  const F = ({ k, label, type = 'text', hint }: { k: keyof typeof v; label: string; type?: string; hint?: string }) => (
    <div><Label hint={hint}>{label}</Label><Input type={type} value={v[k] ?? ''} onChange={put(k)} /></div>)
  return (
    <Modal title={a ? `${a.asset_no}: ${a.name}` : 'Add an asset'} onClose={onClose} actions={<>
      {a && !del && <Button variant="danger" size="icon" aria-label="Delete" title="Delete this asset" onClick={() => setDel(true)}><Trash2 className="h-4 w-4" /></Button>}
      {a && del && <Button variant="danger" onClick={remove}>Yes, delete it</Button>}
      {a?.as_per_books && <Button variant="outline" onClick={back}>Use the register's own figure</Button>}
      <Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={save}>Save</Button></>}>
      {err && <p className="mb-2 text-sm text-danger">{err}</p>}
      <div className="grid grid-cols-2 gap-3">
        <div className="col-span-2">{F({ k: 'name', label: 'Description' })}</div>
        <div><Label>Asset class</Label><Select value={v.cls} onChange={put('cls')}><option value="">Pick…</option>{f.classes_list.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select></div>
        <div><Label hint="Blank: the class's usual block">Income Tax block</Label><Select value={v.it_block} onChange={put('it_block')}><option value="">Usual for the class</option>{f.blocks_list.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select></div>
        {F({ k: 'vendor', label: 'Vendor' })}{F({ k: 'bill_no', label: 'Bill no' })}
        {F({ k: 'bill_date', label: 'Bill date', type: 'date' })}{F({ k: 'put_to_use', label: 'Put to use on', type: 'date', hint: 'Depreciation runs from this date' })}
        {F({ k: 'cost', label: 'Total cost' })}{F({ k: 'units', label: 'Units', hint: 'Quantity, if more than one' })}
        {F({ k: 'opening_acc_dep', label: 'Accumulated depreciation brought in', hint: 'Blank: worked out from the dates' })}{F({ k: 'opening_as_at', label: '…worked out to', type: 'date' })}
        {F({ k: 'life', label: 'Useful life (years)', hint: 'Only if different from the class' })}{F({ k: 'residual', label: 'Residual value %' })}
        {F({ k: 'rate', label: 'Rate %', hint: 'Instead of a life' })}<div />
        {F({ k: 'disposal_date', label: 'Sold / discarded on', type: 'date' })}{F({ k: 'sale_value', label: 'Sale value' })}
        <div className="col-span-2">{F({ k: 'note', label: 'Notes' })}</div>
      </div>
    </Modal>
  )
}

// ---- method, rates from a date, Income Tax opening WDV ---------------------------------------------------------
function RatesModal({ f, clientId, onClose, onDone }: { f: Far; clientId: number; onClose: () => void; onDone: () => void }) {
  const [method, setMethod] = useState(f.settings.book_method)
  const [book, setBook] = useState(f.settings.book_rates.map((r) => ({ ...r, life: r.life ?? '', residual: r.residual ?? '', rate: r.rate ?? '' })))
  const [it, setIt] = useState(f.settings.it_rates)
  const [opFrom, setOpFrom] = useState(f.settings.it_opening?.from ?? '')
  const [opWdv, setOpWdv] = useState<Record<string, string>>(f.settings.it_opening?.wdv ?? {})
  const [err, setErr] = useState('')
  const cls = Object.fromEntries(f.classes_list.map((c) => [c.value, c.label]))
  const blk = Object.fromEntries(f.blocks_list.map((c) => [c.value, c.label]))
  const save = async () => {
    setErr('')
    try {
      await api(`/api/clients/${clientId}/fa-settings`, { method: 'PUT', body: { book_method: method,
        book_rates: book.map((r) => ({ cls: r.cls, from: r.from, life: r.life || null, residual: r.residual || null, rate: r.rate || null })),
        it_rates: it.map((r) => ({ block: r.block, from: r.from, rate: r.rate })),
        it_opening: opFrom ? { from: opFrom, wdv: opWdv } : null } })
      onDone()
    } catch (e: any) { setErr(e.message) }
  }
  const defaultsBook = f.rates.book.filter((r) => !r.own)
  const defaultsIt = f.rates.it.filter((r) => !r.own)
  return (
    <Modal wide title="Depreciation method and rates" onClose={onClose} actions={<><Button variant="outline" onClick={onClose}>Cancel</Button><Button onClick={save} disabled={!f.can_prepare}>Save</Button></>}>
      {err && <p className="mb-2 text-sm text-danger">{err}</p>}
      <div className="mb-4 flex items-center gap-3"><Label>Prepare the register on</Label>
        <Select value={method} onChange={(e) => setMethod(e.target.value as 'slm' | 'wdv' | 'it')} className="w-96">
          {Object.entries(METHOD).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></div>
      {method === 'it' && <p className="mb-3 text-xs text-muted-foreground">Each asset is written down at its Income Tax block's rate for the year: half the rate in the year it is put to use if used for less than 180 days, nothing in the year of sale. The useful lives below are then not used.</p>}
      <p className="mb-2 text-xs text-muted-foreground">Each rate applies from the date you give, so a change in law or in the estimate of useful life affects that year onwards only. Your rows win over the defaults from the same date.</p>
      <div className="grid gap-6 lg:grid-cols-2">
        <div>
          <h3 className="mb-1 font-semibold">Useful life (Schedule II)</h3>
          <table className="w-full text-xs"><thead className="text-left text-muted-foreground"><tr><th>Class</th><th>From</th><th>Life</th><th>Residual %</th><th>Rate %</th><th /></tr></thead>
            <tbody>
              {defaultsBook.map((r, i) => <tr key={`d${i}`} className="text-muted-foreground"><td>{cls[r.cls]}</td><td>{r.from.startsWith('1900') ? 'always' : fmtDate(r.from)}</td><td>{r.life ?? 'not depreciated'}</td><td>{r.residual}</td><td>{r.rate ?? ''}</td><td>default</td></tr>)}
              {book.map((r, i) => (
                <tr key={i}>
                  <td><Select value={r.cls} onChange={(e) => setBook(book.map((x, j) => (j === i ? { ...x, cls: e.target.value } : x)))} className="h-7 text-xs">{f.classes_list.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select></td>
                  <td><Input type="date" value={r.from} onChange={(e) => setBook(book.map((x, j) => (j === i ? { ...x, from: e.target.value } : x)))} className="h-7 text-xs" /></td>
                  {(['life', 'residual', 'rate'] as const).map((k) => <td key={k}><Input value={r[k] ?? ''} onChange={(e) => setBook(book.map((x, j) => (j === i ? { ...x, [k]: e.target.value } : x)))} className="h-7 w-16 text-xs" /></td>)}
                  <td><button aria-label="Remove" className="cursor-pointer text-muted-foreground" onClick={() => setBook(book.filter((_, j) => j !== i))}><Trash2 className="h-3.5 w-3.5" /></button></td>
                </tr>
              ))}
            </tbody></table>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => setBook([...book, { cls: 'ppe_computers', from: f.scope.period_from, life: '', residual: '5', rate: '', own: true }])}><Plus className="h-3.5 w-3.5" /> Add a rate</Button>
        </div>
        <div>
          <h3 className="mb-1 font-semibold">Income Tax rates (by block)</h3>
          <table className="w-full text-xs"><thead className="text-left text-muted-foreground"><tr><th>Block</th><th>From</th><th>Rate %</th><th /></tr></thead>
            <tbody>
              {defaultsIt.map((r, i) => <tr key={`d${i}`} className="text-muted-foreground"><td>{blk[r.block]}</td><td>{r.from.startsWith('1900') ? 'always' : fmtDate(r.from)}</td><td>{r.rate}</td><td>default</td></tr>)}
              {it.map((r, i) => (
                <tr key={i}>
                  <td><Select value={r.block} onChange={(e) => setIt(it.map((x, j) => (j === i ? { ...x, block: e.target.value } : x)))} className="h-7 text-xs">{f.blocks_list.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</Select></td>
                  <td><Input type="date" value={r.from} onChange={(e) => setIt(it.map((x, j) => (j === i ? { ...x, from: e.target.value } : x)))} className="h-7 text-xs" /></td>
                  <td><Input value={r.rate} onChange={(e) => setIt(it.map((x, j) => (j === i ? { ...x, rate: e.target.value } : x)))} className="h-7 w-16 text-xs" /></td>
                  <td><button aria-label="Remove" className="cursor-pointer text-muted-foreground" onClick={() => setIt(it.filter((_, j) => j !== i))}><Trash2 className="h-3.5 w-3.5" /></button></td>
                </tr>
              ))}
            </tbody></table>
          <Button size="sm" variant="outline" className="mt-2" onClick={() => setIt([...it, { block: 'computers', from: f.scope.period_from, rate: '', own: true }])}><Plus className="h-3.5 w-3.5" /> Add a rate</Button>
          <h3 className="mb-1 mt-5 font-semibold">Income Tax opening WDV</h3>
          <p className="mb-2 text-xs text-muted-foreground">Last year's closing WDV per block, from the tax computation. The blocks are rolled forward from this year.</p>
          <div className="mb-2 flex items-center gap-2"><Label>For the year starting</Label><Input type="date" value={opFrom} onChange={(e) => setOpFrom(e.target.value)} className="h-7 w-40 text-xs" /></div>
          {opFrom && f.blocks_list.filter((b) => b.value !== 'none').map((b) => (
            <div key={b.value} className="mb-1 flex items-center gap-2"><span className="w-72 text-xs">{b.label}</span>
              <Input value={opWdv[b.value] ?? ''} onChange={(e) => setOpWdv({ ...opWdv, [b.value]: e.target.value })} className="h-7 w-36 text-xs" /></div>
          ))}
        </div>
      </div>
    </Modal>
  )
}

// ---- which ledger is which class (kept with the company's ledger mapping) ----------------------------------------
function AssetLedgers({ f, edit, base, q, onDone }: { f: Far; edit: boolean; base: string; q: string; onDone: () => void }) {
  const unset = f.ledgers.filter((l) => !l.sub)
  const [open, setOpen] = useState(false)
  const [pick, setPick] = useState<Record<string, string>>({})
  const [err, setErr] = useState('')
  const label = Object.fromEntries(f.book_subs.map((o) => [o.value, o.label]))
  const save = async (items: { key: string; sub: string | null }[]) => {
    setErr('')
    try { await api(`${base}/ledgers?${q}`, { method: 'PUT', body: { items } }); setPick({}); onDone() } catch (e: any) { setErr(e.message) }
  }
  const sugg = unset.filter((l) => l.suggestion)
  return (
    <Card>
      <CardHeader className="flex flex-row items-center justify-between gap-2">
        <CardTitle className="text-sm">Asset ledgers {unset.length > 0 && <Badge tone="medium" className="ml-1">{unset.length} not set</Badge>}</CardTitle>
        <Button size="sm" variant="outline" onClick={() => setOpen(!open)}>{open ? 'Hide' : 'Show'}</Button>
      </CardHeader>
      {open && <CardContent className="space-y-2">
        <p className="text-xs text-muted-foreground">Which ledger holds which class of asset, accumulated depreciation and the depreciation charge. Assets are read from Zoho from these ledgers, and the register is compared with them. The same choice is used in Financial statements.</p>
        {err && <p className="text-sm text-danger">{err}</p>}
        {edit && sugg.length > 0 && <Button size="sm" onClick={() => save(sugg.map((l) => ({ key: l.key, sub: l.suggestion!.sub })))}>Accept {sugg.length} suggestion{sugg.length > 1 ? 's' : ''}</Button>}
        <table className="w-full text-xs">
          <thead className="text-left text-muted-foreground"><tr><th className="py-1">Ledger</th><th>Zoho type</th><th className="text-right">Balance</th><th className="pl-3">Is</th></tr></thead>
          <tbody>
            {f.ledgers.map((l) => (
              <tr key={l.key} className="border-t border-border">
                <td className="py-1">{l.name}</td><td>{l.type}</td><td className="text-right tabular-nums">{l.cur != null ? n(l.cur) : ''}</td>
                <td className="pl-3">{edit ? (
                  <Select value={pick[l.key] ?? l.sub ?? ''} onChange={(e) => { setPick({ ...pick, [l.key]: e.target.value }); save([{ key: l.key, sub: e.target.value || null }]) }} className="h-7 text-xs">
                    <option value="">{l.suggestion ? `Not set (suggested: ${label[l.suggestion.sub]})` : 'Not an asset ledger'}</option>
                    {f.book_subs.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
                  </Select>) : (l.sub ? label[l.sub] : '–')}</td>
              </tr>
            ))}
            {!f.ledgers.length && <tr><td colSpan={4} className="py-3 text-center text-muted-foreground">No fixed asset ledgers in the Chart of Accounts. Sync it from Zoho (Connect › Zoho).</td></tr>}
          </tbody>
        </table>
      </CardContent>}
    </Card>
  )
}

// ---- the module page: company from the top bar, then the year -------------------------------------------------------
function years(): { from: string; to: string; label: string }[] {
  const now = new Date()
  const start = now.getMonth() >= 3 ? now.getFullYear() : now.getFullYear() - 1
  return Array.from({ length: 10 }, (_, i) => {
    const y = start - i
    return { from: `${y}-04-01`, to: `${y + 1}-03-31`, label: `FY ${y}-${String(y + 1).slice(2)}` }
  })
}

export function FixedAssetsPage() {
  const { client, org, can } = useAuth()
  const ys = years()
  const [yi, setYi] = useState(1)  // the last completed year
  if (!client || !org) return <p className="text-sm text-muted-foreground">Pick a client in the top bar.</p>
  if (!can('fixed_assets:view')) return <p className="text-sm text-muted-foreground">You do not have Fixed assets access for {client.name}. Ask a firm admin.</p>
  const y = ys[yi]
  return (
    <div className="mx-auto max-w-7xl space-y-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">Fixed assets</h1>
          <p className="text-sm text-muted-foreground">Fixed asset register of {companyLine(client, org)}: depreciation under the Companies Act and the Income Tax Act.</p>
        </div>
        <div className="w-44"><Label>Year</Label>
          <Select value={yi} onChange={(e) => setYi(Number(e.target.value))}>{ys.map((x, i) => <option key={x.from} value={i}>{x.label}</option>)}</Select></div>
      </div>
      <FixedAssetsTab key={`${org.id}-${y.from}`} oid={org.id} from={y.from} to={y.to} clientId={client.id} />
    </div>
  )
}
