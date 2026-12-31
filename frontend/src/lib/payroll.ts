import { useSearchParams } from 'react-router-dom'
import { useAuth } from './auth'

export type Part = { kind: string; name: string; amount: number }
export type Salary = { id: number; from: string; parts: Part[] }
export type Company = { id: number; name: string; employees: number; status: 'open' | 'calculated' | 'approved'; stops: number; checks: number; left: string[]; states: string[] }
export type PaySettings = { name: string; address: string; state: string; pf_code: string; esi_code: string; pt_no: string; pf_on: boolean; esi_on: boolean; lwf_on: boolean; day_basis: string; org_id: number | null; all_states: string[]; part_kinds: { kind: string; name: string; wages: boolean }[] }
export type EmployeeRow = { id: number; code: string; name: string; designation?: string; state: string; joined: string; left: string | null; salary: number | null; lacks: string[] }
export type Employee = {
  id: number; client_id: number; code: string; name: string; state: string; joined: string; left: string | null; designation: string; gender: string; dob: string | null; email: string; mobile: string
  pan: string; uan: string; esi_no: string; account: string; ifsc: string; pay_by: 'bank' | 'other'; pf: boolean; pf_on_full: boolean; pension: boolean; esi: 'auto' | 'yes' | 'no'; disability: boolean; pt_exempt: boolean; min_wage: string
  salaries: Salary[]; months: { id: number; month: string; gross: number; deductions: number; net: number }[]
}
export type Given = { off?: number; overtime?: number; bonus?: number; arrears?: number; loan?: number; tds?: number }
export type Point = { stop: boolean; text: string }
export type PayRow = {
  employee_id: number; person: { code: string; name: string; designation?: string }; given: Given; days: number; on_rolls: number; off: number; paid_days: number; earnings: Part[]
  gross: number; left_out: number; added_back: number; wages: number; pf_wages: number; pf: number; pension: number; pf_co: number; esi: number; esi_co: number; pt: number; lwf: number; lwf_co: number; tds: number; loan: number; deductions: number; net: number
  state: string; points: Point[]
}
export type Due = { key: string; label: string; amount: number; due: string | null; about: string; done: { at: string; by: string } | null }
export type PayMonth = {
  id: number | null; month: string; status: 'open' | 'calculated' | 'approved'; rows: PayRow[]; totals: Record<string, number> & { employees: number }; points: (Point & { who: string[] })[]
  approved_by: string | null; approved_at: string | null; dues: Due[]; entry_posted: boolean; company: string
}
export type Slab = { from: number; tax: number; feb: number | null }
export type Rule = {
  id: number | null; kind: 'pt' | 'lwf' | 'minwage'; state: string; from: string | null; confirmed: boolean; source: string | null; note: string | null; in_use: boolean
  data: { basis?: string; slabs?: Slab[]; women?: Slab[] | null; due_day?: number | null; months?: number[] | null; employee?: number; employer?: number; min_employees?: number; rows?: { name: string; amount: number }[] }
}
export type Rules = { rules: Rule[]; states: string[]; india: { pf_limits: { from: string; limit: number }[]; pf: Record<string, string | number>; esi: Record<string, string | number> } }

const KEY = 'ma_pay_month'
const FULL = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December']
export const FIRST = '2026-04'
export const monthName = (m: string) => `${FULL[Number(m.slice(5, 7)) - 1]} ${m.slice(0, 4)}`
export const MONTHS = FULL

const text = (y: number, m: number) => { const d = new Date(y, m, 1); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}` }
/** The months one can choose, the newest first: up to this one. */
export function monthList() {
  const now = new Date(), out: string[] = []
  for (let i = 0; ; i++) { const m = text(now.getFullYear(), now.getMonth() - i); if (m < FIRST) break; out.push(m) }
  return out
}
/** Salary of a month is worked on till the middle of the next one. */
function usual() {
  const now = new Date()
  const m = text(now.getFullYear(), now.getMonth() - (now.getDate() <= 15 ? 1 : 0))
  return m < FIRST ? FIRST : m
}

/** The month all payroll pages are on. It stays while one moves between them. */
export function usePayMonth(): [string, (m: string) => void] {
  const [q, setQ] = useSearchParams()
  const asked = q.get('month')
  let kept: string | null = null
  try { kept = sessionStorage.getItem(KEY) } catch { /* storage unavailable */ }
  const list = monthList()
  const month = [asked, kept].find((m): m is string => !!m && list.includes(m)) ?? usual()
  const keep = (m: string) => { try { sessionStorage.setItem(KEY, m) } catch { /* storage unavailable */ } }
  if (asked === month && kept !== month) keep(month)
  return [month, (m) => { keep(m); setQ((p) => { p.set('month', m); return p }, { replace: true }) }]
}

export function usePayroll() {
  const { client, can, me } = useAuth()
  return { cid: client?.id ?? 0, client, admin: !!me && me.user.role !== 'member', view: can('payroll:view'), prepare: can('payroll:prepare'), approve: can('payroll:approve'), post: can('payroll:post') }
}
