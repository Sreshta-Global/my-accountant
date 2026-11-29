import { useQuery, useQueryClient } from '@tanstack/react-query'
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'
import { api, getToken, setToken } from './api'
import type { ClientT, Me, Org } from './types'

type Ctx = {
  me: Me | undefined
  loading: boolean
  client: ClientT | undefined
  org: Org | undefined
  setClientOrg: (clientId: number, orgId?: number) => void
  can: (perm: string) => boolean
  logout: () => void
}
const AuthCtx = createContext<Ctx>(null as unknown as Ctx)
const SEL_KEY = 'ma_selection'

function readSel(): { c?: number; o?: number } {
  try {
    return JSON.parse(localStorage.getItem(SEL_KEY) ?? '{}')
  } catch {
    return {}
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const qc = useQueryClient()
  const { data: me, isLoading } = useQuery<Me>({ queryKey: ['me'], queryFn: () => api('/api/auth/me'), enabled: !!getToken(), retry: false })
  const [sel, setSel] = useState(readSel)

  const client = me?.clients.find((c) => c.id === sel.c) ?? me?.clients[0]
  const org = client?.orgs.find((o) => o.id === sel.o) ?? client?.orgs[0]

  useEffect(() => {
    const color = me?.firm.primary_color
    if (color) document.documentElement.style.setProperty('--brand', color)
    if (me) document.title = me.firm.name
  }, [me])

  const value = useMemo<Ctx>(
    () => ({
      me,
      loading: isLoading && !!getToken(),
      client,
      org,
      setClientOrg: (c, o) => {
        const next = { c, o }
        setSel(next)
        try {
          localStorage.setItem(SEL_KEY, JSON.stringify(next))
        } catch {
          /* ignore */
        }
      },
      can: (perm) => !!client?.permissions.includes(perm),
      logout: () => {
        setToken(null)
        qc.clear()
        window.location.href = '/login'
      },
    }),
    [me, isLoading, client, org, qc],
  )
  return <AuthCtx.Provider value={value}>{children}</AuthCtx.Provider>
}

export const useAuth = () => useContext(AuthCtx)
