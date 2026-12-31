import { ArrowLeft, Building2, ChevronRight, ExternalLink, FileText, ListTodo, LogOut, Menu, MessagesSquare, Plug, ScrollText, Settings2, UserRoundCheck, Users, type LucideIcon } from 'lucide-react'
import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { useAuth } from '@/lib/auth'
import { SisterLogo } from '@/components/FirmLogos'
import { SECTIONS, itemOf, sectionOf } from '@/lib/menu'
import { useUnread } from '@/lib/messages'
import { cn } from '@/lib/utils'
import { Select } from './ui/input'

const FIRST = [
  { to: '/clients', label: 'Clients', icon: Users },
  { to: '/client-portal', label: 'Client login', icon: UserRoundCheck },
  { to: '/messages', label: 'Messages', icon: MessagesSquare },
]
const ROW = 'flex w-full items-center gap-2.5 rounded-md px-3 py-2 text-left text-sm'
const IDLE = 'text-muted-foreground hover:bg-muted hover:text-foreground'

function Row({ to, label, icon: Icon, count = 0, opens, on }: { to: string; label: string; icon: LucideIcon; count?: number; /** opens a menu of its own */ opens?: boolean; /** when its address alone doesn't tell */ on?: boolean }) {
  return (
    <NavLink to={to} className={({ isActive }) => cn(ROW, (on ?? isActive) ? 'bg-primary/10 font-medium text-primary' : IDLE)}>
      <Icon className="h-4 w-4 shrink-0" /> <span className="flex-1">{label}</span> <Count n={count} /> {opens && <ChevronRight className="h-4 w-4 opacity-60" />}
    </NavLink>
  )
}

const Count = ({ n, className }: { n: number; className?: string }) =>
  n > 0 ? <span aria-label={`${n} unread`} className={cn('min-w-5 rounded-full bg-primary px-1.5 text-center text-xs font-semibold leading-5 text-primary-foreground', className)}>{n > 99 ? '99+' : n}</span> : null

export function Layout() {
  const { me, client, org, setClientOrg, logout, loading } = useAuth()
  const unread = useUnread()
  const { pathname, key } = useLocation()
  const [menu, setMenu] = useState(false) // the menu on a phone
  const [main, setMain] = useState(false) // the main menu again, with a page of a section still open
  useEffect(() => { setMenu(false); setMain(false) }, [key])
  const here = itemOf(pathname)
  const section = main ? undefined : sectionOf(pathname)
  if (loading || !me) return <div className="p-8 text-sm text-muted-foreground">Loading…</div>
  const isAdmin = me.user.role !== 'member'
  const logo = me.firm.logo_url || (me.firm.slug === 'sreshta' ? '/brand/sreshta-logo.svg' : null)

  return (
    <div className="flex min-h-screen">
      {menu && <button aria-label="Close menu" className="fixed inset-0 z-30 bg-foreground/30 md:hidden" onClick={() => setMenu(false)} />}
      <aside className={cn('w-56 shrink-0 flex-col border-r border-border bg-card md:static md:flex', menu ? 'fixed inset-y-0 left-0 z-40 flex overflow-y-auto' : 'hidden')}>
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
        <nav aria-label={section ? section.label : 'Main menu'} className="flex-1 space-y-0.5 p-2">
          {section ? (
            <>
              <button type="button" className={cn(ROW, IDLE, 'cursor-pointer')} onClick={() => setMain(true)}><ArrowLeft className="h-4 w-4" /> Main menu</button>
              <NavLink to={section.to} end className={({ isActive }) => cn(ROW, 'mb-1 text-[15px] font-semibold', isActive ? 'bg-primary/10 text-primary' : 'text-foreground hover:bg-muted')}><section.icon className="h-4.5 w-4.5 text-primary" /> {section.label}</NavLink>
              {section.items.map((x) => <Row key={x.to} {...x} on={here === x} />)}
              <div className="my-2 border-t border-border" />
              <Row {...FIRST[2]} count={unread} />
            </>
          ) : (
            <>
              {FIRST.map((x) => <Row key={x.to} {...x} count={x.to === '/messages' ? unread : 0} />)}
              <div className="my-2 border-t border-border" />
              {SECTIONS.filter((x) => isAdmin || (!x.admin && (!x.perm || me.clients.some((c) => c.permissions.includes(x.perm!))))).map((x) => <Row key={x.to} to={x.to} label={x.label} icon={x.icon} opens />)}
              <div className="my-2 border-t border-border" />
              {me.firm.tracker_url && (
                <a href={me.firm.tracker_url} target="_blank" rel="noopener noreferrer" className={cn(ROW, IDLE)}>
                  <ListTodo className="h-4 w-4" /> <span className="flex-1">Work Tracker</span> <ExternalLink className="h-3.5 w-3.5 opacity-60" />
                </a>
              )}
              <Row to="/audit-log" label="Audit log" icon={ScrollText} />
              {isAdmin && <Row to="/connect" label="Connect" icon={Plug} />}
              {isAdmin && <Row to="/admin" label="Admin" icon={Settings2} />}
            </>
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
          <button aria-label="Menu" aria-expanded={menu} className="cursor-pointer p-1 md:hidden" onClick={() => setMenu(true)}><Menu className="h-5 w-5" /></button>
          <NavLink to="/messages" aria-label="Messages" className="relative mr-2 p-1 text-muted-foreground md:hidden"><MessagesSquare className="h-5 w-5" /><Count n={unread} className="absolute -right-2.5 -top-1.5" /></NavLink>
          <Building2 className="hidden h-4 w-4 text-muted-foreground md:block" />
          {me.clients.length ? (
            <>
              <Select className="w-56 min-w-0" value={client?.id ?? ''} onChange={(e) => setClientOrg(Number(e.target.value))} aria-label="Client">
                {me.clients.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
              </Select>
              {!(client?.orgs.length === 1 && client.orgs[0].books === null) && <Select className="hidden w-64 min-w-0 sm:block" value={org?.id ?? ''} onChange={(e) => client && setClientOrg(client.id, Number(e.target.value))} aria-label="Organisation">
                {client?.orgs.map((o) => (
                  <option key={o.id} value={o.id}>{o.name}{o.external_org_id ? ` · ${o.external_org_id}` : ''}</option>
                ))}
              </Select>}
            </>
          ) : (
            <span className="text-sm text-muted-foreground">No clients yet{isAdmin ? ', add one in Admin' : ''}</span>
          )}
          <div className="ml-auto hidden items-center gap-2 text-xs sm:flex text-muted-foreground">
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
