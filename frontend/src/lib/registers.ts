export type Registers = {
  law: 'shops' | 'codes'; hours: number; employer: string; employer_address: string; company: string; address: string; people: number; others: number
  attendance: 'open' | 'changed' | 'confirmed'; ended: boolean; approved: boolean; leave: boolean; ready: Record<'T' | 'F' | 'H' | 'Q', number>
  missing: { id: number; code: string; name: string; lacks: string[] }[]; files: Partial<Record<'certificate' | 'extracts', string>>; board: { by: string; at: string } | null
}
export type DayRow = { id: number; code: string; name: string; days: string[]; fixed: boolean[]; overtime: number; unpaid: number | null }
export type Days = { rows: DayRow[]; state: Registers['attendance']; ended: boolean; confirmed_by: string | null; confirmed_at: string | null; legend: [string, string][]; weekdays: number[]; leave: boolean }
export type Field = { key: string; label: string; kind: 'text' | 'number' | 'yesno' }
export type AnnualReturn = {
  values: Record<string, number>; no_days: string[]; no_pay: string[]; early: boolean; typed: Record<string, string | number>; years: number[]; due: string
  sections: { title: string; fields: Field[] }[]; before: Field[]
}
export const HAND = ['P', 'A', '½A', 'WO', 'H']
export const worked = (c: string) => (c.startsWith('½') ? 0.5 : c === 'P' ? 1 : 0)
/** Days without pay that a day's code stands for. */
export const unpaid = (c: string) => { const parts = c.replace('½', '').split('/'); return parts.includes('A') || parts.includes('LP') ? (c.startsWith('½') || parts.length > 1 ? 0.5 : 1) : 0 }
