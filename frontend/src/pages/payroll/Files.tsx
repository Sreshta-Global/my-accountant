import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Check, Download, FileSpreadsheet, FileText } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { TallyPost } from '@/components/TallyPost'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { PostToZoho } from '@/components/Zoho'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { monthName, usePayMonth, usePayroll, type Due, type PayMonth, type PaySettings } from '@/lib/payroll'
import { Empty, Head, MonthPick, PayrollOf, Refused, Said, TH, n } from './shared'

type Line = { role: string; what: string; side: 'Dr' | 'Cr'; amount: number; ledger: string | null; guessed: boolean }
type Entry = { books: 'tally' | 'zoho' | null; org_id: number | null; company: string | null; names: string[]; lines: Line[] }

export const PayFilesPage = () => <PayrollOf><Files /></PayrollOf>

function Files() {
  const { cid, client, prepare } = usePayroll()
  const [month] = usePayMonth()
  const qc = useQueryClient()
  const [said, setSaid] = useState('')
  const { data: m, error } = useQuery<PayMonth>({ queryKey: ['pay-month', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/months/${month}`) })
  const { data: own } = useQuery<PaySettings>({ queryKey: ['pay-settings', cid], queryFn: () => api(`/api/payroll/clients/${cid}/settings`) })
  const fresh = () => qc.invalidateQueries({ predicate: (q) => String(q.queryKey[0]).startsWith('pay-') })
  const file = useMutation({ mutationFn: ([key, name]: [string, string]) => download(`/api/payroll/months/${m!.id}/file/${encodeURIComponent(key)}`, name), onMutate: () => setSaid('') })
  const mark = useMutation({ mutationFn: (d: Due) => api(`/api/payroll/months/${m!.id}/done`, { body: { key: d.key, done: !d.done } }), onSuccess: fresh })
  const numbers = useMutation({ mutationFn: () => api<{ changed: number }>(`/api/payroll/months/${m!.id}/refresh-numbers`, { method: 'POST' }), onSuccess: (r) => { file.reset(); setSaid(r.changed ? `New numbers taken for ${r.changed} ${r.changed === 1 ? 'employee' : 'employees'}. Download the file again.` : 'No new numbers were found under Employees.') } })
  const tag = `${client?.name} ${monthName(month)}`
  const NAME = (k: string) => (k === 'pf' ? `PF ECR ${tag}.txt` : `${k === 'bank' ? 'Bank' : k === 'esi' ? 'ESI' : k.startsWith('pt:') ? `Professional tax ${k.slice(3)}` : `Welfare fund ${k.slice(4)}`} ${tag}.xlsx`)
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Files and entries" about={`${monthName(month)}. Download, pay or upload on the portal, then mark as done.`}>
        <MonthPick />
        {m?.status === 'approved' && <><Button variant="outline" disabled={file.isPending} onClick={() => file.mutate(['register', `Salary register ${tag}.xlsx`])}><FileSpreadsheet className="h-4 w-4" /> Salary register</Button><Button disabled={file.isPending} onClick={() => file.mutate(['payslips', `Payslips ${tag}.${own?.own_payslip ? 'zip' : 'pdf'}`])}><FileText className="h-4 w-4" /> All payslips, {own?.own_payslip ? 'Word' : 'PDF'}</Button></>}
      </Head>
      <Refused e={error ?? file.error ?? mark.error ?? numbers.error} />
      {file.error?.message.includes('Use the new numbers') && prepare && <Button size="sm" variant="outline" disabled={numbers.isPending} onClick={() => numbers.mutate()}>Use the new numbers</Button>}
      <Said text={said} />
      {m && m.status !== 'approved' && <Empty title={`${monthName(month)} is not approved yet`}><Link to={`/payroll/month?month=${month}`} className="text-primary hover:underline">Check and approve it</Link>. The payslips, files and the entry for the books are made after that.</Empty>}
      {m?.status === 'approved' && (
        <>
          <Card className="relative overflow-x-auto">
            <table className="w-full text-sm">
              <thead><tr className={TH}><th>What</th><th className="text-right">Amount ₹</th><th>By</th><th>Now</th><th><span className="sr-only">Do</span></th></tr></thead>
              <tbody className="divide-y divide-border">
                {m.dues.map((d) => (
                  <tr key={d.key} className="[&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
                    <td><span className="font-medium">{d.label}</span><span className="block text-xs text-muted-foreground">{d.about}</span></td><td className="text-right tabular-nums">{n(d.amount)}</td><td className="whitespace-nowrap">{d.due ? dmy(d.due) : 'See the state portal'}</td>
                    <td>{d.done ? <><Badge tone="high">Done</Badge><span className="block text-xs text-muted-foreground">{d.done.by}, {dmy(d.done.at)}</span></> : <Badge>Not done</Badge>}</td>
                    <td className="whitespace-nowrap text-right">{d.key !== 'tds' && <Button size="sm" variant="outline" disabled={file.isPending} aria-label={`Download ${d.label}`} onClick={() => file.mutate([d.key, NAME(d.key)])}><Download className="h-3.5 w-3.5" /> Download</Button>}
                      {prepare && <Button size="sm" variant="ghost" className="ml-1" disabled={mark.isPending} aria-label={d.done ? `${d.label}: not done` : `Mark ${d.label} as done`} onClick={() => mark.mutate(d)}>{d.done ? 'Not done' : <><Check className="h-3.5 w-3.5" /> Mark as done</>}</Button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <p className="text-xs text-muted-foreground">The bank file has name, account, IFSC and amount. Each bank's portal has its own layout, so copy these columns into it for now. Check the first PF and ESI file on the portal before you pay.</p>
          <BooksEntry key={m.id} mid={m.id!} done={m.entry_posted} />
        </>
      )}
    </div>
  )
}

function BooksEntry({ mid, done }: { mid: number; done: boolean }) {
  const { prepare, post } = usePayroll()
  const qc = useQueryClient()
  const { data, error } = useQuery<Entry>({ queryKey: ['pay-entry', mid], queryFn: () => api(`/api/payroll/months/${mid}/entry`) })
  const [open, setOpen] = useState(false)
  const again = () => { for (const k of ['pay-entry', 'pay-month', 'payroll-tally', 'pay-zoho', 'pay-companies']) qc.invalidateQueries({ queryKey: [k] }) }
  const set = useMutation({ mutationFn: (v: Record<string, string>) => api(`/api/payroll/months/${mid}/ledgers`, { method: 'PUT', body: { ledgers: v } }), onSuccess: again })
  if (!data) return <Refused e={error} />
  const guessed = data.lines.filter((l) => l.guessed), missing = data.lines.filter((l) => !l.ledger)
  const sum = (s: string) => data.lines.filter((l) => l.side === s).reduce((a, l) => a + l.amount, 0)
  return (
    <>
      <Card>
        <CardHeader><CardTitle>Salary entry for the books</CardTitle>{done ? <Badge tone="high">In the books</Badge> : data.books && <span className="text-xs text-muted-foreground">{data.company}, in {data.books === 'tally' ? 'Tally' : 'Zoho Books'}</span>}</CardHeader>
        <div className="overflow-x-auto"><table className="w-full text-sm">
          <thead><tr className={TH}><th>What</th><th>Ledger in the books</th><th className="text-right">Debit</th><th className="text-right">Credit</th></tr></thead>
          <tbody className="divide-y divide-border [&_td]:px-3 [&_td]:py-1.5">
            {data.lines.map((l) => (
              <tr key={l.role}><td>{l.what}</td>
                <td>{data.names.length ? <Select className="h-8 min-w-52" aria-label={`Ledger for ${l.what}`} disabled={!prepare || done || set.isPending} value={l.ledger ?? ''} onChange={(e) => set.mutate({ [l.role]: e.target.value })}><option value="" disabled>Choose the ledger</option>{data.names.map((x) => <option key={x}>{x}</option>)}</Select> : <span className="text-muted-foreground">No ledgers yet</span>}</td>
                <td className="text-right tabular-nums">{l.side === 'Dr' ? n(l.amount) : ''}</td><td className="text-right tabular-nums">{l.side === 'Cr' ? n(l.amount) : ''}</td></tr>
            ))}
            <tr className="bg-muted/50 font-semibold"><td colSpan={2}>Total</td><td className="text-right tabular-nums">{n(sum('Dr'))}</td><td className="text-right tabular-nums">{n(sum('Cr'))}</td></tr>
          </tbody>
        </table></div>
        <CardContent className="space-y-3 border-t border-border text-sm empty:hidden">
          <Refused e={set.error} />
          {!data.names.length && <p>Connect this company to Tally or Zoho Books and sync, to choose its ledgers. Till then, the entry is in the Salary register.</p>}
          {data.names.length > 0 && !done && missing.length > 0 && <p className="text-warning">Choose the ledger for {missing.map((l) => l.what).join(', ')}. If one is not in the list, make it in the books and sync.</p>}
          {!done && guessed.length > 0 && <div className="flex flex-wrap items-center gap-2"><span>{guessed.length} {guessed.length === 1 ? 'ledger was' : 'ledgers were'} chosen by name. Check them.</span>{prepare && <Button size="sm" variant="outline" disabled={set.isPending} onClick={() => set.mutate(Object.fromEntries(guessed.map((l) => [l.role, l.ledger!])))}>They are right</Button>}</div>}
          {data.books && !open && !missing.length && <Button variant="outline" onClick={() => setOpen(true)}>{done ? 'See the posting' : `Go to posting in ${data.books === 'tally' ? 'Tally' : 'Zoho Books'}`}</Button>}
        </CardContent>
      </Card>
      {open && data.books === 'tally' && <TallyPost bid={String(mid)} orgId={data.org_id!} canPost={post} canPrepare={prepare} onPosted={again} kind="payroll" />}
      {open && data.books === 'zoho' && <PostToZoho previewUrl={`/api/payroll/months/${mid}/zoho-preview`} postUrl={`/api/payroll/months/${mid}/zoho-post`} queryKey={['pay-zoho', mid]} canPost={post} intro="The salary entry goes into Zoho Books as one journal, on the last day of the month." onPosted={again} />}
    </>
  )
}
