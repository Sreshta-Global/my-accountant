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
  { art: RecoArt, tint: 'from-[#8b5cf6]/35', title: 'Reconciliation', text: 'Billing, UPI, card and payouts matched to invoices.' },
  { art: BankArt, tint: 'from-[#6366f1]/35', title: 'Banking and bills', text: 'Entries suggested from your books, posted in one go.' },
  { art: GstArt, tint: 'from-[#c084fc]/35', title: 'GST audit', text: 'Returns against books, ITC review, GSTR-9 and 9C.' },
  { art: FsArt, tint: 'from-[#a78bfa]/35', title: 'Financial statements', text: 'Schedule III statements, notes and fixed assets.' },
  { art: MarketArt, tint: 'from-[#e879f9]/30', title: 'Marketplace sales', text: 'Amazon, Flipkart, Myntra and Shopify, invoice to payout.' },
  { art: ConnectArt, tint: 'from-[#818cf8]/35', title: 'Zoho and Tally', text: 'Read and post straight to the books you already keep.' },
]

// What a client sees once signed in.
const FOR_CLIENTS = [
  { icon: CalendarCheck, title: 'Compliance', text: 'What is filed, what is due and what is needed from you.' },
  { icon: FolderUp, title: 'Documents', text: 'Send bills, statements and photos in your own folders.' },
  { icon: Landmark, title: 'Master Documents', text: 'Your certificates and registrations, always at hand.' },
  { icon: Share2, title: 'Share', text: 'Pass on a document by WhatsApp or email in a moment.' },
]

