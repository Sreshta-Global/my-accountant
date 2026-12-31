import { ArrowLeft, AtSign, FolderInput, FolderOpen, Info, MoreHorizontal, Paperclip, Search, type LucideIcon } from 'lucide-react'
import { useRef, type ReactNode } from 'react'
import { KindTag } from '@/components/ChatParts'
import { Ticks } from '@/components/Ticks'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/lib/auth'
import type { Kind, Tick } from '@/lib/messages'

const KINDS: { kind: Kind; client: string | null; name: string; use: string; sees: string }[] = [
  { kind: 'direct', client: null, name: 'One person', use: 'A private word with one colleague.', sees: 'Only the two of you' },
  { kind: 'staff', client: null, name: 'Staff group', use: 'A team or a subject, such as the GST team.', sees: 'The people in the group' },
  { kind: 'client', client: 'client’s name', name: 'About a client', use: 'Discuss a client’s work inside the firm.', sees: 'Staff in the group and the reporting partner. Never the client' },
  { kind: 'shared', client: 'Client’s name', name: 'With a client', use: 'Talk to the client’s people in their client login.', sees: 'The client’s people and staff in the group, and the reporting partner' },
  { kind: 'whatsapp', client: 'client’s name', name: 'On WhatsApp', use: 'Talk to one person at the client on their WhatsApp.', sees: 'That person, and all staff with access to the client' },
]

const TICKS: [Tick, string][] = [
  ['sent', 'Sent. They have not got it yet.'],
  ['delivered', 'Delivered. In a group, everyone has got it.'],
  ['read', 'Read. In a group, everyone has read it.'],
  ['failed', 'Not sent (WhatsApp only). The reason is below the message, with “Send again”.'],
]

const Row = ({ icon: I, children }: { icon: LucideIcon; children: ReactNode }) => <li className="flex gap-3"><span className="grid h-7 w-7 shrink-0 place-items-center rounded-md bg-muted"><I aria-hidden className="h-4 w-4" /></span><span className="pt-0.5">{children}</span></li>
const B = ({ children }: { children: ReactNode }) => <b className="font-semibold">{children}</b>

