import type { HTMLAttributes } from 'react'
import { cn } from '@/lib/utils'

const tones = {
  neutral: 'bg-muted text-muted-foreground',
  high: 'bg-success/15 text-[oklch(0.42_0.12_150)]',
  medium: 'bg-warning/20 text-[oklch(0.45_0.1_70)]',
  low: 'bg-danger/12 text-danger',
  info: 'bg-primary/10 text-primary',
}
export type Tone = keyof typeof tones

export function Badge({ tone = 'neutral', className, ...p }: HTMLAttributes<HTMLSpanElement> & { tone?: Tone }) {
  return <span className={cn('inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium', tones[tone], className)} {...p} />
}
