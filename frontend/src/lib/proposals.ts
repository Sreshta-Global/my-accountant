import type { Tone } from '@/components/ui/badge'

export type FeeKind = 'once' | 'month' | 'quarter' | 'year' | 'turnover' | 'employees'
export type Fee = { kind: FeeKind; amount: string; upto: string; each: string; setup: string; slabs: { to: number | null; rate: string }[]; note: string }
export type Scope = { name: string; often: string; lines: string[] }
export type SetupDoc = { name: string; help: string; when: 'now' | 'start'; groups: string[] }
export type Setup = { scope: Scope[]; fee: Fee; docs: SetupDoc[]; gives: string[]; days: number }
export type Kind = 'registration' | 'onetime' | 'recurring'
export type PService = { ref: string; kind: Kind; name: string; scope: Scope[]; fee: Fee; optional: boolean; waits: string; days: number; start: string | null; task: boolean }
export type PackLine = { key: string; name: string; on: string[]; task: string }
export type PackTask = { key: string; title: string; days: number; waits: string; due: 'days' | 'agm' | 'june30'; company: boolean }
export type Group = { key: string; name: string; lines: PackLine[]; tasks: PackTask[] }
export type Option = { key: string; name: string; about: string; fee: string; best: boolean; off: boolean }
export type Extra = { key: string; name: string; help: string; fee: string; many: boolean }
export type Pack = { set_id: number | null; name: string; options: Option[]; groups: Group[]; extras: Extra[]; note: string; excludes: string; docs: SetupDoc[]; gives: string[] }
export type Doc = { id: string; name: string; help: string; stage: string; need: string[]; ours: boolean; own: boolean }
export type Person = { tracker_id: number | null; name: string; entity: string; contact: string; mobile: string; email: string; address: string }
export type PData = {
  client: Person; pack: Pack | null; services: PService[]; docs: Doc[]; docs_off: string[]; docs_same: Record<string, string>; docs_apart: string[]; terms: string[]; remarks: string
  advance: 'none' | 'half' | 'full' | 'amount'; advance_amount: string; advance_year: boolean; gst_rate: string; valid_until: string | null; pages: { intro: boolean; scope: boolean; docs: boolean; payment: boolean }
}
export type Sums = { once: string; month: string; quarter: string; year: string; grows: boolean; advance: string; advance_gst: string; advance_total: string; advance_for: string; advance_parts: [string, string][]; once_gst: string; once_total: string }
export type Choice = { option: string; extras: Record<string, number>; services: string[] }
export type Status = 'draft' | 'sent' | 'opened' | 'expired' | 'accepted' | 'declined' | 'withdrawn'
export type Answer = { name: string; designation?: string; at: string; how?: string; staff?: string | null; reason?: string; version?: number; choice?: Choice }
export type Proposal = {
  id: number; number: string; entity_id: number; status: Status; rev: number; version: number; data: PData; sums: Record<string, Sums>; missing: string[]; names: Record<string, string>; changed: boolean
  alike: { a: string; b: string; a_name: string; b_name: string; pair: string; a_need: string[]; b_need: string[] }[]; sent_at: string | null; opened_at: string | null; answer: Answer | null; work: number
  tracker: { client: number | null; client_name?: string; made: boolean; add: object | null; problem?: string | null; progress?: { key: string; status: string; label: string; due: string | null }[] | null; waiting?: { title: string; due: string | null }[] } | null
}
export type Row = {
  id: number; number: string; client: string; new: boolean; entity_id: number; entity: string; for: string[]; status: Status; sent_at: string | null; opened_at: string | null; valid_until: string | null
  work: number; made: boolean; adding: boolean; problem: string | null; done: number; answer: { name: string; at: string; reason?: string } | null
}
export type TClient = { id: number; name: string; entity: string | null; contact: string | null; mobile: string | null; email: string | null; address: string | null }
export type SetupAll = {
  at: string | null; clients: TClient[]; entity_types: string[]; partners: { id: number; name: string }[]; staff: { id: number; name: string }[]
  services: { ref: string; kind: Kind; name: string; frequency: string | null; setup: Setup; own?: boolean; task?: boolean }[]; packages: { id: number; data: Pack }[]; entities: { id: number; name: string; prefix: string }[]
}

export const SETUP = '/api/proposal-setup'
export const STATUS: Record<Status, [string, Tone]> = { draft: ['Draft', 'neutral'], sent: ['Sent', 'medium'], opened: ['Opened', 'info'], expired: ['Expired', 'low'], accepted: ['Accepted', 'high'], declined: ['Declined', 'low'], withdrawn: ['Withdrawn', 'neutral'] }
export const KINDS: [Kind, string, string][] = [['recurring', 'Recurring', 'Recurring'], ['registration', 'Registrations', 'Registration'], ['onetime', 'One-time work', 'One time']]
/** The services as they are listed: the firm's own first, then the tracker's. */
export const grouped = (list: SetupAll['services'], find: string) => {
  const hit = list.filter((s) => s.name.toLowerCase().includes(find.trim().toLowerCase()))
  return [['own', 'Your own services', hit.filter((s) => s.own)] as const, ...KINDS.map(([k, t]) => [k, t, hit.filter((s) => !s.own && s.kind === k)] as const)].filter(([, , x]) => x.length)
}
export const FEES: [FeeKind, string][] = [['once', 'One time'], ['month', 'Every month'], ['quarter', 'Every quarter'], ['year', 'Every year'], ['turnover', 'By turnover'], ['employees', 'By number of employees']]

/** A key that nothing else in the list has. */
export const newKey = () => `n${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`
export const move = <T,>(list: T[], from: number, to: number) => {
  const out = [...list]
  out.splice(to, 0, ...out.splice(from, 1))
  return out
}
/** Work of a company that is still to be formed waits for it. */
export const former = (d: PData) => {
  const g = d.pack?.groups.find((x) => x.tasks.some((t) => t.company))
  const s = d.services.find((x) => x.kind !== 'recurring' && /incorporation/i.test(x.name))
  return g ? `grp:${g.key}` : s ? `svc:${s.ref}` : ''
}
export const linesOf = (p: { groups: { lines: { on: string[] }[] }[] }, option: string) => p.groups.flatMap((g) => g.lines).filter((x) => x.on.includes(option)).length

export type InvLine = { key: string; name: string; fee: string; per: FeeKind; advance: string; invoiced: string; sac: string }
export type InvoiceStart = {
  number: string; firm: string; gst_rate: string; advance: string; advance_kind: PData['advance']; advance_sac: string; lines: InvLine[]; org_id: number | null; next: string; today: string
  books: { org_id: number; client_id: number; name: string; provider: string; state: string | null }[]; customer: { name: string; gstin: string; place: string; found: boolean }; states: { code: string; name: string }[]
  invoices: { id: number; batch_id: number; client_id: number; org_id: number; number: string | null; date: string; total: string; status: 'draft' | 'approved' | 'skipped' | 'posted'; provider: string }[]
}
