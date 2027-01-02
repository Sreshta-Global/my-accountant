import type { Gone, Paper, Person } from './roc'
import type { Appointment, SeatMeeting } from './rocSeat'

type Num = number | string
export type PlaceRow = { delete: Gone; id: number; client: number; name: string; small: boolean; what: string; persons: number; amount: Num | null; allot: boolean; form: boolean; allotted: string | null; text: string; by: string | null; late: boolean; open: boolean }
export type PlaceList = { placements: PlaceRow[]; companies: { id: number; name: string; can: boolean }[] }
export type PlacePart = 'board' | 'general' | 'allot'
export type OfferLine = { who: number; shares: Num | null; abroad: boolean; border: boolean }
export type Offer = {
  cls: string; paid_in: 'money' | 'asset' | 'loan'; given: string; to: 'new' | 'members'; lines: OfferLine[]; price: Num | null; article: string; opens: string | null; closes: string | null; objects: string; bank: string; by: number | null; promoters: number[]; link: string; demat: boolean
  valuer: string; valuer_no: string; valuer_address: string; value: Num | null; value_on: string | null; report_on: string | null; method: string
  rate: Num | null; cumulative: boolean; participating: boolean; convertible: boolean; redeem_on: string | null; redeem_how: string; convert: string
}
export type YearNums = { fy: string } & Partial<Record<'pbt' | 'pat' | 'dividend' | 'interest' | 'capital' | 'reserves' | 'borrowings' | 'others' | 'fixed' | 'stock' | 'receivables' | 'cash', Num | null>>
export type PlaceLetter = { answers: Record<string, string>; phone: string; website: string; years: YearNums[] }
export type Sent = { who: number; on: string; how: string }
export type Receipt = { who: number; on: string; amount: Num; own: boolean; signed: boolean; ref: string }
export type Back = { who: number; on: string; ref: string }
type Words = { title: string; note: string; minutes: string; resolution: string }
type Form = Omit<Appointment['forms'][number], 'part'> & { part: PlacePart; need: string[] }
export type Placement = Pick<Appointment, 'delete' | 'edited' | 'id' | 'client' | 'name' | 'small' | 'title' | 'can' | 'locked' | 'cancelled' | 'state' | 'steps' | 'checks' | 'papers' | 'directors' | 'kept'> & Record<PlacePart, SeatMeeting | null> & {
  what: string; number: number; total: Num | null; pref: boolean; cash: boolean; offer: Offer; letter: PlaceLetter; asks: { key: string; ask: string; hint: string }[]; unasked: number; sent: Sent[]; money: Receipt[]; back: Back[]; gone: { on: string; why: string } | null
  marks: Partial<Record<PlacePart, 'passed' | 'lost'>>; fixed: boolean; letters_fixed: boolean; letters_by: string | null; allot_by: string | null; back_by: string | null; refunds: boolean; interest: Record<string, Num>; mgt14: string | null
  holders: { who: string; before: number; after: number; part: string; new: boolean }[]; rows: { to: number; who: string; folio: string; shares: number; nos: string; cert: string }[]; facts: string[][]; pattern: string[][]
  words: Record<PlacePart, Words>; meetings: Record<PlacePart, { id: number; on: string; no: string; held: boolean }[]>; forms: Form[]; certs: { key: string; by: string; done: { srn: string; on: string } | null } | null; certificates: { no: string; cls: string; who: string; shares: number; nos: string }[]
  later: string[][]; book: { on: string; each: Num } | null; years: YearNums[]; stamp: Num | null; people: Person[]; holder_ids: number[]; classes: { name: string; face: Num }[]; kept: { key: string; name: string; files: Paper[] }[]
}
