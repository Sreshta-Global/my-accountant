export type Area = 'gst' | 'income_tax' | 'roc' | 'other'
export type Status = 'drafting' | 'review' | 'approved'
export type NoticeT = {
  id: number; area: Area; act: string; name: string; number: string; dated: string; due_on: string; period: string | null; authority: string
  amount: number | null; status: string; handler: string | null
}
export type NoticeRow = NoticeT & { files: number; draft_id: number | null; draft: Status | null }
export type NoticeList = { connected: boolean; updated_at: string | null; notices: NoticeRow[] }
export type DFile = { source: string; id: number | null; name: string; from: string; picked: boolean; state: 'reading' | 'ready' | 'failed' | null; scanned: boolean; warning: string | null; removable: boolean }
export type Check = { key: string; kind: 'section' | 'rule' | 'notification' | 'judgment'; label: string; texts: string[]; in_notice: boolean; checked_by: string | null }
export type DraftT = {
  id: number; kind: string; /** the GST registration this paper is for */ registration: number | null; client_id: number; title: string; status: Status; note: string | null; facts: string; body: string; rev: number
  points: string[]; needed: { title: string; asked: boolean }[]; warnings: string[]; checks: Check[]; gaps: string[]
  notice: (NoticeT & { url: string | null }) | null; files: DFile[]; sent_by: string | null; approved_by: string | null; approved_at: string | null
  partner: string | null; can_approve: boolean; can_edit: boolean
}
export type Pack = {
  instructions: string; papers: string; parts: { title: string; id: number | null; text: string; scanned: boolean; warning: string | null }[]; one: boolean
  waiting: number; failed: string[]; hash: string; codes: { code: string; kind: string; value: string; times: number }[]; hidden: string[]; shown: string[]
  own: string | null; ready_made: string; cleared: boolean
}

export const AREA: Record<Area, string> = { gst: 'GST', income_tax: 'Income Tax', roc: 'ROC', other: 'Other' }
export const STATUS: Record<Status, { label: string; tone: 'info' | 'medium' | 'high' }> = {
  drafting: { label: 'Drafting', tone: 'info' }, review: { label: 'With partner', tone: 'medium' }, approved: { label: 'Approved', tone: 'high' },
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']
export const dmy = (v: string) => `${v.slice(8, 10)}-${MONTHS[Number(v.slice(5, 7)) - 1]}-${v.slice(0, 4)}`

/** Days to the due date, in words. */
export function left(due: string): { text: string; soon: boolean } {
  const now = new Date()
  const n = Math.round((Date.UTC(+due.slice(0, 4), +due.slice(5, 7) - 1, +due.slice(8, 10)) - Date.UTC(now.getFullYear(), now.getMonth(), now.getDate())) / 86_400_000)
  if (n < 0) return { text: n === -1 ? '1 day late' : `${-n} days late`, soon: true }
  return { text: n === 0 ? 'Due today' : n === 1 ? '1 day left' : `${n} days left`, soon: n <= 7 }
}

export function ago(v: string): string {
  const m = Math.floor((Date.now() - new Date(v).getTime()) / 60_000)
  if (m < 1) return 'Updated just now'
  if (m < 60) return `Updated ${m} minute${m === 1 ? '' : 's'} ago`
  return m < 1440 ? `Updated ${Math.floor(m / 60)} hour${m < 120 ? '' : 's'} ago` : `Updated on ${dmy(v)}`
}
