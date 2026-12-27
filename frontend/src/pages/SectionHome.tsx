import { Link } from 'react-router-dom'
import { Card } from '@/components/ui/card'
import { SECTIONS } from '@/lib/menu'

/** The first page of Accounting, GST or Income Tax: what is in it. */
export function SectionHome({ to }: { to: string }) {
  const s = SECTIONS.find((x) => x.to === to)!
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div>
        <h1 className="text-xl font-semibold">{s.label}</h1>
        <p className="text-sm text-muted-foreground">{s.about}</p>
      </div>
      {s.groups.map((g, i) => (
        <section key={i} aria-label={g.under ?? s.label} className="space-y-2">
          {g.under && <h2 className="text-sm font-semibold">{g.under}</h2>}
          <Card>
            <ul className="divide-y divide-border">
              {g.items.map((x) => (
                <li key={x.to}>
                  <Link to={x.to} className="flex items-center gap-4 px-4 py-3.5 hover:bg-muted">
                    <x.icon className="h-5 w-5 shrink-0 text-primary" />
                    <span className="min-w-0 sm:flex sm:flex-1 sm:items-baseline sm:gap-4"><span className="block font-medium sm:w-44 sm:shrink-0">{x.label}</span><span className="block text-sm text-muted-foreground">{x.about}</span></span>
                  </Link>
                </li>
              ))}
            </ul>
          </Card>
        </section>
      ))}
    </div>
  )
}
