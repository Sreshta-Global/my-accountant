export type How = 'yearly' | 'monthly' | 'worked' | 'hand' | 'none'
export type LeaveRule = { name: string; how: How; days: number; per: number; part_year: boolean; carry: boolean; carry_max: number | null; paid: boolean; women: boolean; after: number; all_days: boolean; note: string; off: boolean }
export type LeaveType = LeaveRule & { id: number }
export type LeaveEntry = {
  id: number | null; employee_id: number; code: string; name: string; type_id: number; type: string; also_id: number | null; also: string | null; start: string; end: string; month: string; days: number
  paid: number; paid_also: number; over: number; waived: number; lop: number; left_before: number | null; cut: number; kept: number; asked: number; reason: string; waived_by: string; note: string; locked: boolean
}
export type LeaveSetup = { from: string | null; year_start: number; weekly_off: number[]; sat24: boolean; holidays: { on: string; name: string }[] }
export type LeavePage = {
  started: boolean; setup: LeaveSetup; others: { id: number; name: string }[]; locked: boolean; people: { id: number; code: string; name: string; left: string | null }[]
  types: LeaveType[]; entries: LeaveEntry[]; later: LeaveEntry[]
}
export type LeaveTried = { entries: LeaveEntry[]; note: string; others: { id: number; name: string; left: number }[] }
export type Balances = {
  start: string; year: string; types: LeaveType[]
  rows: { employee_id: number; code: string; name: string; old: boolean; opening: Record<string, number>; of: Record<string, { given: number; taken: number; left: number }> }[]
  credits: { id: number; employee_id: number; name: string; code: string; type: string; day: string; days: number; note: string }[]
}
export const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
export const days = (n: number) => `${n.toLocaleString('en-IN')} ${n === 1 || n === 0.5 ? 'day' : 'days'}`

export function howGiven(t: LeaveRule) {
  const more = [t.women && 'women only', t.after > 0 && `after ${t.after} ${t.after === 1 ? 'month' : 'months'} of work`].filter(Boolean).join(', ')
  const main = { yearly: `${days(t.days)} a year, all at the start`, monthly: `${days(t.days)} a year, a part each month`, worked: `1 day for every ${t.per} days worked`, hand: 'Added by hand when earned', none: 'No number' }[t.how]
  return main + (more && `, ${more}`)
}
export const yearEnd = (t: LeaveRule) => (t.how === 'none' ? 'Does not apply' : !t.carry ? 'Ends' : t.carry_max === null ? 'Goes to the next year' : `Goes to the next year, up to ${days(t.carry_max)}`)
