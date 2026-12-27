import { Link, useLocation } from 'react-router-dom'
import { itemOf } from '@/lib/menu'
import { cn } from '@/lib/utils'

/** The parts of the page one is on, as in the menu. */
export function PageTabs() {
  const { pathname } = useLocation()
  const tabs = itemOf(pathname)?.tabs
  if (!tabs) return null
  return (
    <nav aria-label="Parts of this page" className="flex gap-1 overflow-x-auto border-b border-border">
      {tabs.map((t) => (
        <Link key={t.to} to={t.to} aria-current={pathname === t.to ? 'page' : undefined}
          className={cn('-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm font-medium', pathname === t.to ? 'border-primary text-primary' : 'border-transparent text-muted-foreground hover:text-foreground')}>{t.label}</Link>
      ))}
    </nav>
  )
}
