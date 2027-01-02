import type { Edit, Gone, Paper, Person } from './roc'
import type { Check, Doc, YearMeeting } from './rocYear'

export type SeatRow = { delete: Gone; id: number; client: number; name: string; now: number; who: string; din: string; how: string; start: string | null; form: boolean; members: boolean; text: string; by: string | null; late: boolean; open: boolean }
export type SeatList = { appointments: SeatRow[]; companies: { id: number; name: string; can: boolean }[] }
export type Firm = { name: string; director: boolean; nature: string; holding: string; since: string | null; until: string | null }
export type Part = 'board' | 'general'
export type Seat = {
  how: string; who: number | null; start: string | null; article: string; fulltime: boolean; category: string | null; by: number | null; why: string; relative: string; dir2_on: string | null; dir8_on: string | null; mbp_on: string | null
  clearance: 'yes' | 'no' | null; institute: string; firms: Firm[]; years: number | string | null; pay: string | null; place_of: number | null; left_on: string | null; left_why: string; term: string | null; named_by: string; named_on: string | null
}
type Words = { title: string; note: string; minutes: string; resolution: string }
export type SeatMeeting = YearMeeting & { item: number | null; told: Words | null; result: string | null; kind: string | null; extra: string[]; papers: Omit<Doc, 'group'>[]; ready: boolean; notice_on: string | null }
type Pick = { id: number; on: string; no: string; held: boolean }
export type Appointment = {
  edited: Edit | null; delete: Gone; id: number; client: number; name: string; small: boolean; title: string; how: string; who: string; seat: Seat; can: { prepare: boolean; approve: boolean }; new: boolean; main: Part; asks: string | null; marks: Partial<Record<Part, 'passed' | 'lost'>>; since: string | null; locked: boolean; cancelled: string | null
  state: { text: string; by: string | null; late: boolean; open: boolean }; steps: { text: string; done: boolean; note: string; by: string | null; tab: string; late: boolean }[]; checks: Check[]; directors_after: { who: string; post: string; since: string | null; new: boolean }[]; papers: Doc[]
  board: SeatMeeting | null; general: SeatMeeting | null; words: { board: Words; general: Words | null }; meetings: Record<Part, Pick[]>
  forms: { part: Part; title: string; rows: [string, string][]; ready: boolean; key: string | null; by: string | null; done: { srn: string; on: string } | null }[]
  people: Person[]; directors: number[]; kinds: Record<string, string>; kept: { key: string; name: string; files: Paper[] }[]
}
