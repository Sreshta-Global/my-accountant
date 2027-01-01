import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Download, FileText, FileUp, Trash2, TriangleAlert } from 'lucide-react'
import { useRef, useState } from 'react'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Label, Select } from '@/components/ui/input'
import { api, download } from '@/lib/api'
import { LETTER, usePayroll, type LetterKind, type OwnTemplate } from '@/lib/payroll'
import { Refused, TH } from './shared'

/** The company's own Word file for one kind of letter: upload, say what each word in brackets means, and use it. */
export function Template({ kind, t, touch }: { kind: LetterKind; t: OwnTemplate; touch: (v: boolean) => void }) {
  const { cid, prepare } = usePayroll()
  const qc = useQueryClient()
  const pick = useRef<HTMLInputElement>(null)
  const [mean, setMean] = useState<Record<string, string>>({})
  const [from, setFrom] = useState('')
  const url = `/api/payroll/clients/${cid}/letters-template/${kind}`
  const done = async () => { await qc.invalidateQueries({ predicate: (q) => ['pay-wording', 'pay-letter', 'pay-letters'].includes(String(q.queryKey[0])) }); setMean({}); touch(false) }
  const act = useMutation({ mutationFn: (f: () => Promise<unknown>) => f(), onSuccess: done })
  const take = useMutation({ mutationFn: ([path, name]: [string, string]) => download(`${url}/${path}`, name) })
  const say = (on: boolean) => act.mutate(() => api(url, { method: 'PUT', body: { on, meaning: mean } }))
  const f = t.file
  const others = t.others
  const get = (path: string, name: string) => take.mutate([path, name])
  const upload = <><input ref={pick} type="file" accept=".docx" className="hidden" aria-label="Word template" onChange={(e) => { const file = e.target.files?.[0]; e.target.value = ''; if (file) { const form = new FormData(); form.append('file', file); act.mutate(() => api(url, { form })) } }} />
    <Button variant={f ? 'outline' : 'default'} disabled={act.isPending} onClick={() => pick.current?.click()}><FileUp className="h-4 w-4" /> {act.isPending ? 'Please wait…' : f ? 'Upload a new one' : 'Upload our Word template'}</Button></>
  const ask = f?.marks.filter((m) => (mean[m.id] ?? m.meaning) === 'ask').length ?? 0
  return (
    <Card className="relative">
      <CardHeader><CardTitle>{f?.on ? 'This letter uses your own Word template' : 'Your own Word template'}</CardTitle>{f && <Badge tone={f.on ? 'high' : 'medium'}>{f.on ? 'In use' : 'Not in use yet'}</Badge>}</CardHeader>
      <CardContent className="space-y-4 text-sm">
        <Refused e={act.error ?? take.error} />
        {!f && <>
          <p>This letter uses the standard wording below. To use your own letter instead, put what changes for each person in brackets in Word, such as <b>{'{Name}'}</b> or <b>[Joining date]</b>, and upload the file. Your logo, letterhead and layout stay as they are. To use the logo kept under Clients, write <b>{'{Logo}'}</b> where it should come.</p>
          {prepare && <div className="flex flex-wrap items-end gap-2">{upload}<Button variant="outline" disabled={take.isPending} onClick={() => get('starter', `${LETTER[kind]} template.docx`)}><Download className="h-4 w-4" /> Get a sample to start from</Button></div>}
          {prepare && others.length > 0 && <div className="flex flex-wrap items-end gap-2"><div className="w-72 max-w-full"><Label>Or take the one of another company</Label><Select aria-label="Take the template of" value={from} onChange={(e) => setFrom(e.target.value)}><option value="">Choose a company</option>{others.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select></div>
            <Button variant="outline" disabled={!from || act.isPending} onClick={() => act.mutate(() => api(`${url}/copy`, { body: { client_id: Number(from) } }))}>Take it</Button></div>}
        </>}
        {f && <>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="mr-auto flex min-w-0 cursor-pointer items-center gap-1.5 text-left text-primary hover:underline" onClick={() => get('file', f.filename)}><FileText className="h-4 w-4 shrink-0" /><span className="break-all">{f.filename}</span></button>
            {prepare && <>{upload}<Button variant="ghost" disabled={act.isPending} onClick={() => { if (window.confirm('Remove this template? New letters go back to the standard wording. Letters already given stay as they are.')) act.mutate(() => api(url, { method: 'DELETE' })) }}><Trash2 className="h-4 w-4" /> Remove</Button></>}
          </div>
          <p>{f.on ? 'What fills each word in brackets:' : 'Check what each word in brackets means, then press Use this template.'}</p>
          <div className="relative overflow-x-auto rounded-md border border-border">
            <table className="w-full">
              <thead><tr className={TH}><th>In your file</th><th>Filled in with</th></tr></thead>
              <tbody className="divide-y divide-border">{f.marks.map((m) => <tr key={m.id} className="[&>td]:px-3 [&>td]:py-2">
                <td className="font-medium">{m.text}{m.times > 1 && <span className="ml-1.5 text-xs font-normal text-muted-foreground">{m.times} places</span>}</td>
                <td className="min-w-52"><Select aria-label={`${m.text} is`} disabled={!prepare} value={mean[m.id] ?? m.meaning} onChange={(e) => { touch(true); setMean({ ...mean, [m.id]: e.target.value }) }}>
                  <option value="ask">Typed in each letter</option><option value="keep">Leave it as it is, with its brackets</option><optgroup label="Filled in by the app">{t.options.map((o) => <option key={o.key} value={o.key}>{o.label}</option>)}</optgroup></Select></td></tr>)}</tbody>
            </table>
          </div>
          {ask > 0 && <p className="text-xs text-muted-foreground">{ask === 1 ? '1 word is' : `${ask} words are`} typed in each letter. Pay amounts come as figures, such as 25,000, without the ₹ sign.</p>}
          {f.not_found.length > 0 && <div className="flex gap-3 rounded-md border border-warning/40 bg-warning/10 px-4 py-3"><TriangleAlert className="mt-0.5 h-4 w-4 shrink-0 text-warning" /><div><p className="font-medium">The law asks a letter of appointment to say these too</p><p className="text-xs">No place for them was found in your file: {f.not_found.join(', ')}. Please also check that it speaks of PF, ESI and maternity benefit.</p></div></div>}
          {prepare && <div className="flex flex-wrap gap-2">
            <Button disabled={act.isPending || (f.on && !Object.keys(mean).length)} onClick={() => say(true)}>{f.on ? 'Save' : 'Use this template'}</Button>
            {f.on && <Button variant="outline" disabled={act.isPending} onClick={() => say(false)}>Use the standard wording instead</Button>}
          </div>}
        </>}
      </CardContent>
    </Card>
  )
}
