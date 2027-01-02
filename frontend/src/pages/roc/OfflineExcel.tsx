import { useMutation } from '@tanstack/react-query'
import { Download, Upload } from 'lucide-react'
import { useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { api } from '@/lib/api'
import type { Offline, Year } from '@/lib/rocYear'
import { Refused } from '../payroll/shared'
import { Box } from './yearParts'

const save = (x: Offline) => {
  const bytes = Uint8Array.from(atob(x.zip), (c) => c.charCodeAt(0))
  const url = URL.createObjectURL(new Blob([bytes], { type: 'application/zip' }))
  const a = document.createElement('a')
  a.href = url
  a.download = x.name
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

/** MCA makes an Excel for each company and year. It is filled here and goes back to MCA by the user's own hand. */
export function OfflineExcel({ d, base, second }: { d: Year; base: string; second: string }) {
  const ref = useRef<HTMLInputElement>(null)
  const [got, setGot] = useState<Offline | null>(null)
  const fill = useMutation({
    mutationFn: (files: File[]) => { const form = new FormData(); files.forEach((f) => form.append('files', f)); return api<Offline>(`${base}/offline`, { method: 'POST', form }) },
    onMutate: () => setGot(null), onSuccess: setGot,
  })
  const small = second === 'MGT-7A'
  return <Box title="Fill MCA's offline Excel"><div className="space-y-4 text-sm">
    <ol className="list-decimal space-y-1 pl-5 text-muted-foreground">
      <li>On the MCA portal, save and submit the offline form of AOC-4{small && ' or MGT-7A'}, and download its zip.</li>
      <li>Upload the zip here as it came. Both forms can go together.</li>
      <li>Download the filled files. Open each in Excel, check it, type what is listed below, and save.</li>
      <li>Upload the Excel files on the same page of the MCA portal, then sign and pay there.</li>
    </ol>
    {!small && <p className="text-xs text-muted-foreground">MGT-7 of a company that is not small can't be filled here yet. AOC-4 can.</p>}
    {d.can.prepare && <><input ref={ref} type="file" multiple accept=".zip,.xlsx" className="hidden" aria-label="Files from MCA" onChange={(e) => { const f = [...(e.target.files ?? [])]; e.target.value = ''; if (f.length) fill.mutate(f) }} />
      <div className="flex flex-wrap gap-2"><Button variant={got ? 'outline' : 'default'} disabled={fill.isPending} onClick={() => ref.current?.click()}><Upload className="h-4 w-4" /> {fill.isPending ? 'Filling…' : got ? 'Upload again' : 'Upload the zip from MCA'}</Button>{got && <Button onClick={() => save(got)}><Download className="h-4 w-4" /> Download the filled files</Button>}</div></>}
    <Refused e={fill.error as Error | null} />
    {got && <div className="space-y-4" role="status">
      <p className="text-xs text-muted-foreground">MCA takes only the file it gave last. If you download a new zip from MCA, upload that one here again. Nothing of these files is kept in the app.</p>
      {got.forms.map((f) => <section key={f.form} className="rounded-md border border-border"><h3 className="flex flex-wrap items-center gap-2 border-b border-border px-4 py-2.5 font-semibold">{f.title} <Badge tone="high">{f.filled} filled</Badge>{f.left.length > 0 && <Badge tone="medium">{f.left.length} for you to type</Badge>}{f.differs.length > 0 && <Badge tone="low">{f.differs.length} different</Badge>}</h3>
        <div className="space-y-3 px-4 py-3">
          {f.differs.length > 0 && <Rows head="Not the same as in My Accountant. The MCA file was left as it is" rows={f.differs.map((x) => [x.cell, x.what, `MCA has ${x.mca}. My Accountant has ${x.app}.`])} />}
          {f.left.length > 0 && <Rows head="For you to type" rows={f.left.map((x) => [x.cell, x.what, `${x.why}.`])} />}
          {f.look.length > 0 && <div><p className="mb-1 text-xs font-semibold">To check</p><ul className="list-disc space-y-1 pl-5">{f.look.map((t) => <li key={t}>{t}</li>)}</ul></div>}
          {!f.differs.length && !f.left.length && !f.look.length && <p>Nothing is left. Check the file before you upload it.</p>}
        </div></section>)}
    </div>}
  </div></Box>
}

const Rows = ({ head, rows }: { head: string; rows: string[][] }) => <div className="overflow-x-auto"><p className="mb-1 text-xs font-semibold">{head}</p><table className="w-full"><thead><tr className="border-b border-border text-left text-xs text-muted-foreground [&>th]:py-1 [&>th]:pr-4 [&>th]:font-medium"><th className="w-16">Cell</th><th className="w-1/3">Detail</th><th>What to do</th></tr></thead><tbody className="divide-y divide-border">{rows.map((r, i) => <tr key={i} className="[&>td]:py-1.5 [&>td]:pr-4 [&>td]:align-top"><td className="tabular-nums text-muted-foreground">{r[0]}</td><td>{r[1]}</td><td>{r[2]}</td></tr>)}</tbody></table></div>
