import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { MarkArt } from '@/components/LoginArt'
import { api, getToken, setToken } from '@/lib/api'
import { takeNext } from '@/lib/next'

// Staff sign in with their work tracker login (backend app/signin.py). This page goes there with the hash of a secret kept in
// this tab, and gets back a code that works only with that secret. The code sits after the # so it is never written to a log.
const KEY = 'ma_tracker_secret'

const b64 = (b: Uint8Array) => btoa(String.fromCharCode(...b)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')

async function leave(firm: string) {
  const brand = await api(`/api/branding${firm ? `?firm=${encodeURIComponent(firm)}` : ''}`)
  if (!brand.tracker_login) throw new Error('Signing in with Work Tracker is not switched on for anyone yet.')
  const secret = b64(crypto.getRandomValues(new Uint8Array(32)))
  sessionStorage.setItem(KEY, secret)
  const hash = b64(new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(secret))))
  window.location.replace(`${brand.tracker_login}/my-accountant/sign-in?c=${hash}`)
}

export function TrackerSignInPage() {
  const [err, setErr] = useState('')
  const [mfa, setMfa] = useState(false)
  const [totp, setTotp] = useState('')
  const [busy, setBusy] = useState(false)
  const back = useRef<{ code: string; secret: string } | null>(null)
  const started = useRef(false)

  async function finish(totp?: string) {
    setErr('')
    setBusy(true)
    try {
      const r = await api('/api/auth/tracker', { body: { ...back.current, totp } })
      if (r.mfa_required) return setMfa(true)
      sessionStorage.removeItem(KEY)
      setToken(r.token)
      window.location.replace(takeNext() ?? '/')
    } catch (e: any) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  useEffect(() => {
    if (started.current) return
    started.current = true
    const code = new URLSearchParams(window.location.hash.slice(1)).get('code')
    if (code) {
      back.current = { code, secret: sessionStorage.getItem(KEY) ?? '' }
      window.history.replaceState(null, '', window.location.pathname)
      finish()
    } else if (getToken()) window.location.replace('/')
    else leave(new URLSearchParams(window.location.search).get('firm') ?? '').catch((e) => setErr(e.message))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  return (
    <main className="grid min-h-dvh place-items-center bg-[#f5f0ff] p-5 text-[#1f1235]">
      <div className="w-full max-w-sm rounded-3xl bg-white p-7 text-center shadow-[0_24px_70px_-20px_rgba(71,37,150,0.38)] ring-1 ring-[#e7dff7]">
        <MarkArt animated={!err && !mfa} className="mx-auto h-14 w-14" />
        {mfa ? (
          <form className="mt-4 space-y-3.5 text-left" onSubmit={(e) => { e.preventDefault(); finish(totp) }}>
            <label className="block space-y-1.5">
              <span className="text-xs font-medium text-[#4a4160]">6-digit code from your authenticator app</span>
              <input className="h-11 w-full rounded-lg border border-[#e4ddf5] px-3.5 text-sm tracking-[0.4em] outline-none focus:border-[#7c55e8] focus:ring-4 focus:ring-[#a57efd]/20" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={totp} onChange={(e) => setTotp(e.target.value)} autoFocus required />
            </label>
            <button disabled={busy} className="h-11 w-full cursor-pointer rounded-lg bg-[#472596] text-sm font-semibold text-white disabled:opacity-70">{busy ? 'Signing in…' : 'Sign in'}</button>
          </form>
        ) : !err && <p role="status" className="mt-4 text-sm font-medium">Signing you in with Work Tracker…</p>}
        {err && (
          <>
            <p role="alert" className="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700 ring-1 ring-red-100">{err}</p>
            <Link to="/login" className="mt-4 inline-block text-sm font-semibold text-[#472596] underline underline-offset-4">Back to the login page</Link>
          </>
        )}
      </div>
    </main>
  )
}
