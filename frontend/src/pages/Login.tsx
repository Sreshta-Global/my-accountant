import { useQuery } from '@tanstack/react-query'
import { CalendarCheck, Eye, EyeOff, FolderUp, Landmark, Share2 } from 'lucide-react'
import { BankArt, ConnectArt, FsArt, GstArt, MarkArt, MarketArt, RecoArt } from '@/components/LoginArt'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, setPortalToken, setToken } from '@/lib/api'
import { takeNext } from '@/lib/next'

// The firm's own logo when it has set one in Admin, otherwise Sreshta's (the product's maker).
const DEFAULT_LOGO = '/brand/sreshta-logo.svg'

const FEATURES = [
  { art: RecoArt, title: 'Reconciliation', text: 'Billing, UPI, card and payouts matched to invoices.' },
  { art: BankArt, title: 'Banking and bills', text: 'Entries suggested from your books, posted in one go.' },
  { art: GstArt, title: 'GST audit', text: 'Returns against books, ITC review, GSTR-9 and 9C.' },
  { art: FsArt, title: 'Financial statements', text: 'Schedule III statements, notes and fixed assets.' },
  { art: MarketArt, title: 'Marketplace sales', text: 'Amazon, Flipkart, Myntra and Shopify, invoice to payout.' },
  { art: ConnectArt, title: 'Zoho and Tally', text: 'Read and post straight to the books you already keep.' },
]

// What a client sees once signed in.
const FOR_CLIENTS = [
  { icon: CalendarCheck, title: 'Compliance', text: 'What is filed, what is due and what is needed from you.' },
  { icon: FolderUp, title: 'Documents', text: 'Send bills, statements and photos in your own folders.' },
  { icon: Landmark, title: 'Master Documents', text: 'Your certificates and registrations, always at hand.' },
  { icon: Share2, title: 'Share', text: 'Pass on a document by WhatsApp or email in a moment.' },
]

function Feature({ i, title, text, children }: { i: number; title: string; text: string; children: React.ReactNode }) {
  return (
    <li className="ma-in w-40 shrink-0 snap-start rounded-2xl bg-white/[0.07] p-3 text-white ring-1 ring-white/12 lg:w-auto lg:shrink" style={{ animationDelay: `${0.15 + i * 0.08}s` }}>
      {children}
      <div className="mt-2 text-sm font-semibold">{title}</div>
      <div className="mt-0.5 text-xs leading-snug text-white/75">{text}</div>
    </li>
  )
}