/** How to use Messages, for the staff. What a button is called here must be what it is called on the screen. */
export function MessagesGuide({ onClose }: { onClose: () => void }) {
  const { me } = useAuth()
  const box = useRef<HTMLDivElement>(null)
  const parts: { title: string; body: ReactNode }[] = [
    {
      title: 'Start a conversation', body: (
        <>
          <p>Press <B>New</B>, choose the kind, then the people. The kind decides who can read it.</p>
          <ul className="divide-y divide-border rounded-lg border border-border">
            {KINDS.map((k) => (
              <li key={k.kind} className="grid gap-x-4 gap-y-1 px-4 py-3 sm:grid-cols-[1fr_13rem]">
                <div><span className="flex flex-wrap items-center gap-2"><B>{k.name}</B><KindTag kind={k.kind} client={k.client} /></span><span className="mt-0.5 block">{k.use}</span></div>
                <div className="text-[13px] text-muted-foreground"><span className="font-medium">Who sees it: </span>{k.sees}.</div>
              </li>
            ))}
          </ul>
          <p><B>Look at the bar on top before you write.</B> Purple means the client reads it in their login. Green means it goes to the client’s WhatsApp.</p>
        </>
      ),
    },
    {
      title: 'Write and send files', body: (
        <ul className="space-y-2.5">
          <Row icon={Paperclip}>Send a file from your computer or phone. You can also drag it in. Up to 10 files in one message.</Row>
          <Row icon={FolderOpen}>Send a file already in the client’s folder. It shows in chats about a client.</Row>
          <Row icon={AtSign}>In a group, type <B>@</B> and choose a name to point a message at one person.</Row>
          <Row icon={MoreHorizontal}>The three dots beside a message let you <B>Reply</B> to it or <B>Pin</B> it. On your own message you can <B>Correct</B> it for 15 minutes, or <B>Delete</B> it.</Row>
        </ul>
      ),
    },
    {
      title: 'What the ticks mean', body: (
        <ul className="space-y-2">{TICKS.map(([t, says]) => <li key={t} className="flex items-start gap-3"><span className="w-5 shrink-0 text-center"><Ticks tick={t} /></span>{says}</li>)}</ul>
      ),
    },
    {
      title: 'WhatsApp with clients', body: (
        <ul className="list-disc space-y-2 pl-5">
          <li>When a client writes to the office WhatsApp number, it shows here for all staff of that client.</li>
          <li>Your reply goes to their WhatsApp from the office number, with your name on top.</li>
          <li><B>You can write freely for 24 hours after the client’s last message.</B> The time left is in the green bar. After that, press <B>Choose a message</B> and send a ready message. When they reply, you can write freely again.</li>
          <li>To start a chat yourself, press <B>New</B>, then <B>On WhatsApp</B>. The person’s mobile number must be saved under Client login, Contacts.</li>
          <li>What is sent on WhatsApp cannot be corrected or deleted from here. Read it once before you send.</li>
          <li>Voice notes and videos are only mentioned here. Open them on the office phone.</li>
        </ul>
      ),
    },
    {
      title: 'Keep a file the client sent', body: (
        <ul className="space-y-2.5">
          <Row icon={FolderInput}>Press <B>Save to…</B> beside the file and choose the client’s folder, Master Documents, Bills or Sales. Bills and Sales read it like an uploaded file.</Row>
          <Row icon={FolderOpen}>Files that come on WhatsApp go to the client’s folder by themselves.</Row>
        </ul>
      ),
    },
    {
      title: 'Find an old message or file', body: (
        <ul className="space-y-2.5">
          <Row icon={Search}>Press <B>Search messages and files</B> and type a word or a file name. You can narrow it by client, person and time.</Row>
          <Row icon={Info}>Inside a chat, the panel on the right lists its people, pinned messages and files. On a small screen, press this button at the top.</Row>
        </ul>
      ),
    },
    ...(me?.user.role === 'firm_admin' ? [{
      title: 'For firm admins', body: (
        <ul className="list-disc space-y-2 pl-5">
          <li><B>A new WhatsApp number</B> is seen only by firm admins. Open it and choose the client, and that client’s staff see it from then on. If it is not a client, press <B>Not a client</B>.</li>
          <li><B>Ready messages</B> are under Connect, WhatsApp. WhatsApp must approve each one before staff can send it.</li>
          <li><B>To write to a client in their login</B>, their person must first have a login. Add it under Client login.</li>
        </ul>
      ),
    }] : []),
  ]
  return (
    <section aria-label="How to use Messages" className="flex min-w-0 flex-1 flex-col">
      <header className="flex items-center gap-3 border-b border-border px-3 py-2.5 md:px-6">
        <Button size="icon" variant="ghost" aria-label="Back to Messages" className="lg:hidden" onClick={onClose}><ArrowLeft className="h-4 w-4" /></Button>
        <h2 className="min-w-0 flex-1 truncate py-1.5 text-lg font-semibold">How to use Messages</h2>
        <Button variant="outline" className="hidden lg:inline-flex" onClick={onClose}>Close</Button>
      </header>
      <div ref={box} className="min-h-0 flex-1 overflow-y-auto px-4 pb-10 md:px-6">
        <div className="mx-auto max-w-3xl text-sm leading-relaxed">
          <nav aria-label="In this guide" className="flex flex-wrap gap-2 py-4">
            {parts.map((p, i) => <button key={p.title} onClick={() => box.current?.querySelector(`#guide-${i}`)?.scrollIntoView({ behavior: 'smooth' })} className="cursor-pointer rounded-full border border-border px-3 py-1 text-[13px] font-medium text-primary hover:bg-muted">{p.title}</button>)}
          </nav>
          {parts.map((p, i) => <section key={p.title} id={`guide-${i}`} className="space-y-3 border-t border-border py-5"><h3 className="text-base font-semibold">{p.title}</h3>{p.body}</section>)}
        </div>
      </div>
    </section>
  )
}
