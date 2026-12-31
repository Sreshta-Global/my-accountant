import type { ReactNode } from 'react'
import { useMutation } from '@tanstack/react-query'
import { Upload } from 'lucide-react'
import { useRef } from 'react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { monthList, monthName, usePayMonth, usePayroll } from '@/lib/payroll'

export const TH = 'border-b border-border text-left text-xs text-muted-foreground [&>th]:px-3 [&>th]:py-2.5 [&>th]:font-medium [&>th]:align-bottom'
export const n = (v: number) => v.toLocaleString('en-IN')

export function Head({ title, about, children }: { title: ReactNode; about?: ReactNode; children?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3">
      <div><h1 className="text-xl font-semibold">{title}</h1>{about && <p className="text-sm text-muted-foreground">{about}</p>}</div>
      <div className="flex flex-wrap items-center gap-2">{children}</div>
    </div>
  )
}

export function MonthPick() {
  const [month, set] = usePayMonth()
  return <Select className="w-44" aria-label="Month" value={month} onChange={(e) => set(e.target.value)}>{monthList().map((m) => <option key={m} value={m}>{monthName(m)}</option>)}</Select>
}

export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => (
  <Card><CardContent className="space-y-2 p-8 text-center"><p className="font-medium">{title}</p><div className="text-sm text-muted-foreground">{children}</div></CardContent></Card>
)

/** Salaries are private: without the Payroll permission of the company, nothing of it is shown. */
export function PayrollOf({ children }: { children: ReactNode }) {
  const { client, view } = usePayroll()
  if (!client) return <Empty title="No client yet">Add the client first, under Clients.</Empty>
  if (!view) return <Empty title={`You can't open the payroll of ${client.name}`}>A firm admin gives the Payroll permission under Admin, for each person and company.</Empty>
  return <>{children}</>
}

export function UploadButton({ url, onDone, label = 'Upload Excel' }: { url: string; onDone: (r: any) => void; label?: string }) {
  const ref = useRef<HTMLInputElement>(null)
  const go = useMutation({ mutationFn: (f: File) => { const form = new FormData(); form.append('file', f); return api(url, { form }) }, onSuccess: onDone })
  return {
    button: <><input ref={ref} type="file" accept=".xlsx" className="hidden" aria-label={label} onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) go.mutate(f) }} />
      <Button variant="outline" disabled={go.isPending} onClick={() => ref.current?.click()}><Upload className="h-4 w-4" /> {go.isPending ? 'Reading…' : label}</Button></>,
    error: go.error as Error | null,
  }
}

export const Said = ({ text }: { text: string }) => (text ? <p role="status" className="rounded-md border border-success/30 bg-success/5 px-3 py-2 text-sm">{text}</p> : null)
export const Refused = ({ e }: { e: Error | null | undefined }) => (e ? <div role="alert" className="space-y-0.5 rounded-md border border-danger/30 bg-danger/5 px-3 py-2 text-sm text-danger">{e.message.split(' · ').map((t, i) => <p key={i}>{t}</p>)}</div> : null)
