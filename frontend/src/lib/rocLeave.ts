import type { Gone } from './roc'
import type { Appointment, Part } from './rocSeat'

export type LeaveRow = { delete: Gone; id: number; client: number; name: string; now: number; after: number | null; who: string; din: string; how: string; last: string | null; entered: boolean; form: boolean; text: string; by: string | null; late: boolean; open: boolean }
export type LeaveList = { leavings: LeaveRow[]; companies: { id: number; name: string; can: boolean }[] }
export type Leave = {
  how: string; who: number | null; by: number | null; letter_on: string | null; received_on: string | null; ends: string | null; reason: string; member: number | null; copy_on: string | null; reply: string | null; ground: string | null; since: string | null; article: string; named_by: string
  bank: string | null; portals: string | null; guarantee: string; loan: string
}
type Form = Omit<Appointment['forms'][number], 'part'> & { part: 'entry' | 'dir11'; need: string[] }
export type Leaving = Pick<Appointment, 'delete' | 'edited' | 'id' | 'client' | 'name' | 'small' | 'title' | 'how' | 'who' | 'can' | 'main' | 'asks' | 'locked' | 'cancelled' | 'state' | 'steps' | 'checks' | 'papers' | 'board' | 'general' | 'words' | 'meetings' | 'people' | 'kinds' | 'kept'> & {
  seat: Leave; free: boolean; marks: Partial<Record<Part | 'entry', 'passed' | 'lost'>>; last: string | null; few: boolean; lacks: string[]; directors: { who: string; post: string; since: string | null; leaves: boolean }[]; forms: Form[]
  sitting: number[]; holders: number[]; voters: { id: number; name: string; shares: number }[]; grounds: Record<string, string>; settle: { key: string; name: string; done: boolean; open: boolean }[]; report: string
}