/** One sign-in for everyone: the server knows who is staff and who is a client. /client is the page clients are sent to. */
export function LoginPage({ client = false }: { client?: boolean }) {
  const [params] = useSearchParams()
  const firm = params.get('firm') ?? ''
  const { data: brand } = useQuery({ queryKey: ['branding', firm], queryFn: () => api(`/api/branding${firm ? `?firm=${encodeURIComponent(firm)}` : ''}`) })
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [totp, setTotp] = useState('')
  const [needMfa, setNeedMfa] = useState(false)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [show, setShow] = useState(false)

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setErr('')
    setBusy(true)
    try {
      const r = await api('/api/auth/login', { body: { email, password, totp: totp || undefined } })
      if (r.mfa_required) setNeedMfa(true)
      else if (r.portal) {
        setPortalToken(r.token)
        window.location.href = '/portal'
      } else {
        setToken(r.token)
        window.location.href = takeNext() ?? '/reco'
      }
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const logo = brand?.logo_url || DEFAULT_LOGO
  const name = brand?.name ?? 'My Accountant'
  const sister: { name: string; logo_url: string | null } | null = brand?.sister ?? null
  const input = 'h-11 w-full rounded-lg border border-[#e4ddf5] bg-white px-3.5 text-sm text-[#1f1235] outline-none transition placeholder:text-[#a59cba] focus:border-[#7c55e8] focus:ring-4 focus:ring-[#a57efd]/20'

  return (
    <div className="relative flex min-h-dvh flex-col items-center justify-center gap-5 overflow-hidden bg-gradient-to-br from-[#2b1463] via-[#472596] to-[#6d43d6] px-4 py-5 sm:px-8">
      <div aria-hidden className="ma-blob pointer-events-none absolute -left-24 -top-24 h-96 w-96 rounded-full bg-[#a57efd]/30 blur-3xl" />
      <div aria-hidden className="ma-blob pointer-events-none absolute -bottom-32 right-[-6rem] h-[28rem] w-[28rem] rounded-full bg-[#c084fc]/25 blur-3xl" style={{ animationDelay: '-9s' }} />
      <div aria-hidden className="pointer-events-none absolute inset-0 opacity-[0.06]" style={{ backgroundImage: 'linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)', backgroundSize: '44px 44px' }} />

      <header className="relative flex items-center gap-3.5 text-white">
        <MarkArt className="h-12 w-12 rounded-xl shadow-lg shadow-black/25 ring-1 ring-white/25" />
        <div>
          <div className="text-2xl font-bold tracking-tight sm:text-3xl">My Accountant</div>
          <div className="text-sm text-white/75">{client ? 'Your company, all in one place' : 'Books reconciled, compliance on time'}</div>
        </div>
      </header>

      <main className="relative w-full max-w-[480px]">
        <div className="rounded-3xl bg-white p-6 shadow-[0_30px_80px_-20px_rgba(15,5,45,0.6)] sm:px-9 sm:py-7">
          <div className={`mb-6 flex items-center justify-center ${sister ? 'flex-col gap-4 sm:flex-row sm:gap-5' : ''}`}>
            <img src={logo} alt={name} className={`w-auto object-contain ${sister ? 'h-10 max-w-[150px]' : 'h-14 max-w-[220px]'}`} />
            {sister && (
              <>
                <span aria-hidden className="h-px w-24 shrink-0 bg-[#d8cdf0] sm:h-10 sm:w-px" />
                {sister.logo_url ? <img src={sister.logo_url} alt={sister.name} className="h-auto max-h-14 w-[204px] object-contain" /> : <span className="text-center text-sm font-semibold text-[#1f1235]">{sister.name}</span>}
              </>
            )}
          </div>
          <nav aria-label="Who is signing in" className="mb-5 grid grid-cols-2 gap-1 rounded-xl bg-[#f1ecfb] p-1 text-sm font-semibold">
            {[{ to: '/login', label: 'Staff login', on: !client }, { to: '/client', label: 'Client login', on: client }].map((t) => (
              <Link key={t.to} to={{ pathname: t.to, search: params.toString() }} aria-current={t.on ? 'page' : undefined} className={`grid min-h-11 place-items-center rounded-lg transition focus-visible:outline-3 focus-visible:outline-[#a57efd] ${t.on ? 'bg-white text-[#472596] shadow-sm' : 'text-[#6b6283] hover:text-[#472596]'}`}>{t.label}</Link>
            ))}
          </nav>
          <h1 className="mb-4 text-center text-lg font-semibold text-[#1f1235]">{client ? 'Sign in to see your company' : 'Sign in to your workspace'}</h1>
          <form onSubmit={submit} className="space-y-3.5">
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#4a4160]">Email</span>
              <input className={input} type="email" autoComplete="username" placeholder={client ? 'you@company.com' : 'you@firm.com'} value={email} onChange={(e) => setEmail(e.target.value)} required />
            </label>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#4a4160]">Password</span>
              <span className="relative block">
                <input className={`${input} pr-11`} type={show ? 'text' : 'password'} autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
                <button type="button" onClick={() => setShow(!show)} aria-label={show ? 'Hide password' : 'Show password'} className="absolute inset-y-0 right-0 grid w-11 cursor-pointer place-items-center rounded-r-lg text-[#8a81a0] hover:text-[#472596] focus:outline-none focus-visible:ring-2 focus-visible:ring-[#a57efd]">
                  {show ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </span>
            </label>
            {needMfa && (
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-[#4a4160]">6-digit code from your authenticator app</span>
                <input className={`${input} tracking-[0.4em]`} inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={totp} onChange={(e) => setTotp(e.target.value)} autoFocus />
              </label>
            )}
            {err && <p className="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 ring-1 ring-red-100">{err}</p>}
            <button disabled={busy} className="h-11 w-full cursor-pointer rounded-lg bg-gradient-to-r from-[#6d43d6] to-[#472596] text-sm font-semibold text-white shadow-md shadow-[#472596]/25 transition hover:brightness-110 focus:outline-none focus:ring-4 focus:ring-[#a57efd]/40 disabled:cursor-wait disabled:opacity-70">
              {busy ? 'Signing in…' : 'Sign in'}
            </button>
          </form>
          <p className="mt-5 text-center text-xs text-[#6b6283]">{client ? 'First time here, or forgot your password? Ask your accountant for a login link.' : 'Trouble signing in? Ask your firm admin.'}</p>
        </div>
      </main>

      <ul aria-label={client ? 'What you can do here' : 'What My Accountant does'} className={`ma-strip relative -mx-4 flex max-w-[100vw] snap-x scroll-px-4 gap-3 overflow-x-auto px-4 pb-1 lg:mx-0 lg:grid lg:w-full lg:overflow-visible lg:px-0 ${client ? 'lg:max-w-4xl lg:grid-cols-4' : 'lg:max-w-6xl lg:grid-cols-6'}`}>
        {client
          ? FOR_CLIENTS.map((f, i) => <Feature key={f.title} i={i} title={f.title} text={f.text}><f.icon aria-hidden className="h-6 w-6 text-[#d9c8ff]" /></Feature>)
          : FEATURES.map((f, i) => <Feature key={f.title} i={i} title={f.title} text={f.text}><div className="h-11"><f.art /></div></Feature>)}
      </ul>

      <p className="relative text-xs text-white/65">© {new Date().getFullYear()} Sreshta Business Finance Advisory LLP</p>
    </div>
  )
}
