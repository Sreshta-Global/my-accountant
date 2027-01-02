import type { Due, Edit, Gone, Paper, RocCompanies, RocType } from './roc'

export type YearRow = {
  delete?: Gone & { any: boolean }; id: number; name: string; type: RocType; small: boolean; id_no: string; forms: { form: string; by: string; state: Due['state']; srn: string | null }[]
  started?: boolean; accounts?: boolean; left?: number; board?: { on: string; held: boolean } | null; agm?: { on: string; held: boolean } | null; agm_last?: string
}
export type Compliances = { fy: string; years: string[]; companies: YearRow[]; not_started: RocCompanies['not_started'] }
export type Check = { ok: boolean | null; text: string }
export type Question = { key: string; ask: string; kind: 'yn' | 'why' | 'num' | 'text' | 'person' | 'pick'; group: string; hint: string; need: boolean; options: [string, string][] }
export type Side = Record<'revenue' | 'other_income' | 'expenses' | 'depreciation' | 'finance' | 'exceptional' | 'current_tax' | 'deferred_tax' | 'reserves', string>
export type Doc = { key: string; name: string; group: string; later: string; left: string[] }
export type Field = { part: string; label: string; value: string; from: string }
export type YearMeeting = { edited: Edit | null;
  id: number | null; event: number | null; type: 'Board' | 'AGM' | 'EGM'; on: string; fy: string | null; held: boolean; no: string; start: string | null; end: string | null; place: string; title: string
  files: Paper[]; items: number; came: [number, number]; look?: number; dates?: { text: string; by: string; late: boolean }[]
}
export type Year = {
  delete: Gone & { any: boolean }; name: string; fy: string; small: boolean; full: boolean; started: boolean; filed: boolean; last_agm_day: string; begin: string; end: string; can: { prepare: boolean; approve: boolean }; years: string[]
  answers: Record<string, string | number | null>; questions: Question[]; left: string[]
  figures: { cur: Side; pri: Side; sums: Record<'cur' | 'pri', Record<string, string>>; source: 'statements' | 'draft' | 'typed'; by: string; at: string; lines: number } | null
  books: { id: number; status: string; from: string; to: string }[]; sees_books: boolean; people: { id: number; name: string }[]; directors: number[]
  sections: { key: string; title: string; text: string; changed: boolean; table: string[][] | null }[]; meetings: YearMeeting[]; checks: Check[]
  steps: { text: string; done: boolean; by: string | null; note: string; tab: string; late: boolean }[]; papers: Doc[]; forms: Partial<Record<'aoc4' | 'mgt7', Due>>; aoc4: Field[]; mgt7: Field[]
  kept: { key: string; name: string; files: Paper[] }[]; format: { name: string } | null
}
export type There = { who: number; how: 'person' | 'video' | 'proxy' | 'representative' | 'absent'; by: string }
export type Words = { title: string; note: string; minutes: string; resolution: string }
export type Item = { key: string; title: string | null; note: string | null; minutes: string | null; resolution: string | null; kind: 'ordinary' | 'special'; by: number | null; second: number | null; result: 'unanimous' | 'majority' | 'lost'; dissent: string; interested: number[]; work?: number | null }
export type MeetData = { no: string; start: string | null; end: string | null; place: string; notice_on: string | null; notice_by: number | null; shorter: boolean; chair: number | null; present: There[]; others: string; items: Item[] }
export type MeetingPage = YearMeeting & {
  delete: Gone
  client: number; name: string; year: string; can: { prepare: boolean; approve: boolean }; people: { id: number; name: string; folio: string | null }[]; data: MeetData; told: Words[]; auto: Words[]; checks: Check[]; should: number[]; shares: Record<string, number>
  library: { key: string; label: string }[]; papers: Omit<Doc, 'group'>[]; last_day: string | null
}
export type Piece = { kind: string; text: string; rows: string[][]; indent: number; right: number[]; align: string }
/** What came back after filling the Excel files of MCA. */
export type Offline = { name: string; zip: string; filed: boolean; forms: { form: string; title: string; file: string; filled: number; left: { cell: string; what: string; why: string }[]; differs: { cell: string; what: string; mca: string; app: string }[]; look: string[] }[] }