function Tile({ f, i, light = false }: { f: (typeof FEATURES)[number]; i: number; light?: boolean }) {
  return (
    <div className={`ma-in group rounded-2xl p-3 transition duration-300 hover:-translate-y-1 ${light ? 'bg-gradient-to-br from-[#6d43d6] to-[#3a1d86] text-white shadow-lg shadow-[#472596]/25' : `bg-gradient-to-br ${f.tint} to-white/5 ring-1 ring-white/15 hover:ring-white/35 hover:shadow-xl hover:shadow-black/20`}`} style={{ animationDelay: `${0.15 + i * 0.12}s` }}>
      <div className={light ? 'h-20' : 'h-14 xl:h-24'}><f.art /></div>
      <div className="mt-2 text-sm font-semibold">{f.title}</div>
      <div className={`text-xs leading-snug text-white/70 ${light ? '' : 'hidden xl:block'}`}>{f.text}</div>
    </div>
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
  const input = 'h-11 w-full rounded-lg border border-[#e4ddf5] bg-white px-3.5 text-sm text-[#1f1235] outline-none transition placeholder:text-[#a59cba] focus:border-[#7c55e8] focus:ring-4 focus:ring-[#a57efd]/20'

  return (
    <div className="flex min-h-screen overflow-x-hidden bg-[#f7f4fd]">
      {/* Brand side: large screens only */}
      <aside className="relative hidden w-[46%] overflow-hidden bg-gradient-to-br from-[#2b1463] via-[#472596] to-[#6d43d6] text-white lg:flex lg:flex-col lg:justify-between lg:gap-8 lg:p-10 xl:p-14">
        <div aria-hidden className="ma-blob pointer-events-none absolute -left-24 -top-24 h-96 w-96 rounded-full bg-[#a57efd]/30 blur-3xl" />
        <div aria-hidden className="ma-blob pointer-events-none absolute -bottom-32 right-[-6rem] h-[28rem] w-[28rem] rounded-full bg-[#c084fc]/25 blur-3xl" style={{ animationDelay: '-9s' }} />
        <div aria-hidden className="ma-blob pointer-events-none absolute left-1/3 top-1/2 h-72 w-72 rounded-full bg-[#6366f1]/20 blur-3xl" style={{ animationDelay: '-4s' }} />
        <div aria-hidden className="pointer-events-none absolute inset-0 opacity-[0.07]" style={{ backgroundImage: 'linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)', backgroundSize: '44px 44px' }} />

        <div className="relative flex items-center gap-4">
          <MarkArt className="h-14 w-14 rounded-2xl shadow-lg shadow-black/25 ring-1 ring-white/25 xl:h-16 xl:w-16" />
          <div>
            <div className="text-3xl font-bold tracking-tight xl:text-4xl">My Accountant</div>
            <div className="text-sm text-white/70">by Sreshta Tax &amp; Accounting Services</div>
          </div>
        </div>

        <div className="relative space-y-7">
          <div className="max-w-lg space-y-3">
            <h2 className="ma-in text-4xl font-semibold leading-tight xl:text-[2.75rem]">{client ? 'Your company,' : 'Books, reconciled.'}<br /><span className="text-[#d9c8ff]">{client ? 'all in one place.' : 'Compliance, on time.'}</span></h2>
            <p className="ma-in text-base text-white/75" style={{ animationDelay: '.08s' }}>{client ? 'See where your filings stand, send documents and keep your certificates at hand.' : "One workspace for your team to prepare, review and post every client's accounts."}</p>
          </div>
          {client ? (
            <div className="grid max-w-xl grid-cols-2 gap-3">
              {FOR_CLIENTS.map((f, i) => (
                <div key={f.title} className="ma-in rounded-2xl bg-white/10 p-4 ring-1 ring-white/15" style={{ animationDelay: `${0.15 + i * 0.12}s` }}>
                  <f.icon aria-hidden className="h-7 w-7 text-[#d9c8ff]" />
                  <div className="mt-3 font-semibold">{f.title}</div>
                  <div className="mt-0.5 text-sm leading-snug text-white/75">{f.text}</div>
                </div>
              ))}
            </div>
          ) : (
            <div className="grid grid-cols-3 gap-3">
              {FEATURES.map((f, i) => <Tile key={f.title} f={f} i={i} />)}
            </div>
          )}
        </div>

        <p className="relative text-xs text-white/55">© {new Date().getFullYear()} Sreshta Business Finance Advisory LLP</p>
      </aside>

      {/* Sign-in side */}
      <main className="relative flex min-w-0 flex-1 items-center justify-center px-5 py-10 sm:px-8">
        <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-56 bg-gradient-to-b from-[#ece4ff] to-transparent lg:hidden" />
        <div className="relative w-full min-w-0 max-w-[400px]">
          <div className="mb-6 flex items-center justify-center gap-3 lg:hidden">
            <MarkArt className="h-12 w-12 rounded-xl shadow-md shadow-[#472596]/25" />
            <span className="text-[1.7rem] font-bold tracking-tight text-[#2b1463]">My Accountant</span>
          </div>
          <div className="rounded-2xl bg-white p-7 shadow-[0_20px_60px_-20px_rgba(71,37,150,0.35)] ring-1 ring-[#ebe5f7] sm:p-9">
            <nav aria-label="Who is signing in" className="mb-7 grid grid-cols-2 gap-1 rounded-xl bg-[#f1ecfb] p-1 text-sm font-semibold">
              {[{ to: '/login', label: 'Staff login', on: !client }, { to: '/client', label: 'Client login', on: client }].map((t) => (
                <Link key={t.to} to={{ pathname: t.to, search: params.toString() }} aria-current={t.on ? 'page' : undefined} className={`grid min-h-11 place-items-center rounded-lg transition focus-visible:outline-3 focus-visible:outline-[#a57efd] ${t.on ? 'bg-white text-[#472596] shadow-sm' : 'text-[#6b6283] hover:text-[#472596]'}`}>{t.label}</Link>
              ))}
            </nav>
            <div className="mb-7 flex flex-col items-center gap-4 text-center">
              <img src={logo} alt={name} className="h-14 w-auto max-w-[220px] object-contain sm:h-16" />
              <div>
                <h1 className="text-xl font-semibold text-[#1f1235]">Welcome back</h1>
                <p className="mt-1 text-sm text-[#6b6283]">{client ? 'Sign in to see your company' : `Sign in to ${name}`}</p>
              </div>
            </div>
            <form onSubmit={submit} className="space-y-4">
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
          </div>
          <p className="mt-6 text-center text-xs text-[#8a81a0]">{client ? 'First time here, or forgot your password? Ask your accountant for a login link.' : 'Trouble signing in? Ask your firm admin.'}</p>
          {!client && <div className="ma-strip -mx-5 mt-8 flex snap-x snap-mandatory gap-3 overflow-x-auto px-5 pb-2 sm:-mx-8 sm:px-8 lg:hidden" aria-label="What My Accountant does">
            {FEATURES.map((f, i) => <div key={f.title} className="w-44 shrink-0 snap-start"><Tile f={f} i={i} light /></div>)}
          </div>}
          <p className="mt-4 text-center text-xs text-[#a59cba] lg:hidden">© {new Date().getFullYear()} Sreshta Business Finance Advisory LLP</p>
        </div>
      </main>
    </div>
  )
}
