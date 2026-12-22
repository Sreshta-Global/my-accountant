import { useQuery } from '@tanstack/react-query'
import { BarChart3, ClipboardCheck, Eye, EyeOff, Landmark, ShieldCheck } from 'lucide-react'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api, setToken } from '@/lib/api'

// The firm's own logo when it has set one in Admin, otherwise Sreshta's (the product's maker).
const DEFAULT_LOGO = '/brand/sreshta-logo.svg'
const MARK = '/brand/my-accountant-mark.svg'

const FEATURES = [
  { icon: ClipboardCheck, title: 'Reconciliation', text: 'Billing, UPI, card and marketplace payouts matched to invoices.' },
  { icon: Landmark, title: 'Banking and bills', text: 'Entries suggested from your books and posted to Zoho or Tally.' },
  { icon: ShieldCheck, title: 'GST audit', text: 'Returns against books, ITC review, GSTR-9 and 9C.' },
  { icon: BarChart3, title: 'Financial statements', text: 'Schedule III statements, notes and the fixed asset register.' },
]

export function LoginPage() {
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
      else {
        setToken(r.token)
        window.location.href = '/reco'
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
    <div className="flex min-h-screen bg-[#f7f4fd]">
      {/* Brand side: large screens only */}
      <aside className="relative hidden w-[46%] overflow-hidden bg-gradient-to-br from-[#2b1463] via-[#472596] to-[#6d43d6] text-white lg:flex lg:flex-col lg:justify-between lg:p-12 xl:p-16">
        <div aria-hidden className="pointer-events-none absolute -left-24 -top-24 h-96 w-96 rounded-full bg-[#a57efd]/30 blur-3xl" />
        <div aria-hidden className="pointer-events-none absolute -bottom-32 right-[-6rem] h-[28rem] w-[28rem] rounded-full bg-[#a57efd]/25 blur-3xl" />
        <div aria-hidden className="pointer-events-none absolute inset-0 opacity-[0.07]" style={{ backgroundImage: 'linear-gradient(#fff 1px, transparent 1px), linear-gradient(90deg, #fff 1px, transparent 1px)', backgroundSize: '44px 44px' }} />

        <div className="relative flex items-center gap-4">
          <img src={MARK} alt="" className="h-14 w-14 rounded-2xl shadow-lg shadow-black/20 ring-1 ring-white/25 xl:h-16 xl:w-16" />
          <div>
            <div className="text-3xl font-bold tracking-tight xl:text-4xl">My Accountant</div>
            <div className="text-sm text-white/70">by Sreshta Tax &amp; Accounting Services</div>
          </div>
        </div>

        <div className="relative max-w-lg space-y-8">
          <div className="space-y-3">
            <h2 className="text-4xl font-semibold leading-tight xl:text-[2.75rem]">Books, reconciled.<br /><span className="text-[#d9c8ff]">Compliance, on time.</span></h2>
            <p className="text-base text-white/75">One workspace for your team to prepare, review and post every client's accounts.</p>
          </div>
          <ul className="space-y-4">
            {FEATURES.map((f) => (
              <li key={f.title} className="flex gap-3">
                <span className="mt-0.5 grid h-9 w-9 shrink-0 place-items-center rounded-lg bg-white/10 ring-1 ring-white/20"><f.icon className="h-4.5 w-4.5" /></span>
                <span><span className="block text-sm font-semibold">{f.title}</span><span className="block text-sm text-white/70">{f.text}</span></span>
              </li>
            ))}
          </ul>
        </div>

        <p className="relative text-xs text-white/55">© {new Date().getFullYear()} Sreshta Business Finance Advisory LLP</p>
      </aside>

      {/* Sign-in side */}
      <main className="relative flex flex-1 items-center justify-center px-5 py-10 sm:px-8">
        <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 h-56 bg-gradient-to-b from-[#ece4ff] to-transparent lg:hidden" />
        <div className="relative w-full max-w-[400px]">
          <div className="mb-6 flex items-center justify-center gap-3 lg:hidden">
            <img src={MARK} alt="" className="h-12 w-12 rounded-xl shadow-md shadow-[#472596]/25" />
            <span className="text-[1.7rem] font-bold tracking-tight text-[#2b1463]">My Accountant</span>
          </div>
          <div className="rounded-2xl bg-white p-7 shadow-[0_20px_60px_-20px_rgba(71,37,150,0.35)] ring-1 ring-[#ebe5f7] sm:p-9">
            <div className="mb-7 flex flex-col items-center gap-4 text-center">
              <img src={logo} alt={name} className="h-14 w-auto max-w-[220px] object-contain sm:h-16" />
              <div>
                <h1 className="text-xl font-semibold text-[#1f1235]">Welcome back</h1>
                <p className="mt-1 text-sm text-[#6b6283]">Sign in to {name}</p>
              </div>
            </div>
            <form onSubmit={submit} className="space-y-4">
              <label className="block space-y-1.5">
                <span className="text-xs font-medium text-[#4a4160]">Email</span>
                <input className={input} type="email" autoComplete="username" placeholder="you@firm.com" value={email} onChange={(e) => setEmail(e.target.value)} required />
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
          <p className="mt-6 text-center text-xs text-[#8a81a0]">Trouble signing in? Ask your firm admin to reset your password.</p>
          <p className="mt-1 text-center text-xs text-[#a59cba] lg:hidden">© {new Date().getFullYear()} Sreshta Business Finance Advisory LLP</p>
        </div>
      </main>
    </div>
  )
}
