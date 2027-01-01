import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, Plus, Settings2 } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card } from '@/components/ui/card'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { dmy } from '@/lib/drafting'
import { usePayroll, type EmployeeRow, type PaySettings } from '@/lib/payroll'
import { money } from '@/lib/utils'
import { Dialog, Problem } from '../Registrations'
import { Empty, Head, PayrollOf, Refused, Said, TH, UploadButton } from './shared'

export const PayEmployeesPage = () => <PayrollOf><Employees /></PayrollOf>

function Employees() {
  const { cid, client, prepare } = usePayroll()
  const qc = useQueryClient()
  const [said, setSaid] = useState('')
  const [settings, setSettings] = useState(false)
  const [gone, setGone] = useState(false)
  const { data, error } = useQuery<EmployeeRow[]>({ queryKey: ['pay-employees', cid], queryFn: () => api(`/api/payroll/clients/${cid}/employees`) })
  const up = UploadButton({ url: `/api/payroll/clients/${cid}/employees-upload`, onDone: (r) => { setSaid(`${r.added} added, ${r.changed} changed.`); qc.invalidateQueries({ queryKey: ['pay-employees'] }) } })
  const today = new Date().toLocaleDateString('en-CA')
  const past = data?.filter((e) => e.left && e.left < today) ?? []
  const rows = data?.filter((e) => gone || !past.includes(e)) ?? []
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Employees" about={client?.name}>
        <Button variant="outline" onClick={() => setSettings(true)}><Settings2 className="h-4 w-4" /> Company settings</Button>
        {prepare && <><Button variant="outline" onClick={() => download('/api/payroll/employees-template.xlsx', 'Employees.xlsx')}><Download className="h-4 w-4" /> Excel template</Button>{up.button}<Link to="/payroll/employees/new"><Button tabIndex={-1}><Plus className="h-4 w-4" /> New employee</Button></Link></>}
      </Head>
      <Said text={said} /><Refused e={up.error ?? error} />
      {data && !data.length && <Empty title="No employees yet">Add them one by one, or fill the Excel template and upload it. Set the company's PF and ESI codes under Company settings.</Empty>}
      {!!rows.length && (
        <Card className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead><tr className={TH}><th>Number</th><th>Name</th><th>Works in</th><th>Joined</th><th className="text-right">Salary a month</th><th>Not entered yet</th></tr></thead>
            <tbody className="divide-y divide-border">
              {rows.map((e) => (
                <tr key={e.id} className="hover:bg-muted/40 [&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
                  <td>{e.code}</td><td><Link to={`/payroll/employees/${e.id}`} className="font-medium hover:underline">{e.name}</Link>{e.designation && <span className="block text-xs text-muted-foreground">{e.designation}</span>}</td>
                  <td>{e.state}</td><td className="whitespace-nowrap">{dmy(e.joined)}{e.left && <span className="block text-xs text-muted-foreground">Left {dmy(e.left)}</span>}</td>
                  <td className="text-right tabular-nums">{e.salary === null ? '' : money(e.salary)}</td>
                  <td>{e.lacks.includes('salary') ? <Badge tone="low">Salary</Badge> : <span className="text-xs text-muted-foreground">{e.lacks.join(', ')}</span>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
      )}
      {!!past.length && <button type="button" className="cursor-pointer text-sm text-primary hover:underline" onClick={() => setGone(!gone)}>{gone ? 'Hide those who left' : `Show ${past.length} who left`}</button>}
      {settings && <CompanySettings close={() => setSettings(false)} />}
    </div>
  )
}

function CompanySettings({ close }: { close: () => void }) {
  const { cid } = usePayroll()
  const { data, error } = useQuery<PaySettings>({ queryKey: ['pay-settings', cid], queryFn: () => api(`/api/payroll/clients/${cid}/settings`) })
  return <Dialog title="Company settings for payroll" close={close} wide>{data ? <SettingsForm data={data} close={close} /> : <Problem e={error} />}</Dialog>
}

export const Tick = ({ on, set, children, about, disabled }: { on: boolean; set: (v: boolean) => void; children: string; about?: string; disabled?: boolean }) => (
  <label className="flex cursor-pointer items-start gap-2.5 text-sm"><input type="checkbox" className="mt-0.5 h-4 w-4" checked={on} disabled={disabled} onChange={(e) => set(e.target.checked)} /><span>{children}{about && <span className="block text-xs text-muted-foreground">{about}</span>}</span></label>
)

function SettingsForm({ data, close }: { data: PaySettings; close: () => void }) {
  const { cid, client, prepare } = usePayroll()
  const qc = useQueryClient()
  const [f, setF] = useState(data)
  const put = (v: Partial<PaySettings>) => setF({ ...f, ...v })
  const save = useMutation({ mutationFn: () => api(`/api/payroll/clients/${cid}/settings`, { method: 'PUT', body: f }), onSuccess: async () => { await qc.invalidateQueries(); close() } })
  const line = (k: 'name' | 'address' | 'pf_code' | 'esi_code' | 'pt_no', label: string, hint?: string) => <div><Label hint={hint}>{label}</Label><Input aria-label={label} value={f[k]} onChange={(e) => put({ [k]: e.target.value })} /></div>
  return (
    <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); save.mutate() }}>
      <fieldset disabled={!prepare} className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
          {line('name', 'Company name', 'printed on the payslip')}{line('address', 'Address', 'printed on the payslip')}
          <div><Label hint="for new employees">State</Label><Select aria-label="State" value={f.state} onChange={(e) => put({ state: e.target.value })}>{f.all_states.map((s) => <option key={s}>{s}</option>)}</Select></div>
          {line('pf_code', 'PF code of the company')}{line('esi_code', 'ESI code of the company')}{line('pt_no', 'Professional tax number')}
          <div><Label>One unpaid day is</Label><Select aria-label="One unpaid day is" value={f.day_basis} onChange={(e) => put({ day_basis: e.target.value })}><option value="calendar">Salary divided by the days of the month</option><option value="30">Salary divided by 30</option><option value="26">Salary divided by 26</option></Select></div>
          {(client?.orgs.length ?? 0) > 1 && <div><Label>Salary entry goes to</Label><Select aria-label="Salary entry goes to" value={f.org_id ?? 0} onChange={(e) => put({ org_id: Number(e.target.value) })}>{client?.orgs.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}</Select></div>}
        </div>
        <div className="space-y-2.5">
          <p className="text-sm font-medium">What applies to this company</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <Tick on={f.pf_on} set={(v) => put({ pf_on: v })} about="New employees start in PF">PF</Tick>
            <Tick on={f.esi_on} set={(v) => put({ esi_on: v })} about="Each employee by the wage limit">ESI</Tick>
            <Tick on={f.pt_on} set={(v) => put({ pt_on: v })} about="By the rule of each employee's state">Professional tax</Tick>
            <Tick on={f.lwf_on} set={(v) => put({ lwf_on: v })} about="Where the state has one">Labour welfare fund</Tick>
          </div>
          <p className="text-xs text-muted-foreground">What is not ticked is not cut from anyone's salary. Approved months do not change.</p>
        </div>
      </fieldset>
      <Problem e={save.error} />
      {prepare && <Button type="submit" disabled={save.isPending}>Save</Button>}
    </form>
  )
}
