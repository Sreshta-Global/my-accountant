export type Person = { id: string; name: string; father: string; dob: string | null; gender: string; role: string; member: boolean; signs: boolean; pan: string; din: string; mobile: string; email: string; address: string }
export type Address = { unit: string; floor: string; building: string; road: string; locality: string; city: string; district: string; pin: string }
export type Details = {
  reg_type: string; entity: string; premises: string; agreement: string; legal_name: string; trade_name: string; pan: string; cin: string; email: string; mobile: string; state: string
  address: Address; start_on: string | null; reason: string; activity: string[]; goods: { code: string; name: string }[]; composition: string; casual_from: string | null; casual_to: string | null
  small_ok: boolean; owner_name: string; owner_father: string; owner_address: string; owner_relation: string; portion: string; area: string; since: string; people: Person[]
}
export type Choices = {
  types: Record<string, string>; entities: Record<string, string>; members: Record<string, string>; premises: Record<string, string>; agreements: Record<string, string>
  states: string[]; reasons: string[]; activities: string[]; composition: string[]; places?: Record<string, string>; looks?: Record<string, string>; papers?: Record<string, string>
}
export type Stage = 'details' | 'documents' | 'ready' | 'applied' | 'query' | 'done' | 'closed'
export type RegRow = { id: number; client_id: number; client: string; about: string; type: string | null; stage: Stage; now: string; next: string; handler: string | null; source: 'staff' | 'client' | 'tracker'; needed_by: string | null; can_delete: boolean; arn: string | null; tracker_url: string | null }
export type Found = { lines: { ok: boolean | null; text: string }[]; say: 'ok' | 'look' | 'none'; address: string }
export type RegFile = { id: number; filename: string; size: number; state: 'reading' | 'ready'; found: Found | null; from_client: boolean; from_tracker: boolean; at: string }
export type TrackerFile = { id: number; filename: string; label: string; size: number; state: 'new' | 'sorting' | 'aside'; locked: boolean; at: string; fits: number[] }
export type RegItem = {
  id: number; key: string; name: string; help: string | null; must: boolean; private: boolean; photo: boolean; upload: boolean; paper: 'noc' | 'undertaking' | 'resolution' | 'authority' | null
  off: boolean; own: boolean; status: 'missing' | 'check' | 'again' | 'ok'; reply: string | null; checked_by: string | null; locked: boolean
  letter: { html: string; lost: string[] } | null; draft_id: number | null; draft: 'drafting' | 'review' | 'approved' | null; sent_at: string | null; files: RegFile[]
}
export type Otp = { wanted: 'mobile' | 'email' | 'both'; until: string; mobile: string | null; email: string | null }
export type Reg = {
  id: number; client_id: number; client: string; title: string; about: string; type: string | null; stage: Stage; now: string; next: string; source: string; handler_id: number | null; handler: string | null
  needed_by: string | null; details: Details; filled: { details: Details; what: string[]; gaps: string[] } | null; rev: number; gaps: string[]; open_to_client: boolean; answered_at: string | null; confirmed: boolean; list_sent_at: string | null; items: RegItem[]; tracker_files: TrackerFile[]
  ready: number; needed: number; changed: { new: string[]; gone: string[]; other: string[] } | null; basis: string; login: boolean; address: string
  sheet: { title: string; note: string | null; rows: { label: string; value: string }[] }[]; otp: Otp | null; can_edit: boolean; can_delete: boolean; closed: boolean; closed_note: string | null; tracker_url: string | null; signs_by: string
  trn: string | null; arn: string | null; gstin: string | null; query_note: string | null; trn_on: string | null; arn_on: string | null; query_on: string | null; replied_on: string | null; gstin_on: string | null; bank_added_on: string | null
  trn_until: string | null; reply_by: string | null; bank_by: string | null
}
export type Rule = {
  key: string; name: string; help: string; entities: string[]; places: string[]; types: string[]; each: 'once' | 'member' | 'signatory' | 'person'; only_other: boolean; must: boolean; private: boolean
  photo: boolean; upload: boolean; paper: string | null; look: string[]; start: string | null; end: string | null
}
export type Rules = { items: Rule[]; own: boolean; noc: string; undertaking: string; basis: string; checked_on: string; checked_by: string | null; check_due: string; overdue: boolean; rev: number; fields: Record<string, string>; choices: Choices }

export const TONE: Record<Stage, 'info' | 'medium' | 'high' | 'low' | 'neutral'> = { details: 'info', documents: 'medium', ready: 'info', applied: 'neutral', query: 'low', done: 'high', closed: 'neutral' }

/** What the client sees in their login. */
export type PReg = {
  id: number; title: string; stage: number; todo: string[]; needed_by: string | null; questions: { details: Details; rev: number; answered: boolean } | null
  otp: { wanted: Otp['wanted']; until: string; mobile: boolean; email: boolean } | null
  items: { id: number; name: string; help: string | null; must: boolean; photo: boolean; paper: string | null; status: RegItem['status']; reply: string | null; files: { id: number; filename: string; size: number }[] }[]
  arn: string | null; arn_on: string | null; gstin: string | null; choices?: Choices
}
export type PRegRow = { id: number; title: string; todo: number; otp: boolean; stage: number; gstin: string | null }
