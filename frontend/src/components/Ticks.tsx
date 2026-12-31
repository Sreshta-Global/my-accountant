import { Check, CheckCheck, CircleAlert, Clock } from 'lucide-react'
import type { Tick } from '@/lib/messages'
import { cn } from '@/lib/utils'

const SAYS: Record<Tick, string> = { wait: 'Sending', failed: 'Not sent', sent: 'Sent', delivered: 'Delivered', read: 'Read' }

/** How far one's own message got: one tick sent, two delivered, two green read. In a group, by everyone in it. */
export function Ticks({ tick, dark }: { tick?: Tick | null; /** on a dark bubble */ dark?: boolean }) {
  if (!tick) return null
  const I = { wait: Clock, failed: CircleAlert, sent: Check, delivered: CheckCheck, read: CheckCheck }[tick]
  return (
    <span role="img" aria-label={SAYS[tick]} title={SAYS[tick]} className={cn('inline-block shrink-0 align-[-3px]', dark ? tick === 'read' && 'text-[#6ff0a4]' : tick === 'failed' ? 'text-danger' : tick === 'read' ? 'text-[#11883f]' : 'text-dim')}>
      <I className={tick === 'wait' ? 'h-3.5 w-3.5' : 'h-4 w-4'} strokeWidth={2.5} />
    </span>
  )
}
