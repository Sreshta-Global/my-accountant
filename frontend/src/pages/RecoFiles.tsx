import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { AlertTriangle, Check, FileUp, Lock, Plus, Trash2, Unlock, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import type { DepositAccountT, DetectT, FilesLockT, ProfileT, SessionT } from '@/lib/types'
import { cn, fmtDate, money } from '@/lib/utils'

type FileRef = { upload_id: number; profile_id: number; file: string | null }
type StmtEdit = FileRef & { id: number | null; modes: string[] | null; deposit_account_id: number | null }
type FilesT = { name: string; input_type: 'A' | 'B'; left: FileRef; zoho: FileRef | null; statements: (StmtEdit & { id: number })[]; lock: FilesLockT }
type Kind = 'billing' | 'statement' | 'zoho'

export function LockBadge({ lock }: { lock: FilesLockT | undefined }) {
  if (!lock?.locked) return null
  return <Badge tone="medium" className="gap-1" title={lock.reason ?? undefined}><Lock className="h-3 w-3" /> Files locked</Badge>
}

/** Offered after the Zoho upload sheet is downloaded: that sheet may already be in Zoho or Tally. */
export function LockOffer({ s, onDone }: { s: SessionT; onDone: () => void }) {
  const { can } = useAuth()
  const lock = useMutation({ mutationFn: () => api(`/api/reco-sessions/${s.id}/lock-files`, { method: 'POST' }), onSuccess: onDone })
  const [later, setLater] = useState(false)
  if (later || s.files_lock?.locked || !s.files_lock?.exports || !can('reco:approve')) return null
  return (
    <div className="flex flex-wrap items-center gap-2 rounded-md border border-warning/40 bg-warning/10 px-3 py-2 text-sm">
      <AlertTriangle className="h-4 w-4 shrink-0" />
      <span className="flex-1">The Zoho upload sheet has been downloaded. If it is already imported into Zoho or Tally, lock the files so nobody replaces or deletes them.</span>
      <Button size="sm" variant="ghost" onClick={() => setLater(true)}>Not now</Button>
      <Button size="sm" disabled={lock.isPending} onClick={() => lock.mutate()}><Lock className="h-3.5 w-3.5" /> Lock the files</Button>
    </div>
  )
}

export function FilesPanel({ s, onClose, onSaved }: { s: SessionT; onClose: () => void; onSaved: () => void }) {
  const { client, can, me } = useAuth()
  const qc = useQueryClient()
  const nav = useNavigate()
  const { data: fx } = useQuery<FilesT>({ queryKey: ['reco-files', s.id], queryFn: () => api(`/api/reco-sessions/${s.id}/files`) })
  const { data: profiles = [] } = useQuery<ProfileT[]>({ queryKey: ['profiles', s.client_id], queryFn: () => api(`/api/profiles?client_id=${s.client_id}`) })
  const { data: accounts = [] } = useQuery<DepositAccountT[]>({ queryKey: ['deposit', s.org_id], queryFn: () => api(`/api/admin/orgs/${s.org_id}/deposit-accounts`) })
  const [draft, setDraft] = useState<{ left: FileRef; zoho: FileRef | null; statements: StmtEdit[] } | null>(null)
  const [busy, setBusy] = useState('')
  const [msg, setMsg] = useState('')
  const [check, setCheck] = useState<{ kept: number; dropped: number; dropped_exported: number[] } | null>(null)
  const [confirmDelete, setConfirmDelete] = useState(false)
  if (!fx) return <Card><CardContent className="p-4 text-sm text-muted-foreground">Loading…</CardContent></Card>
  const d = draft ?? { left: fx.left, zoho: fx.zoho, statements: fx.statements }
  const set = (x: typeof d) => { setDraft(x); setCheck(null) }
  const lock = fx.lock
  const editable = !lock.locked && can('reco:prepare') && s.status !== 'running'
  const active = accounts.filter((a) => a.is_active)
  const isAdmin = me?.user.role !== 'member'

  const byKind = (k: Kind) => {
    const kind = k === 'billing' ? 'ledger' : k === 'statement' ? 'statement' : 'zoho_invoices'
    return profiles.filter((p) => p.kind === kind && (k !== 'billing' || (fx.input_type === 'A') === !!p.config.amount_columns))
  }
  const billingProfile = profiles.find((p) => p.id === d.left.profile_id)
  const modesAll: string[] = [...new Set(Object.values<string>(billingProfile?.config.amount_columns ?? {}))]

  async function pick(k: Kind, f: File): Promise<{ ref: FileRef; det: DetectT } | null> {
    if (!client) return null
    setBusy(`Reading ${f.name}…`)
    setMsg('')
    try {
      const form = new FormData()
      form.append('files', f)
      const [u] = await api<{ id: number; filename: string }[]>(`/api/clients/${s.client_id}/uploads`, { form })
      const det = await api<DetectT>(`/api/clients/${s.client_id}/uploads/${u.id}/detect`, { method: 'POST' })
      const fit = det.fits.find((x) => byKind(k).some((p) => p.id === x.profile_id))
      if (!fit) { setMsg(`${f.name}: no saved layout of this kind reads it.`); return null }
      return { ref: { upload_id: u.id, profile_id: fit.profile_id, file: u.filename }, det }
    } catch (e: any) {
      setMsg(e.message)
      return null
    } finally {
      setBusy('')
    }
  }

  const body = () => ({
    left_upload_id: d.left.upload_id, left_profile_id: d.left.profile_id,
    zoho_upload_id: d.zoho?.upload_id ?? null, zoho_profile_id: d.zoho?.profile_id ?? null,
    statements: d.statements.map((x) => ({ id: x.id, upload_id: x.upload_id, profile_id: x.profile_id, modes: x.modes, deposit_account_id: x.deposit_account_id })),
  })
  const missing = d.statements.some((x) => !x.deposit_account_id) ? 'Choose a Deposit To for every statement'
    : !d.statements.length ? 'Keep at least one statement' : fx.input_type === 'A' && d.statements.some((x) => x.modes && !x.modes.length) ? 'Choose each statement’s payment mode' : ''

  async function runCheck() {
    setBusy('Checking…'); setMsg('')
    try { setCheck(await api(`/api/reco-sessions/${s.id}/files/check`, { body: body() })) } catch (e: any) { setMsg(e.message) } finally { setBusy('') }
  }
  async function save() {
    setBusy('Saving…'); setMsg('')
    try {
      await api(`/api/reco-sessions/${s.id}/files`, { method: 'PUT', body: body() })
      setDraft(null); setCheck(null)
      qc.invalidateQueries({ queryKey: ['reco-files', s.id] })
      onSaved()
    } catch (e: any) { setMsg(e.message) } finally { setBusy('') }
  }
  async function del() {
    setBusy('Deleting…')
    try { await api(`/api/reco-sessions/${s.id}`, { method: 'DELETE' }); qc.invalidateQueries({ queryKey: ['reco-sessions'] }); nav('/reco') } catch (e: any) { setMsg(e.message); setBusy('') }
  }
  async function toggleLock(on: boolean) {
    setBusy(on ? 'Locking…' : 'Unlocking…'); setMsg('')
    try { await api(`/api/reco-sessions/${s.id}/${on ? 'lock-files' : 'unlock-files'}`, { method: 'POST' }); qc.invalidateQueries({ queryKey: ['reco-files', s.id] }); onSaved() }
    catch (e: any) { setMsg(e.message) } finally { setBusy('') }
  }

  return (
    <Card>
      <CardHeader className="flex-wrap">
        <div>
          <CardTitle>Files</CardTitle>
          <p className="mt-0.5 text-xs text-muted-foreground">
            {lock.locked ? `${lock.reason}. The files can no longer be replaced or deleted.`
              : 'Replace a file with a corrected one, add or remove a statement, or change its modes or Deposit To. Matching runs again; matches you accepted stay accepted while their lines are still in the files.'}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          {lock.locked ? (
            !lock.posted && isAdmin && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => toggleLock(false)}><Unlock className="h-3.5 w-3.5" /> Unlock</Button>
          ) : (
            can('reco:approve') && <Button size="sm" variant="outline" disabled={!!busy} onClick={() => toggleLock(true)}><Lock className="h-3.5 w-3.5" /> Lock files</Button>
          )}
          <Button size="sm" variant="ghost" onClick={onClose}>Close</Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-muted-foreground">
            <tr><th className="py-1.5 font-medium">What</th><th className="py-1.5 font-medium">File</th><th className="py-1.5 font-medium">Modes and Deposit To</th><th /></tr>
          </thead>
          <tbody>
            <tr className="border-t border-border align-top">
              <td className="py-2 pr-3 text-xs text-muted-foreground">{fx.input_type === 'A' ? 'Billing sheet' : 'Zoho open invoices'}</td>
              <td className="py-2 pr-3"><FileCell f={d.left} changed={d.left.upload_id !== fx.left.upload_id} /></td>
              <td />
              <td className="py-2 text-right">{editable && <Pick label="Replace" onFile={async (f) => { const r = await pick('billing', f); if (r) set({ ...d, left: r.ref }) }} />}</td>
            </tr>
            {fx.input_type === 'A' && (
              <tr className="border-t border-border align-top">
                <td className="py-2 pr-3 text-xs text-muted-foreground">Zoho invoice export</td>
                <td className="py-2 pr-3">{d.zoho ? <FileCell f={d.zoho} changed={d.zoho.upload_id !== fx.zoho?.upload_id} /> : <span className="text-xs text-muted-foreground">none</span>}</td>
                <td />
                <td className="space-x-1 py-2 text-right">
                  {editable && <Pick label={d.zoho ? 'Replace' : 'Add'} onFile={async (f) => { const r = await pick('zoho', f); if (r) set({ ...d, zoho: r.ref }) }} />}
                  {editable && d.zoho && <Button size="sm" variant="ghost" title="Remove" onClick={() => set({ ...d, zoho: null })}><Trash2 className="h-3.5 w-3.5" /></Button>}
                </td>
              </tr>
            )}
            {d.statements.map((st, k) => {
              const orig = fx.statements.find((x) => x.id === st.id)
              const mine = st.modes ?? []
              const upd = (p: Partial<StmtEdit>) => set({ ...d, statements: d.statements.map((x, j) => (j === k ? { ...x, ...p } : x)) })
              return (
                <tr key={st.id ?? `new${k}`} className="border-t border-border align-top">
                  <td className="py-2 pr-3 text-xs text-muted-foreground">Statement {k + 1}{st.id === null && <Badge tone="info" className="ml-1">new</Badge>}</td>
                  <td className="py-2 pr-3"><FileCell f={st} changed={!!orig && orig.upload_id !== st.upload_id} /></td>
                  <td className="py-2 pr-3">
                    <div className="space-y-1.5">
                      {fx.input_type === 'A' && (
                        <div className="flex flex-wrap gap-1.5">
                          {modesAll.map((m) => (
                            <label key={m} className={cn('flex items-center rounded-full border px-2 py-0.5 text-xs', editable && 'cursor-pointer', mine.includes(m) ? 'border-primary bg-primary/10 text-primary' : 'border-border text-muted-foreground')}>
                              <input type="checkbox" className="sr-only" disabled={!editable} checked={mine.includes(m)} onChange={(e) => upd({ modes: e.target.checked ? [...mine, m] : mine.filter((x) => x !== m) })} />
                              {m}
                            </label>
                          ))}
                        </div>
                      )}
                      <Select className={cn('h-8 w-64 text-xs', !st.deposit_account_id && 'border-danger')} disabled={!editable} value={st.deposit_account_id ?? ''} onChange={(e) => upd({ deposit_account_id: Number(e.target.value) })}>
                        <option value="" disabled>Deposit To…</option>
                        {active.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                      </Select>
                    </div>
                  </td>
                  <td className="space-x-1 whitespace-nowrap py-2 text-right">
                    {editable && <Pick label="Replace" onFile={async (f) => { const r = await pick('statement', f); if (r) upd({ upload_id: r.ref.upload_id, profile_id: r.ref.profile_id, file: r.ref.file }) }} />}
                    {editable && d.statements.length > 1 && <Button size="sm" variant="ghost" title="Remove this statement" onClick={() => set({ ...d, statements: d.statements.filter((_, j) => j !== k) })}><Trash2 className="h-3.5 w-3.5" /></Button>}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {editable && (
          <Pick label="Add a statement" icon={<Plus className="h-3.5 w-3.5" />} onFile={async (f) => {
            const r = await pick('statement', f)
            if (r) set({ ...d, statements: [...d.statements, { ...r.ref, id: null, deposit_account_id: r.det.deposit_account_id, modes: fx.input_type === 'A' ? (r.det.modes.filter((m) => modesAll.includes(m)).length ? r.det.modes.filter((m) => modesAll.includes(m)) : []) : null }] })
          }} />
        )}
        {busy && <p className="text-xs text-muted-foreground">{busy}</p>}
        {msg && <p className="text-sm text-danger">{msg}</p>}
        {check && (
          <div className={cn('rounded-md border px-3 py-2 text-sm', check.dropped ? 'border-warning/40 bg-warning/10' : 'border-border bg-muted/40')}>
            {check.kept} accepted match{check.kept === 1 ? '' : 'es'} stay accepted.
            {check.dropped > 0 && ` ${check.dropped} lose a line that is no longer in the files and go back to unmatched.`}
            {check.dropped_exported.length > 0 && <div className="mt-1 text-danger">{check.dropped_exported.length} of those are on a downloaded Zoho sheet, so this can't be saved. Keep those lines in the files.</div>}
          </div>
        )}
        {editable && (
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-border pt-3">
            {confirmDelete ? (
              <div className="flex flex-wrap items-center gap-2 text-sm">
                <span>Delete this reconciliation and all its matches?{lock.exports ? ' A Zoho sheet was downloaded from it.' : ''} The uploaded files stay in the client's uploads.</span>
                <Button size="sm" variant="outline" onClick={() => setConfirmDelete(false)}>Cancel</Button>
                <Button size="sm" variant="danger" disabled={!!busy} onClick={del}><Trash2 className="h-3.5 w-3.5" /> Yes, delete</Button>
              </div>
            ) : can('reco:approve') ? (
              <Button size="sm" variant="ghost" className="text-danger" onClick={() => setConfirmDelete(true)}><Trash2 className="h-3.5 w-3.5" /> Delete reconciliation</Button>
            ) : <span />}
            {draft && (
              <div className="flex gap-2">
                <Button size="sm" variant="outline" onClick={() => { setDraft(null); setCheck(null) }}>Discard changes</Button>
                {!check ? (
                  <Button size="sm" disabled={!!busy || !!missing} title={missing} onClick={runCheck}>Review changes</Button>
                ) : (
                  <Button size="sm" disabled={!!busy || check.dropped_exported.length > 0} onClick={save}><Check className="h-3.5 w-3.5" /> Save and match again</Button>
                )}
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}

function FileCell({ f, changed }: { f: FileRef; changed: boolean }) {
  return <span className="text-sm">{f.file}{changed && <Badge tone="info" className="ml-1">replaced</Badge>}</span>
}

function Pick({ label, onFile, icon }: { label: string; onFile: (f: File) => void; icon?: React.ReactNode }) {
  const ref = useRef<HTMLInputElement>(null)
  return (
    <>
      <Button size="sm" variant="outline" onClick={() => ref.current?.click()}>{icon ?? <FileUp className="h-3.5 w-3.5" />} {label}</Button>
      <input ref={ref} type="file" accept=".xlsx,.csv" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) onFile(f); e.target.value = '' }} />
    </>
  )
}

type PairT = {
  left_ids: number[]; right_ids: number[]; difference: string; problem: string | null; replaces_proposal: boolean
  left: { id: number; reference: string | null; customer: string | null; mode: string | null; amount: string; date: string | null }[]
  right: { id: number; reference: string | null; counterparty: string | null; amount: string; date: string | null }[]
}

/** Upload the downloaded workbook with "Match to" filled in on the unmatched sheets; accept the pairs it gives. */
export function UploadFilled({ sid, onDone }: { sid: number; onDone: () => void }) {
  const { can } = useAuth()
  const ref = useRef<HTMLInputElement>(null)
  const [res, setRes] = useState<{ pairs: PairT[]; problems: { sheet: string; row: number; message: string }[]; rows: number } | null>(null)
  const [sel, setSel] = useState<Set<number>>(new Set())
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  async function upload(f: File) {
    setBusy(true); setMsg('')
    try {
      const form = new FormData()
      form.append('file', f)
      const r = await api<NonNullable<typeof res>>(`/api/reco-sessions/${sid}/unmatched-upload`, { form })
      setRes(r)
      setSel(new Set(r.pairs.map((p, k) => (p.problem ? -1 : k)).filter((k) => k >= 0)))
      if (!r.rows) setMsg('No "Match to" was filled in on the unmatched sheets.')
    } catch (e: any) { setMsg(e.message) } finally { setBusy(false) }
  }
  async function apply() {
    if (!res) return
    setBusy(true); setMsg('')
    try {
      const r = await api<{ accepted: number; failed: { message: string }[] }>(`/api/reco-sessions/${sid}/unmatched-apply`, {
        body: { pairs: res.pairs.filter((_, k) => sel.has(k)).map((p) => ({ left_ids: p.left_ids, right_ids: p.right_ids })) },
      })
      setMsg(`${r.accepted} pair${r.accepted === 1 ? '' : 's'} accepted.${r.failed.length ? ` ${r.failed.length} could not be: ${r.failed[0].message}` : ''}`)
      setRes(null)
      onDone()
    } catch (e: any) { setMsg(e.message) } finally { setBusy(false) }
  }
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" disabled={busy || !can('reco:prepare')} onClick={() => ref.current?.click()}><Upload className="h-3.5 w-3.5" /> Upload filled-in sheet</Button>
        <input ref={ref} type="file" accept=".xlsx" className="hidden" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload(f); e.target.value = '' }} />
        <span className="text-xs text-muted-foreground">Download the Excel, type the invoice number or UTR in the yellow "Match to" column of the unmatched sheets, and upload it here.</span>
      </div>
      {msg && <p className="text-sm">{msg}</p>}
      {res && (res.pairs.length > 0 || res.problems.length > 0) && (
        <Card>
          <CardHeader className="flex-wrap">
            <CardTitle>From the sheet: {res.pairs.length} pair{res.pairs.length === 1 ? '' : 's'}</CardTitle>
            <div className="flex gap-2">
              <Button size="sm" variant="ghost" onClick={() => setRes(null)}>Cancel</Button>
              {can('reco:approve') && <Button size="sm" variant="success" disabled={busy || !sel.size} onClick={apply}><Check className="h-3.5 w-3.5" /> Accept {sel.size} pair{sel.size === 1 ? '' : 's'}</Button>}
            </div>
          </CardHeader>
          {res.problems.length > 0 && (
            <div className="mx-4 mb-2 rounded-md border border-warning/40 bg-warning/10 p-2 text-xs">
              <div className="mb-1 font-medium">{res.problems.length} row{res.problems.length === 1 ? '' : 's'} could not be used:</div>
              {res.problems.slice(0, 15).map((p, k) => <div key={k}>{p.sheet}, row {p.row}: {p.message}</div>)}
            </div>
          )}
          <div className="max-h-[50vh] overflow-y-auto">
            <table className="w-full text-sm">
              <tbody>
                {res.pairs.map((p, k) => (
                  <tr key={k} className={cn('border-t border-border align-top', sel.has(k) && 'bg-primary/5')}>
                    <td className="w-8 px-3 py-2"><input type="checkbox" disabled={!!p.problem} checked={sel.has(k)} onChange={() => setSel((x) => { const n = new Set(x); if (n.has(k)) n.delete(k); else n.add(k); return n })} /></td>
                    <td className="px-3 py-2">{p.left.map((l) => <div key={l.id}><span className="font-medium tabular-nums">{money(l.amount)}</span> <span className="text-xs">{l.reference} · {l.mode} · {l.customer}</span></div>)}</td>
                    <td className="px-3 py-2">{p.right.map((r) => <div key={r.id}><span className="font-medium tabular-nums">{money(r.amount)}</span> <span className="text-xs text-muted-foreground">{fmtDate(r.date)} · {r.reference} · {r.counterparty}</span></div>)}</td>
                    <td className="px-3 py-2 text-xs">
                      {Number(p.difference) !== 0 && <div className="font-medium text-danger">Difference {money(p.difference)}</div>}
                      {p.replaces_proposal && <div className="text-muted-foreground">replaces a proposal</div>}
                      {p.problem && <div className="text-danger">{p.problem}</div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  )
}
