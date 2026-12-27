import { BarChart3, Boxes, Building2, Users, ClipboardCheck, ExternalLink, FileText, Landmark, ListTodo, LogOut, Plug, Receipt, ScrollText, Settings2, ShieldCheck, ShoppingCart, UserRoundCheck } from 'lucide-react'
import { NavLink, Outlet } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { SisterLogo } from '@/components/FirmLogos'
import { cn } from '@/lib/utils'
import { Select } from './ui/input'

const NAV: { to: string; label: string; icon: typeof BarChart3; soon?: boolean }[] = [
  { to: '/clients', label: 'Clients', icon: Users },
  { to: '/client-portal', label: 'Client login', icon: UserRoundCheck },
  { to: '/reco', label: 'Reconciliation', icon: ClipboardCheck },
  { to: '/banking', label: 'Banking', icon: Landmark },
  { to: '/bills', label: 'Bills', icon: Receipt },
  { to: '/sales', label: 'Sales', icon: ShoppingCart },
  { to: '/audit', label: 'Audit', icon: ShieldCheck },
  { to: '/statements', label: 'Financial statements', icon: BarChart3 },
  { to: '/fixed-assets', label: 'Fixed assets', icon: Boxes },
]

export function Layout() {
  const { me, client, org, setClientOrg, logout, loading } = useAuth()
  if (loading || !me) return <div className="p-8 text-sm text-muted-foreground">Loading…</div>
  const isAdmin = me.user.role !== 'member'
  const logo = me.firm.logo_url || (me.firm.slug === 'sreshta' ? '/brand/sreshta-logo.svg' : null)

  return (
    <div className="flex min-h-screen">
      <aside className="hidden w-56 shrink-0 flex-col border-r border-border bg-card md:flex">
        <div className="grid gap-4 border-b border-border px-4 py-3.5" title={me.firm.name}>
          {logo ? (
            <img src={logo} alt={me.firm.name} className="h-10 max-w-36 object-contain object-left" />
          ) : (
            <div className="flex items-center gap-2">
              <img src="/brand/my-accountant-mark.svg" alt="" className="h-7 w-7 rounded-md" />
              <span className="truncate text-sm font-semibold">{me.firm.name}</span>
            </div>
          )}
          <SisterLogo sister={me.firm.sister} className="h-auto w-44 max-w-full" />
        </div>
        <nav className="flex-1 space-y-0.5 p-2">
          {NAV.map((n) => (
            <NavLink
              key={n.to}
              to={n.to}
              className={({ isActive }) =>
                cn('flex items-center gap-2.5 rounded-md px-3 py-2 text-sm', isActive ? 'bg-primary/10 font-medium text-primary' : 'text-muted-foreground hover:bg-muted hover:text-foreground')
              }
            >
              <n.icon className="h-4 w-4" />
              <span className="flex-1">{n.label}</span>
              {n.soon && <span className="text-[10px] uppercase tracking-wide opacity-60">soon</span>}
            </NavLink>
          ))}
          <div className="my-2 border-t border-border" />
          {me.firm.tracker_url && (
            <a href={me.firm.tracker_url} target="_blank" rel="noopener noreferrer" className="flex items-center gap-2.5 rounded-md px-3 py-2 text-sm text-muted-foreground hover:bg-muted hover:text-foreground">
              <ListTodo className="h-4 w-4" /> <span className="flex-1">Work Tracker</span> <ExternalLink className="h-3.5 w-3.5 opacity-60" />
            </a>
          )}
          <NavLink to="/audit-log" className={({ isActive }) => cn('flex items-center gap-2.5 rounded-md px-3 py-2 text-sm', isActive ? 'bg-primary/10 font-medium text-primary' : 'text-muted-foreground hover:bg-muted')}>
            <ScrollText className="h-4 w-4" /> Audit log
          </NavLink>
          {isAdmin && (
            <NavLink to="/connect" className={({ isActive }) => cn('flex items-center gap-2.5 rounded-md px-3 py-2 text-sm', isActive ? 'bg-primary/10 font-medium text-primary' : 'text-muted-foreground hover:bg-muted')}>
              <Plug className="h-4 w-4" /> Connect
            </NavLink>
          )}
          {isAdmin && (
            <NavLink to="/admin" className={({ isActive }) => cn('flex items-center gap-2.5 rounded-md px-3 py-2 text-sm', isActive ? 'bg-primary/10 font-medium text-primary' : 'text-muted-foreground hover:bg-muted')}>
              <Settings2 className="h-4 w-4" /> Admin
            </NavLink>
          )}
        </nav>
        <div className="border-t border-border p-3 text-xs text-muted-foreground">
          <div className="truncate font-medium text-foreground">{me.user.name}</div>
          <div className="truncate">{me.user.email}</div>
          <button onClick={logout} className="mt-2 flex items-center gap-1 hover:text-foreground cursor-pointer"><LogOut className="h-3 w-3" /> Sign out</button>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex h-14 items-center gap-3 border-b border-border bg-card px-4">
          <Building2 className="h-4 w-4 text-muted-foreground" />
          {me.clients.length ? (
            <>
              <Select className="w-56" value={client?.id ?? ''} onChange={(e) => setClientOrg(Number(e.target.value))} aria-label="Client">
                {me.clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </Select>
              <Select className="w-64" value={org?.id ?? ''} onChange={(e) => client && setClientOrg(client.id, Number(e.target.value))} aria-label="Organisation">
                {client?.orgs.map((o) => (
                  <option key={o.id} value={o.id}>{o.name}{o.external_org_id ? ` · ${o.external_org_id}` : ''}</option>
                ))}
              </Select>
            </>
          ) : (
            <span className="text-sm text-muted-foreground">No clients yet{isAdmin ? ', add one in Admin' : ''}</span>
          )}
          <div className="ml-auto flex items-center gap-2 text-xs text-muted-foreground">
            <FileText className="h-3.5 w-3.5" /> Phase 1 pilot
          </div>
        </header>
        <main className="min-w-0 flex-1 p-4 md:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
