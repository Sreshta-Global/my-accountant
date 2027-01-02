import type { Edit, Gone, Paper, Person } from './roc'
import type { Check, Doc, YearMeeting } from './rocYear'

export type TransferRow = { delete: Gone; id: number; client: number; name: string; small: boolean; how: string; shares: string; giver: string; to: string; came: string | null; decided: string | null; text: string; by: string | null; late: boolean; open: boolean }
export type TransferList = { transfers: TransferRow[]; companies: { id: number; name: string; can: boolean }[] }
export type FairIn = { on: string | null; a: string; b: string; c: string; d: string; l: string }
export type Deal = {
  how: 'transfer' | 'gift' | 'transmission'; cls: string; giver: number | null; to: number | null; shares: number | string | null; nos: string; price: string | null; endorse: boolean; by: number | null; abroad: 'yes' | 'no' | null; relation: string
  offer: 'yes' | 'no' | null; article: string; offer_on: string | null; reply_by: string | null; replied_on: string | null; sh4_date: string | null; sh4_received: string | null; stamp: string | null; stamp_how: string | null; stamp_no: string; witness: string
  died_on: string | null; claim_on: string | null; claims_as: 'nominee' | 'executor' | 'heir' | null; proof: string; board: 'approve' | 'refuse'; reason: string; refuse_article: string; fair: FairIn | null
}
export type Transfer = {
  edited: Edit | null; delete: Gone; id: number; client: number; name: string; small: boolean; title: string; how: string; deal: Deal; can: { prepare: boolean; approve: boolean }; decided: 'approved' | 'refused' | null; decided_on: string | null; locked: boolean; event: number | null; given: string | null; certs_by: string | null; cancelled: string | null
  numbers: { nos: string; cert: string; rest: Record<string, string>; old: string[]; folio: string }; stamp: string | null; fair: { net: string; pe: string; pv: string; each: string; whole: string; price: string | null; gap: string | null } | null; accounts: { fy: string; on: string; a: string; l: string; split: boolean } | null
  state: { text: string; by: string | null; late: boolean; open: boolean }; steps: { text: string; done: boolean; note: string; by: string | null; tab: string; late: boolean }[]; checks: Check[]; papers: Doc[]; holders: [string, number, number, string][]
  certs: { no: string; cls: string; who: string; shares: number; nos: string; ended: string | null }[]
  meeting: (YearMeeting & { item: number; told: { title: string; minutes: string; resolution: string }; result: string; papers: Omit<Doc, 'group'>[]; ready: boolean; notice_on: string | null }) | null
  words: { title: string; minutes: string; resolution: string }; meetings: { id: number; on: string; no: string; held: boolean }[]; people: Person[]; directors: number[]; classes: string[]; kept: { key: string; name: string; files: Paper[] }[]
}
