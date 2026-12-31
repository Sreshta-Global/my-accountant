import { useMutation, useQueryClient } from '@tanstack/react-query'
import { ChevronDown, Mail, MessageCircle, MessagesSquare, Send } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { waNumber } from '@/components/ShareDoc'
import { Button } from '@/components/ui/button'
import { Input, Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import type { Reg } from '@/lib/registration'
import { cn } from '@/lib/utils'
import { Dialog, Problem } from '@/pages/Registrations'

type What = 'questions' | 'list' | 'letter' | 'again'
type How = 'login' | 'email' | 'whatsapp'
type Sent = { subject: string; text: string; contacts: { name: string; email: string | null; mobile: string | null }[]; group: string | null }

/** Shows something in the client's login, or opens an email or WhatsApp with the message ready. A person presses Send there. */
export function SendMenu({ r, what, item, label, outline }: { r: Reg; what: What; item?: { id: number; name: string }; label: string; outline?: boolean }) {
  const qc = useQueryClient()
  const box = useRef<HTMLDivElement>(null)
  const [open, setOpen] = useState(false)
  const [done, setDone] = useState('')
  const [msg, setMsg] = useState<(Sent & { how: How }) | null>(null)
  useEffect(() => {
    if (!open) return
    const out = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false) }
    const esc = (e: KeyboardEvent) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('pointerdown', out)
    document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('pointerdown', out); document.removeEventListener('keydown', esc) }
  }, [open])
  const go = useMutation({
    mutationFn: (how: How) => api<Sent>(`/api/registrations/${r.id}/send`, { body: { what, how, item_id: item?.id ?? null } }),
    onSuccess: (x, how) => {
      setOpen(false)
      if (how === 'login') setDone(x.group ? `Shown in their login, and written in “${x.group}”.` : 'Shown in their login.')
      else setMsg({ ...x, how })
      void qc.invalidateQueries({ queryKey: ['registration', r.id] })
    },
  })
  const row = (how: How, Icon: typeof Mail, text: string, off = false) => (
    <button type="button" disabled={off || go.isPending} onClick={() => { setDone(''); go.mutate(how) }} className="flex w-full cursor-pointer items-start gap-2.5 rounded px-3 py-2 text-left text-sm hover:bg-muted focus-visible:outline-2 focus-visible:outline-primary disabled:cursor-default disabled:opacity-60">
      <Icon className="mt-0.5 h-4 w-4 shrink-0" /><span>{text}{off && <span className="block text-xs text-muted-foreground">Nobody from this client has an admin login yet</span>}</span>
    </button>
  )
  return (
    <div ref={box} className="relative w-fit">
      <Button variant={outline ? 'outline' : 'default'} aria-expanded={open} onClick={() => setOpen(!open)}><Send className="h-4 w-4" /> {label} <ChevronDown className="h-4 w-4" /></Button>
      {open && <div className="absolute z-20 mt-1 w-64 rounded-lg border border-border bg-card p-1.5 shadow-lg max-sm:left-0 sm:right-0 lg:min-w-full">{row('email', Mail, 'Email')}{row('whatsapp', MessageCircle, 'WhatsApp')}{row('login', MessagesSquare, 'Client login and Messages', !r.login)}</div>}
      {done && <p role="status" className="mt-1.5 max-w-64 text-xs text-[oklch(0.42_0.12_150)]">{done}</p>}
      <Problem e={go.error} />
      {msg && <Message m={msg} r={r} what={what} item={item} close={() => setMsg(null)} />}
    </div>
  )
}

function Message({ m, r, what, item, close }: { m: Sent & { how: How }; r: Reg; what: What; item?: { id: number; name: string }; close: () => void }) {
  const wa = m.how === 'whatsapp'
  const known = m.contacts.filter((c) => (wa ? c.mobile : c.email))
  const [to, setTo] = useState((wa ? known[0]?.mobile : known[0]?.email) ?? '')
  const [text, setText] = useState(m.text)
  const number = wa ? waNumber(to) : null
  const bad = !!to.trim() && (wa ? !number : !/^\S+@\S+\.\S+$/.test(to.trim()))
  const href = wa ? `https://wa.me/${number ?? ''}?text=${encodeURIComponent(text)}` : `mailto:${encodeURIComponent(to.trim())}?subject=${encodeURIComponent(m.subject)}&body=${encodeURIComponent(text)}`
  const pdf = what === 'letter' ? `/api/registrations/items/${item!.id}/letter.pdf` : what === 'list' ? `/api/registrations/${r.id}/checklist.pdf` : null
  return (
    <Dialog title={wa ? 'Send by WhatsApp' : 'Send by email'} close={close}>
      <div className="space-y-4">
        {known.length > 0 && <div><Label>Contact</Label><Select aria-label="Contact" value={known.some((c) => (wa ? c.mobile : c.email) === to) ? to : ''} onChange={(e) => setTo(e.target.value)}><option value="">Someone else</option>{known.map((c, i) => <option key={i} value={(wa ? c.mobile : c.email) ?? ''}>{c.name}, {wa ? c.mobile : c.email}</option>)}</Select></div>}
        <div><Label>{wa ? 'Mobile number' : 'Email address'}</Label><Input aria-label={wa ? 'Mobile number' : 'Email address'} value={to} aria-invalid={bad} onChange={(e) => setTo(e.target.value)} placeholder={wa ? '10-digit mobile, or empty to choose in WhatsApp' : 'name@example.com'} />{bad && <p className="mt-1 text-xs text-danger">{wa ? 'Enter a 10-digit mobile number' : 'Check this address'}</p>}</div>
        <div><Label>Message</Label><textarea aria-label="Message" rows={10} value={text} onChange={(e) => setText(e.target.value)} className="w-full rounded-md border border-border bg-card px-3 py-2 text-sm outline-none focus:border-primary" /></div>
        {pdf && <p className="text-sm text-muted-foreground">{what === 'letter' ? 'Attach the letter: ' : 'You can also attach the list: '}<button type="button" className="cursor-pointer font-medium text-primary hover:underline" onClick={() => void download(pdf, what === 'letter' ? `${item!.name.replace(/,? signed$/, '')}.pdf` : 'GST registration documents.pdf')}>Download the PDF</button>, then add it to the {wa ? 'chat' : 'email'}.</p>}
        <div className="flex flex-wrap items-center gap-3"><a href={bad ? undefined : href} {...(wa ? { target: '_blank', rel: 'noopener noreferrer' } : {})} className={cn('inline-flex h-9 items-center rounded-md bg-primary px-4 text-sm font-medium text-primary-foreground hover:opacity-90 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-primary', bad && 'pointer-events-none opacity-50')}>{wa ? 'Open WhatsApp' : 'Open email'}</a><span className="text-xs text-muted-foreground">You press Send there.</span></div>
      </div>
    </Dialog>
  )
}
