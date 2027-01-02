import { useQuery } from '@tanstack/react-query'
import { api } from './api'
import { useAuth } from './auth'

export type RocType = 'private_company' | 'opc' | 'llp'
export type Due = { key: string; rule: string; form: string; what: string; by: string; usual: boolean; event: number | null; done: { srn: string | null; on: string; by: string } | null; state: 'done' | 'overdue' | 'soon' | 'later' }
export type RocRow = { id: number; name: string; type: RocType; small: boolean; id_no: string; missing: number; overdue: number; soon: number; next: Due | null; drafts: number }
export type RocCompanies = { companies: RocRow[]; not_started: { id: number; name: string; type: RocType | null }[] }
export type Person = {
  id: number; name: string; folio: string | null; pan: string; used: boolean; kind: string; din: string; cin: string; father: string; dob: string; occupation: string; nationality: string; address: string; email: string; mobile: string
  former: string; joint: string; guardian: string; nominee: string; nominee_on: string; others: string
}
export type Paper = { id: number; name: string; by: string; at: string }
export type RocEvent = {
  id: number; kind: string; label: string; on: string; title: string; detail: string; data: Record<string, any>; source: 'app' | 'upload' | 'mca'; confirmed_by: string | null; confirmed_at: string | null
  cancelled_by: string | null; cancelled_at: string | null; cancel_reason: string | null; files: Paper[]
}
export type Missing = { text: string; person?: number; kind?: string; details?: boolean }
export type Register = { key: string; name: string; form: string; law: string; last: string | null; pages: Paper[]; lacks: number; unsigned: number }
type Num = number | string
export type Started = {
  started: true; can: { prepare: boolean; approve: boolean }; name: string; type: RocType; small: boolean; cin: string; incorporated: string; roc: string; office: string; email: string; phone: string; isin: string; signs_name: string; signs_as: string; office_now: string; mca: Mca | null
  people: Person[]; classes: { cls: string; face: Num; shares: number; issued: number }[]; paid_up: Num; holders: number; demat: boolean; paper: boolean
  certificates: { cls: string; no: string; who: number; on: string; nos: string; shares: number; why: string; ended: string | null; end_why: string }[]
  directors: { who: number; post: string; from: string; to: string | null; reason: string }[]
  partners: { who: number; since: string; left: string | null; reason: string; on: string; contribution: Num; share: Num; designated: boolean; form: string }[]
  declared: { on: string; who: number; owner: number; amount: Num; nature: string }[]; auditors: { on: string; name: string; frn: string; until: string }[]; offices: { on: string; address: string }[]; meetings: { on: string; type: string; fy: string | null; place: string; note: string }[]
  charges: { id: number; holder: string; on: string; amount: Num; property: string; charge_id: string; ended: string | null }[]; loans: { id: number; text: string; ended: string | null }[]; sbos: { who: number; to: string | null }[]
  events: RocEvent[]; missing: Missing[]; differs: string[]; dues: Due[]; registers: Register[]; kinds: { kind: string; label: string; date: string }[]; years: string[]
}
export type Suggest = { type: RocType | null; type_set: boolean; small: boolean; cin: string; office: string; email: string; phone: string; from: string[]; people: string[] }
export type RocRecord = Started | { started: false; name: string; suggest: Suggest; can: { prepare: boolean; approve: boolean } }
export type Preview = { data: Record<string, any>; heads: string[]; rows: string[][]; total: string[] | null; makes: string[]; checks: { ok: boolean; text: string }[]; todo: { form: string; by: string }[] }
export type RocList = { on: string; heads: string[]; rows: string[][]; total: string | null; who: number[] }
export type RocRules = { forms: { key: string; form: string; what: string; who: string; when: string; law: string; later: { fy: string; on: string; source: string }[] | null }[]; checked: { on: string; by?: string }; years: string[]; can_change: boolean }

export const TYPE: Record<RocType, string> = { private_company: 'Private company', opc: 'One person company (OPC)', llp: 'LLP' }
export const idLabel = (t: RocType) => (t === 'llp' ? 'LLPIN' : 'CIN')
export const inr = (v: Num) => Number(v).toLocaleString('en-IN', { maximumFractionDigits: 2 })
export const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}` }

/** The record of the company in the top bar. */
export function useRecord() {
  const { client } = useAuth()
  const q = useQuery<RocRecord>({ queryKey: ['roc', client?.id], queryFn: () => api(`/api/roc/clients/${client!.id}`), enabled: !!client })
  return { cid: client?.id ?? 0, client, data: q.data, error: q.error }
}
/** Whether a work is done, and whether this person may delete it. */
export type Edit = { by: string; at: string; why: string }
export type Gone = { done: boolean; may: boolean; reason: boolean }

/** What MCA had when it was last looked at. */
export type Mca = { name?: string; status?: string; class?: string; category?: string; authorised?: string; paid_up?: string; listed?: string; industry?: string; agm_on?: string; balance_on?: string; source?: string; as_on?: string; at: string; by: string }
export type McaDirector = { name: string; din: string; pan: string; post: string; from: string; to: string; person: number | null; state: 'new' | 'in' | 'left'; why: string; tick: boolean }
export type McaCharge = { charge_id: string; holder: string; address: string; on: string; changed: string; paid: string; amount: string; state: 'new' | 'in' | 'paid'; note: string; why: string; tick: boolean }
export type McaFound = {
  found: Omit<Mca, 'at' | 'by'> & { cin: string; name: string; directors: McaDirector[] | null; charges: McaCharge[] | null; left?: number | null; people_on?: string; incorporated?: string }
  rows: { key: string; label: string; mine: string; theirs: string; value: string; same: boolean; why: string; tick: boolean }[]
  started: boolean; same_name: boolean; client: string; notes: string[]; llp: boolean; refused: string; confirm: boolean; may: boolean; capital: { amount: string; on: string } | null
}
type KeyOf = { set: boolean; by: string | null; at: string | null }
export type McaKeys = { can_change: boolean; data_gov: KeyOf; verizol: KeyOf }
