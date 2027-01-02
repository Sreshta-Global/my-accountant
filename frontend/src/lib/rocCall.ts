import type { Gone, Person } from './roc'
import type { Placement } from './rocPlace'
import type { SeatMeeting } from './rocSeat'

type Num = number | string
export type CallRow = { delete: Gone; id: number; client: number; name: string; what: string; how: string; each: Num | null; left: Num; owing: string[]; more: number; free: boolean; decide: boolean; late: boolean; overdue: boolean; text: string; by: string | null; open: boolean }
export type CallList = { calls: CallRow[]; companies: { id: number; name: string; can: boolean }[] }
export type CallPart = 'board' | 'warn' | 'take' | 'after'
export type CallIn = { why: 'call' | 'made' | 'fixed'; cls: string; now: Num | null; each: Num | null; name: string; made_on: string | null; pay_by: string | null; rate: Num; purpose: string; only: number[]; table_f: boolean; articles: Record<string, string>; read: boolean; bank: string; by: number | null }
export type Went = { who: number; on: string; how: string; ref: string; got: string | null }
export type Got = { who: number; on: string; amount: Num; interest: Num; ref: string }
export type Fate = { who: number; what: 'reissue' | 'keep' | 'cancel'; to: number | null; price: Num | null; paid: Num | null; on: string | null }
type Words = { title: string; note: string; minutes: string; resolution: string }
export type Call = Pick<Placement, 'delete' | 'edited' | 'id' | 'client' | 'name' | 'small' | 'title' | 'can' | 'locked' | 'cancelled' | 'state' | 'steps' | 'checks' | 'papers' | 'directors' | 'kept' | 'certificates'> & Record<CallPart, SeatMeeting | null> & {
  what: string; number: number; total: Num; face: Num | null; call: CallIn; main: 'board' | 'warn'; last: string | null; until: string | null; more: { on: string; until: string; meeting: number }[]; letters: Went[]; notices: Went[]; money: Got[]; fates: Fate[]
  marks: Partial<Record<CallPart | 'paid', 'passed' | 'lost'>>; fixed: boolean; past: Record<CallPart, boolean>; lines: { who: number; name: string; folio: string; shares: number; nos: string; due: Num; before: Num; came: Num; full: boolean; interest: Num; entered: boolean; taken: boolean; email: string }[]; owing: number[]; enter: number[]
  lost: { who: number; shares: number; nos: string; paid: Num; certs: string[] }[]; went: { who: number; what: string; to: number; name: string; shares: number; nos: string; cert: string }[]; holders: { who: string; before: number; after: number; part: string; gone: boolean }[]; interest: Record<string, Num>; floors: Record<string, Num | null>
  words: Record<CallPart, Words>; meetings: Record<CallPart, { id: number; on: string; no: string; held: boolean }[]>; certs: { no: string; name: string; shares: number; key: string; by: string; done: { on: string } | null }[]; articles: { key: string; what: string; usual: string }[]; part_paid: { cls: string; face: Num; paid: Num; shares: number; who: number[] }[]; people: Person[]
}
