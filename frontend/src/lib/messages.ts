import { useQuery } from '@tanstack/react-query'
import { api } from './api'

/** Of one's own message: sent, delivered to everyone in the conversation, or read by everyone. On WhatsApp it may still be going, or have failed. */
export type Tick = 'wait' | 'sent' | 'delivered' | 'read' | 'failed'
/** shared: a client's own people are in it. client: about a client, among the staff. */
export type Kind = 'direct' | 'staff' | 'client' | 'shared' | 'whatsapp'
/** A client's person has a number below zero. waiting: has not opened the login yet. */
export type PersonT = { id: number; name: string; designation: string | null; client?: boolean; partner?: boolean; waiting?: boolean }
export type ChatRow = {
  id: number; kind: Kind; name: string; designation: string | null; client_id: number | null; client: string | null; joined: boolean; unread: number
  last: { by: string; from_client: boolean; mine: boolean; text: string; at: string; tick: Tick | null } | null; at: string
}
export type ChatFileT = { id: number; filename: string; size: number; saved_to: string[] }
export type Msg = {
  id: number; note: boolean; user: PersonT; mine: boolean; body: string; reply: { id: number; by: string; text: string } | null; files: ChatFileT[]
  mentions: number[]; at: string; edited: boolean; deleted: boolean; tick: Tick | null; pinned: boolean; can_edit: boolean; was: string | null
  /** WhatsApp: why it failed, or what can't be shown here */ wa_note?: string | null
}
export type MsgPage = { messages: Msg[]; older: number | null; newer: boolean; read: Record<string, number> }
export type ChatDetail = {
  id: number; kind: Kind; name: string; client_id: number | null; client: string | null; joined: boolean; manages: boolean
  /** until: how long one may write freely */ wa?: { number: string; until: string | null; last_in: string | null; options: { id: number; name: string }[]; connected: boolean } | null
  members: (PersonT & { read_id: number; off: boolean })[]
  pins: { id: number; text: string; by: string; at: string }[]
  files: (ChatFileT & { message_id: number; by: string; at: string })[]
}
export type Hit = { id: number; group_id: number; group: string; kind: Kind; client: string | null; by: PersonT; text: string; at: string; files: ChatFileT[] }

export const useUnread = () =>
  useQuery<{ count: number }>({ queryKey: ['chat-unread'], queryFn: () => api('/api/messages/unread'), refetchInterval: 20_000, retry: false }).data?.count ?? 0

const day = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime()
export function dayName(v: string) {
  const d = new Date(v), ago = Math.round((day(new Date()) - day(d)) / 864e5)
  if (ago === 0) return 'Today'
  if (ago === 1) return 'Yesterday'
  return d.toLocaleDateString('en-IN', { weekday: ago < 7 ? 'long' : undefined, day: 'numeric', month: 'short', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' })
}
export const time = (v: string) => new Date(v).toLocaleTimeString('en-IN', { hour: 'numeric', minute: '2-digit', hour12: true }).toUpperCase()
export const when = (v: string) => (dayName(v) === 'Today' ? time(v) : dayName(v))
export const initials = (n: string) => n.split(/\s+/).filter(Boolean).map((w) => w[0]).slice(0, 2).join('').toUpperCase()
export const size = (n: number) => (n < 1024 * 1024 ? `${Math.max(1, Math.round(n / 1024))} KB` : `${(n / 1024 / 1024).toFixed(1)} MB`)
