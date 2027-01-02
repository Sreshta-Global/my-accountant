import type { Edit, Gone, Paper, Person } from './roc'
import type { Part, SeatMeeting } from './rocSeat'
import type { Check, Doc } from './rocYear'

export type Who = 'board' | 'members' | 'preference' | 'creditors' | 'debenture'
export type PassRow = {
  id: number | null; client: number; name: string; who: Who; title: string; sub: string; how: string; on: string | null; text: string; by: string | null; late: boolean
  open: boolean; passed: boolean; locked: boolean; draft: boolean; to: string; count: number; file?: boolean; delete?: Gone | null
}
export type PassList = { resolutions: PassRow[]; who: Record<Who, string>; tiles: { pass: number; file: number; sign: number; year: number }; companies: { id: number; name: string; can: boolean; incorporated: string | null }[] }
export type StandardRow = { key: string; group: string; who: Who; title: string; about: string; how: string[]; kind: string | null; need: string | null; text: string; note: string; minutes: string; changed: boolean; names: Record<string, string>; used: string[] }
export type Book = { rows: StandardRow[]; groups: Record<string, string>; who: Record<Who, string>; first: number; links: { title: string; about: string; to: string; who: Who[] }[]; can_change: boolean }

export type Ask = { key: string; label: string; kind: 'text' | 'long' | 'money' | 'number' | 'rate' | 'date' | 'person' | 'signers' | 'pick' | 'cls'; options: string[]; need: boolean; hint: string; default: string }
export type How = 'meeting' | 'circulation' | 'consent'
export type Res = {
  who: Who; key: string; how: How; cls: string; values: Record<string, string | number[] | null>; why: string; title: string | null; text: string | null
  kind: 'ordinary' | 'special'; section: string; interested: number[]; by: number | null
}
export type Vote = 'yes' | 'no' | 'meeting'
export type Circ = { no: string; sent_on: string | null; reply_by: string | null; why: string; replies: { who: number; vote: Vote; on: string }[] }
export type Holder = { name: string; folio: string; value: string; came: '' | 'person' | 'proxy'; by: string; vote: '' | 'yes' | 'no'; on: string | null }
export type Own = { on: string | null; start: string | null; end: string | null; place: string; notice_on: string | null; chair: string; said: string; first: string; second: string; holders: Holder[] }
export type Result = 'passed' | 'lost'
type Words = { title: string; note: string; minutes: string; resolution: string }
export type Pass = {
  edited: Edit | null; drift: boolean; delete: Gone; id: number; client: number; name: string; res: Res; title: string; who: string; unit: string; main: 'board' | 'general' | 'own'; asks: string | null; begins: string | null; own_words: boolean; ways: How[]; need: string | null
  can: { prepare: boolean; approve: boolean }; marks: Partial<Record<Part | 'own' | 'entry', Result>>; locked: boolean; cancelled: string | null; asked: Ask[]; text: string; standard: string; mine: boolean
  state: { text: string; by: string | null; late: boolean; open: boolean }; steps: { text: string; done: boolean; note: string; by: string | null; tab: string; late: boolean; tick: string }[]; checks: Check[]; papers: Doc[]
  board: SeatMeeting | null; general: SeatMeeting | null; meetings: Record<Part, { id: number; on: string; no: string; held: boolean }[]>; words: { board: Words; general: Words | null }
  circ: Circ; own: Own; tally: { ok: boolean; text: string; need: string | number } | null; voters: { id: number; name: string; interested: boolean }[]; classes: { cls: string; issued: number; shares: number; face: string }[]
  forms: { title: string; what: string; rows: [string, string][]; ready: boolean; key: string; by: string; done: { srn: string; on: string } | null }[]; mgt14: boolean; todo: { key: string; text: string; by: string | null; done: boolean }[]
  effect: string; effect_on: string | null; entered: boolean; people: Person[]; directors: number[]; kept: { key: string; name: string; files: Paper[] }[]
}
export type SetRow = { id: number | null; title: string; about: string; left: string[]; mark: Result | null; last: string | null; text: string; after: { key: string; text: string; by: string | null; done: boolean; form: string | null }[]; delete: Gone | null }
export type PassSet = {
  id: number; client: number; name: string; first: boolean; incorporated: string; type: string; signed: boolean; can: { prepare: boolean; approve: boolean }; meeting: SeatMeeting; checks: Check[]; rows: SetRow[]
  dates: { text: string; by: string }[]; more: { key: string; title: string }[]
}
