import { cn } from '@/lib/utils'

export type Sister = { name: string; logo_url: string | null } | null
type Firm = { name: string; logo_url: string | null; sister?: Sister }

/** The sister firm's logo, or its name where no logo is set. Nothing when the firm has no sister firm. */
export function SisterLogo({ sister, className }: { sister?: Sister; className?: string }) {
  if (!sister) return null
  return sister.logo_url
    ? <img src={sister.logo_url} alt={sister.name} className={cn('object-contain', className)} />
    : <span className="text-sm font-semibold text-ink">{sister.name}</span>
}

/** The firm's logo with its sister firm's beside it. */
export function FirmLogos({ firm, className }: { firm?: Firm; className?: string }) {
  return (
    <div className={cn('flex min-w-0 items-center gap-5', className)}>
      <img src={firm?.logo_url || '/brand/sreshta-logo.svg'} alt={firm?.name ?? ''} className="h-9 max-w-28 shrink-0 object-contain" />
      {firm?.sister && <span aria-hidden className="h-8 w-px shrink-0 bg-hair" />}
      <SisterLogo sister={firm?.sister} className="h-auto w-40 min-w-0" />
    </div>
  )
}
