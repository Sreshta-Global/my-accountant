import { useQuery } from '@tanstack/react-query'
import { Check, Eye, EyeOff, ShieldCheck } from 'lucide-react'
import { MarkArt } from '@/components/LoginArt'
import { useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { api, setPortalToken, setToken } from '@/lib/api'
import { takeNext } from '@/lib/next'

// The firm's own logo when it has set one in Admin, otherwise Sreshta's (the product's maker).
const DEFAULT_LOGO = '/brand/sreshta-logo.svg'

const PIC = '/brand/login/'

/** A phone around a picture of the client's screen. */
function Phone({ src, alt, className = '' }: { src: string; alt: string; className?: string }) {
  return (
    <div className={`overflow-hidden rounded-[1.9rem] border-[6px] border-[#1b1033] bg-white shadow-[0_24px_50px_-18px_rgba(43,20,99,0.55)] ${className}`}>
      <img src={PIC + src} alt={alt} className="block w-full" />
    </div>
  )
}

const TICKS = {
  easy: ['Opens on any phone or computer. Nothing to install.', 'Send photos, PDFs, Excel files or a whole folder at once.', 'One clear list of what we need, so fewer calls and reminders.'],
  expert: ['Our accountants prepare your books, GST, TDS and returns.', 'Each filing is reviewed before it is marked completed.', 'You always see whose turn it is: yours or ours.'],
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
        window.location.href = takeNext() ?? '/'
      }
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const logo = brand?.logo_url || DEFAULT_LOGO
  const name = brand?.name ?? 'My Accountant'
  const short = !brand?.slug || brand.slug === 'sreshta' ? 'Sreshta' : name // the product's maker goes by its first word
  const sister: { name: string; logo_url: string | null } | null = brand?.sister ?? null
  const input = 'h-11 w-full rounded-lg border border-[#e4ddf5] bg-white px-3.5 text-sm text-[#1f1235] outline-none transition placeholder:text-[#a59cba] focus:border-[#7c55e8] focus:ring-4 focus:ring-[#a57efd]/20'

  return (
    <div className="min-h-dvh overflow-x-clip bg-white text-[#1f1235]">
      <header className="mx-auto flex max-w-[1240px] flex-wrap items-center gap-x-5 gap-y-3 px-5 py-5 sm:px-8">
        <img src={logo} alt={name} className="h-10 w-auto max-w-[150px] object-contain sm:h-11 sm:max-w-[170px]" />
        {sister && (
          <>
            <span aria-hidden className="h-9 w-px shrink-0 bg-[#d8cdf0]" />
            {sister.logo_url ? <img src={sister.logo_url} alt={sister.name} className="h-auto w-[150px] object-contain sm:w-[210px]" /> : <span className="text-sm font-semibold">{sister.name}</span>}
          </>
        )}
        <span className="ml-auto hidden items-center gap-2.5 text-lg font-bold tracking-tight md:flex"><MarkArt animated={false} className="h-9 w-9" /> My Accountant</span>
      </header>

      <main>
        <section className="mx-auto grid max-w-[1240px] gap-x-14 gap-y-9 px-5 pb-16 pt-4 sm:px-8 lg:grid-cols-[minmax(0,1fr)_400px] lg:pt-8">
          <div className="lg:col-start-1">
            <h1 className="max-w-[20ch] text-balance text-[2.35rem] font-bold leading-[1.06] tracking-tight sm:text-5xl">Your accounts in expert hands, always in your sight</h1>
            <p className="mt-4 max-w-[56ch] text-[17px] leading-relaxed text-[#544a6b]">{short} takes care of your books, GST, TDS and returns. Sign in to see what is done, what is due and what we need from you.</p>
          </div>

          <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
            <div className="rounded-3xl bg-white p-6 shadow-[0_24px_70px_-20px_rgba(71,37,150,0.38)] ring-1 ring-[#e7dff7] sm:p-8">
              <nav aria-label="Who is signing in" className="mb-5 grid grid-cols-2 gap-1 rounded-xl bg-[#f1ecfb] p-1 text-sm font-semibold">
                {[{ to: '/login', label: 'Staff login', on: !client }, { to: '/client', label: 'Client login', on: client }].map((t) => (
                  <Link key={t.to} to={{ pathname: t.to, search: params.toString() }} aria-current={t.on ? 'page' : undefined} className={`grid min-h-11 place-items-center rounded-lg transition focus-visible:outline-3 focus-visible:outline-[#a57efd] ${t.on ? 'bg-white text-[#472596] shadow-sm' : 'text-[#6b6283] hover:text-[#472596]'}`}>{t.label}</Link>
                ))}
              </nav>
              <h2 className="mb-4 text-center text-lg font-semibold">{client ? 'Sign in to see your company' : 'Sign in to your workspace'}</h2>
              {!client && brand?.tracker_login && (
                <>
                  <Link to={{ pathname: '/work-tracker', search: params.toString() }} className="grid h-12 w-full place-items-center rounded-lg bg-gradient-to-r from-[#6d43d6] to-[#472596] text-sm font-semibold text-white shadow-md shadow-[#472596]/25 transition hover:brightness-110 focus:outline-none focus-visible:ring-4 focus-visible:ring-[#a57efd]/40">Sign in with Work Tracker</Link>
                  <p className="mt-2.5 text-center text-xs text-[#6b6283]">Use the same email and password as in Work Tracker.</p>
                  <div className="my-5 flex items-center gap-3 text-xs text-[#6b6283] before:h-px before:flex-1 before:bg-[#e4ddf5] after:h-px after:flex-1 after:bg-[#e4ddf5]">or, for firm admins and others with a login here</div>
                </>
              )}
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
                <button disabled={busy} className={`h-11 w-full cursor-pointer rounded-lg text-sm font-semibold transition ${!client && brand?.tracker_login ? 'bg-white text-[#472596] ring-1 ring-[#cbbcf0] hover:bg-[#f5f0ff]' : 'bg-gradient-to-r from-[#6d43d6] to-[#472596] text-white shadow-md shadow-[#472596]/25 hover:brightness-110'} focus:outline-none focus:ring-4 focus:ring-[#a57efd]/40 disabled:cursor-wait disabled:opacity-70`}>
                  {busy ? 'Signing in…' : 'Sign in'}
                </button>
              </form>
              <p className="mt-5 text-center text-xs text-[#6b6283]">{client ? 'First time here, or forgot your password? Ask your accountant for a login link.' : 'Trouble signing in? Ask your firm admin.'}</p>
            </div>
          </div>

          <div className="relative pb-6 pr-6 sm:pr-14 lg:col-start-1">
            <div className="overflow-hidden rounded-2xl border-[7px] border-[#1b1033] shadow-[0_30px_60px_-24px_rgba(43,20,99,0.55)]">
              <img src={PIC + 'home.webp'} alt="The client's home page: compliance completed this month, what is due next and the documents needed" className="block w-full" />
            </div>
            <Phone src="phone-documents.webp" alt="Sending bills from a phone" className="absolute bottom-0 right-0 w-[27%] min-w-[104px] !rounded-[1.4rem] !border-[4px] sm:!rounded-[1.9rem] sm:!border-[6px]" />
          </div>
        </section>

        <section className="bg-[#f5f0ff] py-16 sm:py-20">
          <div className="mx-auto max-w-[1240px] px-5 sm:px-8">
            <h2 className="max-w-[24ch] text-balance text-3xl font-bold leading-tight tracking-tight sm:text-4xl">Everything about your company, one sign-in away</h2>
            <div className="mt-9 grid gap-5 lg:grid-cols-5">
              <Card className="lg:col-span-3" title="Know what is filed and what is due" text="GST, TDS, income tax and more, month by month. If something is waiting, you see why.">
                <img src={PIC + 'compliance.webp'} alt="Compliance for each month, with what is pending and completed" className="mt-6 w-full rounded-tl-xl border-l border-t border-[#e7dff7]" />
              </Card>
              <Card className="lg:col-span-2" title="Send bills in seconds" text="Take a photo or drop a whole folder. You can see when we have received it.">
                <Phone src="phone-documents.webp" alt="Documents page on a phone, with Take photos and Upload files" className="mx-auto mt-6 h-[380px] w-[64%] max-w-[250px] !rounded-b-none !border-b-0" />
              </Card>
              <Card className="lg:col-span-2" title="Share with anyone in a tap" text="Send your GST certificate or PAN to a bank or a customer by WhatsApp or email.">
                <Phone src="phone-share.webp" alt="Sharing a document by WhatsApp or email" className="mx-auto mt-6 w-[64%] max-w-[250px] !rounded-b-none !border-b-0" />
              </Card>
              <Card className="lg:col-span-3" title="Certificates always at hand" text="Incorporation, GST, PAN, TAN and licences in one place, with their expiry dates.">
                <img src={PIC + 'master.webp'} alt="Master Documents: certificates and licences with their expiry dates" className="mt-6 w-full rounded-tl-xl border-l border-t border-[#e7dff7]" />
              </Card>
            </div>
          </div>
        </section>

        <section className="mx-auto max-w-[1240px] px-5 py-16 sm:px-8 sm:py-20">
          <h2 className="max-w-[20ch] text-3xl font-bold leading-tight tracking-tight sm:text-4xl">Easy technology, with experts behind it</h2>
          <div className="mt-9 grid gap-x-14 gap-y-10 md:grid-cols-2">
            {([['The app does the running around', TICKS.easy], ['Our people do the accounting', TICKS.expert]] as const).map(([h, list]) => (
              <div key={h}>
                <h3 className="text-xl font-semibold">{h}</h3>
                <ul className="mt-4 space-y-3 text-[17px] text-[#3f3557]">
                  {list.map((t) => <li key={t} className="flex gap-3"><Check aria-hidden className="mt-0.5 h-6 w-6 shrink-0 rounded-full bg-[#ece4ff] p-1 text-[#5a2fb8]" /> {t}</li>)}
                </ul>
              </div>
            ))}
          </div>
          <ol aria-label="How each filing moves" className="mt-12 grid grid-cols-2 gap-y-8 rounded-3xl bg-[#2b1463] px-6 py-8 text-white sm:grid-cols-4 sm:px-10">
            {['You send the papers', 'We prepare it', 'We review it', 'Filed, and you can see it'].map((t, i) => (
              <li key={t} className="relative pr-4">
                <span aria-hidden className={`absolute left-4 right-0 top-[7px] h-0.5 bg-white/25 ${i === 3 ? 'hidden' : i === 1 ? 'hidden sm:block' : ''}`} />
                <span aria-hidden className={`relative block h-4 w-4 rounded-full ${i === 3 ? 'bg-[#5fd39a]' : 'bg-[#ffb224]'}`} />
                <span className="mt-3 block text-[17px] font-semibold leading-snug">{t}</span>
              </li>
            ))}
          </ol>
          <p className="mt-8 flex gap-3 text-[#544a6b]"><ShieldCheck aria-hidden className="mt-0.5 h-5 w-5 shrink-0 text-[#5a2fb8]" /> Your files travel over an encrypted connection, and every sign-in and download is recorded. Owners and staff at your company can have separate logins.</p>
        </section>
      </main>

      <footer className="border-t border-[#ebe5f7]">
        <div className="mx-auto flex max-w-[1240px] flex-wrap justify-between gap-x-8 gap-y-2 px-5 py-6 text-sm text-[#6b6283] sm:px-8">
          <span>© {new Date().getFullYear()} Sreshta Business Finance Advisory LLP</span>
          <span>The pictures show a sample company.</span>
        </div>
      </footer>
    </div>
  )
}

function Card({ title, text, className = '', children }: { title: string; text: string; className?: string; children: React.ReactNode }) {
  return (
    <article className={`flex flex-col justify-between overflow-hidden rounded-3xl bg-white pl-6 pt-6 sm:pl-8 sm:pt-8 ${className}`}>
      <div className="pr-6 sm:pr-8"><h3 className="text-xl font-semibold">{title}</h3><p className="mt-1.5 max-w-[46ch] text-[#544a6b]">{text}</p></div>
      {children}
    </article>
  )
}
