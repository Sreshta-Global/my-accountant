import { useMutation, useQuery } from '@tanstack/react-query'
import { Download } from 'lucide-react'
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { PageTabs } from '@/components/PageTabs'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardHeader, CardTitle } from '@/components/ui/card'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { LETTER, monthFile, monthName, usePayMonth, usePayroll, type LetterList, type PayMonth, type PaySettings } from '@/lib/payroll'
import type { Registers } from '@/lib/registers'
import { State } from './Letters'
import { Empty, Head, MonthPick, PayrollOf, Refused, TH } from './shared'

export const PayReportsPage = () => <PayrollOf><Reports /></PayrollOf>
const LATEST = 10

/** Everything Payroll can give of a company, in one list. */
function Reports() {
  const { cid, client, prepare } = usePayroll()
  const [month] = usePayMonth()
  const pay = useQuery<PayMonth>({ queryKey: ['pay-month', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/months/${month}`) })
  const own = useQuery<PaySettings>({ queryKey: ['pay-settings', cid], queryFn: () => api(`/api/payroll/clients/${cid}/settings`) })
  const reg = useQuery<Registers>({ queryKey: ['pay-registers', cid, month], queryFn: () => api(`/api/payroll/clients/${cid}/registers?month=${month}`) })
  const let_ = useQuery<LetterList>({ queryKey: ['pay-letters', cid], queryFn: () => api(`/api/payroll/clients/${cid}/letters`) })
  const get = useMutation({ mutationFn: ([url, name]: [string, string]) => download(url, name) })
  const m = pay.data, r = reg.data, letters = let_.data?.letters
  const approved = m?.status === 'approved', tag = `${client?.name} ${monthName(month)}`, base = `/api/payroll/clients/${cid}/registers`
  const year = month.slice(0, 4)

  const save = (what: string, url: string, name: string, label: string, off = false) => <Button key={label} size="sm" variant="outline" aria-label={`${what}, ${label}`} disabled={off || get.isPending} onClick={() => get.mutate([url, name])}><Download className="h-3.5 w-3.5" /> {label}</Button>
  const to = (what: string, path: string, label = 'Open') => <Link to={path} aria-label={`${label}: ${what}`}><Button size="sm" variant="outline" tabIndex={-1}>{label}</Button></Link>
  const wait = (path: string, l: string) => <Link to={path}><Badge tone="medium" className="hover:underline">{l}</Badge></Link>
  const good = <Badge tone="high">Ready</Badge>
  const row = (name: string, about: ReactNode, now: ReactNode, act: ReactNode, key = name) => (
    <tr key={key} className="max-sm:flex max-sm:flex-wrap max-sm:items-center max-sm:gap-2 max-sm:p-3 sm:[&>td]:px-3 sm:[&>td]:py-2.5 [&>td]:align-top"><td className="max-sm:w-full"><span className="font-medium">{name}</span>{about && <span className="block text-xs text-muted-foreground">{about}</span>}</td><td className="sm:w-64">{now}</td><td className="max-sm:ml-auto sm:w-64"><div className="flex flex-wrap justify-end gap-2">{act}</div></td></tr>
  )
  const part = (title: string, rows: ReactNode, more?: ReactNode) => (
    <Card><CardHeader><CardTitle>{title}</CardTitle>{more}</CardHeader><div className="relative overflow-x-auto"><table className="w-full text-sm max-sm:block"><thead className="sr-only"><tr className={TH}><th>Report</th><th>Now</th><th>Download</th></tr></thead><tbody className="max-sm:block divide-y divide-border">{rows}</tbody></table></div></Card>
  )
  const see = (path: string, l: string) => <Link to={path} className="text-sm text-primary hover:underline">{l}</Link>

  const pf = (key: string) => `/api/payroll/months/${m!.id}/file/${encodeURIComponent(key)}`
  const ask = wait('/payroll/month', 'Approve the salary')
  const form = (key: string) => `${base}/form/${key}?month=${month}`
  const short = (k: 'T' | 'F' | 'H' | 'Q') => (r!.ready[k] < r!.people ? wait('/payroll/registers', `${r!.people - r!.ready[k]} with details missing`) : good)
  const t = !!r && r.attendance === 'confirmed' && r.approved
  const formT = r && (t ? short('T') : <span className="flex flex-wrap gap-1">{!r.ended ? <Badge tone="medium">{monthName(month)} is not over yet</Badge> : r.attendance !== 'confirmed' && wait('/payroll/registers?tab=days', r.attendance === 'changed' ? 'Confirm attendance again' : 'Confirm attendance')}{!r.approved && ask}</span>)
  const start = wait('/payroll/leave', 'Start leave first')
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <PageTabs />
      <Head title="All reports" about={`Every register, form, file and letter of ${client?.name}.`}><MonthPick /></Head>
      <Refused e={(get.error ?? pay.error ?? reg.error ?? let_.error ?? own.error) as Error | null} />
      {m && own.data && part(`Salary of ${monthName(month)}`, <>
        {row('Salary register', 'Pay, deductions and net pay of every employee', approved ? good : ask, approved && save('Salary register', pf('register'), `Salary register ${tag}.xlsx`, 'Excel'))}
        {row('Payslips', 'Of all employees, in one file', approved ? good : ask, approved && save('Payslips', pf('payslips'), `Payslips ${tag}.${own.data.own_payslip ? 'zip' : 'pdf'}`, own.data.own_payslip ? 'Word' : 'PDF'))}
      </>)}
      {m && part('Files and entries', <>
        {approved ? m.dues.filter((d) => d.key !== 'tds').map((d) => row(d.label, d.about, d.done ? <><Badge tone="high">Done</Badge><span className="block text-xs text-muted-foreground">{d.done.by}, {dmy(d.done.at)}</span></> : <Badge>{d.due ? `Not done, by ${dmy(d.due)}` : 'Not done'}</Badge>, save(d.label, pf(d.key), monthFile(d.key, tag), d.key === 'pf' ? 'Text file' : 'Excel'), d.key))
          : row('Bank, PF, ESI and professional tax files', 'Made when the salary of the month is approved', ask, null)}
        {row('Salary entry for the books', 'For Tally or Zoho Books', !approved ? ask : m.entry_posted ? <Badge tone="high">In the books</Badge> : <Badge>Not in the books</Badge>, approved && to('Salary entry for the books', '/payroll/files'))}
      </>, see('/payroll/files', 'Pay and mark as done'))}
      {r && part('Registers and forms, Karnataka Shops Act', r.law === 'codes' ? row('Not prepared for this company', 'It is marked as not under the Karnataka Shops Act', null, to('Registers', '/payroll/registers')) : !r.people ? row(`No employee in Karnataka in ${monthName(month)}`, 'These registers are only for employees who work in Karnataka', null, null) : <>
        {row('Form T, muster roll and register of wages', monthName(month), formT, <>{save('Form T', form('t'), `Form T ${tag}.pdf`, 'PDF', !t)}{save('Form T', form('t-sheet'), `Form T ${tag}.xlsx`, 'Excel', !t)}</>)}
        {row('Form F, register of leave with wages', 'One page for each employee', r.leave ? short('F') : start, save('Form F', form('f'), `Form F ${tag}.pdf`, 'PDF', !r.leave))}
        {row('Form H, leave with wages book', 'For each employee to keep', r.leave ? short('H') : start, save('Form H', form('h'), `Form H ${tag}.pdf`, 'PDF', !r.leave))}
        {row('Form Q, appointment order', 'Once, when a person joins', short('Q'), save('Form Q', form('q'), `Form Q ${tag}.pdf`, 'PDF'))}
        {row('Form P, weekly holiday notice', 'To display', good, save('Form P', form('p'), `Form P ${client?.name}.pdf`, 'PDF'))}
        {(['certificate', 'extracts'] as const).map((k) => row(k === 'certificate' ? 'Form C, registration certificate' : 'Extracts of the Act and Rules', 'To display', r.files[k] ? <Badge tone="high">Uploaded</Badge> : wait('/payroll/registers?tab=display', 'Not uploaded'), r.files[k] ? save(k === 'certificate' ? 'Form C' : 'Extracts', `${base}/files/${k}`, r.files[k]!, 'File') : prepare && to(k === 'certificate' ? 'Form C' : 'Extracts', '/payroll/registers?tab=display', 'Upload')))}
        {row('Visit book', "For the Inspector's remarks", <Badge>Print and keep</Badge>, save('Visit book', form('visit'), `Visit book ${tag}.pdf`, 'PDF'))}
        {row(`Form U, combined annual return of ${year}`, `Due by ${dmy(`${Number(year) + 1}-01-31`)}, filed by you`, <Badge>Check before filing</Badge>, <>{to('Form U', `/payroll/registers?tab=return&year=${year}`)}{save('Form U', `${base}/return.pdf?year=${year}`, `Form U ${year} ${client?.name}.pdf`, 'PDF')}</>)}
      </>, see('/payroll/registers', 'Open registers'))}
      {letters && (letters.length ? part('Letters', letters.slice(0, LATEST).map((x) => row(`${LETTER[x.kind]}, ${x.name || 'name not typed yet'}`, [x.ref, x.date && dmy(x.date)].filter(Boolean).join(', '), <State x={x} />,
        <>{to(`${LETTER[x.kind]}, ${x.name}`, `/payroll/letters/${x.id}`)}{x.signed ? save(`${LETTER[x.kind]}, ${x.name}`, `/api/payroll/letters/${x.id}/signed`, x.signed, 'Signed copy') : !['draft', 'paper'].includes(x.status) && save(`${LETTER[x.kind]}, ${x.name}`, `/api/payroll/letters/${x.id}/file.docx`, `${LETTER[x.kind]} ${x.name}.docx`, 'Word')}</>, String(x.id))),
        see('/payroll/letters', letters.length > LATEST ? `See all ${letters.length}` : 'Open letters'))
        : <Empty title="No letter yet"><Link to="/payroll/letters" className="text-primary hover:underline">Make an offer, appointment or promotion letter</Link></Empty>)}
    </div>
  )
}
