import { useQuery } from '@tanstack/react-query'
import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { api, setToken } from '@/lib/api'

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

  return (
    <div className="grid min-h-screen place-items-center px-4" style={brand?.primary_color ? ({ '--brand': brand.primary_color } as React.CSSProperties) : undefined}>
      <Card className="w-full max-w-sm">
        <CardContent className="space-y-5 p-6">
          <div className="flex flex-col items-center gap-2 text-center">
            {brand?.logo_url ? (
              <img src={brand.logo_url} alt="" className="h-12 object-contain" />
            ) : (
              <div className="grid h-11 w-11 place-items-center rounded-lg bg-primary text-lg font-bold text-primary-foreground">{(brand?.name ?? 'M').slice(0, 1)}</div>
            )}
            <h1 className="text-lg font-semibold">{brand?.name ?? 'My Accountant'}</h1>
            <p className="text-xs text-muted-foreground">Sign in to continue</p>
          </div>
          <form onSubmit={submit} className="space-y-3">
            <div>
              <Label>Email</Label>
              <Input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required />
            </div>
            <div>
              <Label>Password</Label>
              <Input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
            </div>
            {needMfa && (
              <div>
                <Label>6-digit code from your authenticator app</Label>
                <Input inputMode="numeric" value={totp} onChange={(e) => setTotp(e.target.value)} autoFocus />
              </div>
            )}
            {err && <p className="text-sm text-danger">{err}</p>}
            <Button className="w-full" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'}</Button>
          </form>
        </CardContent>
      </Card>
    </div>
  )
}
