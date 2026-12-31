import { useEffect } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { useAuth } from '@/lib/auth'
import { OpenNotice } from './Drafting'
import { OpenRegistration } from './Registrations'

// Links from other apps, such as the work tracker: /open#pan=AAAAA0000A&screen=tds, or client=12 where the other app knows the number here.
// The PAN sits after the # so that it is never sent to a server or written to its logs.
const SCREENS: Record<string, { to: string }> = {
  clients: { to: '/clients' },
  reco: { to: '/reco' },
  banking: { to: '/banking' },
  bills: { to: '/bills' },
  sales: { to: '/sales' },
  gst: { to: '/gst/checks' },
  returns: { to: '/gst/returns' },
  tds: { to: '/income-tax/tds' },
  statements: { to: '/statements' },
  'fixed-assets': { to: '/fixed-assets' },
  'client-login': { to: '/client-portal' },
}

/** /open#notice=5 or /open#registration=5: by its number in the work tracker. */
export function OpenPage() {
  const q = new URLSearchParams(useLocation().hash.slice(1))
  const notice = Number(q.get('notice')), registration = Number(q.get('registration'))
  return notice > 0 ? <OpenNotice notice={notice} /> : registration > 0 ? <OpenRegistration tracker={registration} /> : <OpenClient />
}

function OpenClient() {
  const { me, setClientOrg } = useAuth()
  const { hash } = useLocation()
  const navigate = useNavigate()
  const q = new URLSearchParams(hash.slice(1))
  const pan = (q.get('pan') ?? '').trim().toUpperCase()
  const screen = SCREENS[q.get('screen') ?? ''] ?? SCREENS.reco
  const id = Number(q.get('client')) || 0
  const found = (me?.clients ?? []).filter((c) => (id ? c.id === id : !!pan && c.pan === pan))

  const go = (id: number) => {
    setClientOrg(id)
    navigate(screen.to, { replace: true })
  }
  const only = found.length === 1 ? found[0].id : null
  useEffect(() => {
    if (only) go(only)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [only, hash])

  if (only) return null
  return (
    <Card className="mx-auto max-w-lg">
      <CardContent className="space-y-3 p-6 text-sm">
        {found.length > 1 ? (
          <>
            <p className="font-medium">More than one company here has the PAN {pan}. Which one?</p>
            <div className="flex flex-wrap gap-2">{found.map((c) => <Button key={c.id} size="sm" variant="outline" onClick={() => go(c.id)}>{c.name}</Button>)}</div>
          </>
        ) : (
          <>
            <p className="font-medium">{pan ? `No company with the PAN ${pan} is open to you here.` : id ? 'This company is not open to you here.' : 'This link does not say which client to open.'}</p>
            <p className="text-muted-foreground">{pan && 'It may not be added yet, its GSTIN may be missing, or you may not have been given access. A firm admin can check. '}<Link className="text-primary underline" to="/clients">See your clients</Link></p>
          </>
        )}
      </CardContent>
    </Card>
  )
}
