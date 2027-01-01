import { Download } from 'lucide-react'
import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { dmy } from '@/lib/drafting'
import { inr, useRecord, type Register, type Started } from '@/lib/roc'
import { Empty, Head, Refused } from '../payroll/shared'
import { AddPaper, ListOn, Papers, Table, Tabs, useSave } from './shared'

type Tab = 'registers' | 'certificates' | 'lists'

export function RocRegistersPage() {
  const { cid, client, data: d, error } = useRecord()
  if (!client) return <Empty title="No client yet">Add the client first, under Clients.</Empty>
  if (!d) return <div className="mx-auto max-w-6xl space-y-5"><Head title="Statutory registers" /><Refused e={error} /></div>
  if (!d.started) return <Empty title="The company record is not started yet">The registers are filled from it. <Link className="text-primary hover:underline" to="/roc/record">Start the company record</Link></Empty>
  return <Loaded key={cid} d={d} cid={cid} />
}

const now = (r: Register) => (!r.last ? <Badge>No entries</Badge> : r.lacks ? <Badge tone="medium">{r.lacks} {r.lacks === 1 ? 'person' : 'people'} with details missing</Badge> : r.unsigned ? <Badge tone="medium">Board signature pending</Badge> : <Badge tone="high">Up to date</Badge>)

function Loaded({ d, cid }: { d: Started; cid: number }) {
  const [tab, setTab] = useState<Tab>('registers')
  const get = useSave()
  const llp = d.type === 'llp'
  const tabs: [Tab, string][] = [['registers', 'Registers'], ...(llp ? [] : [['certificates', 'Share certificates'] as [Tab, string]]), ['lists', 'Lists and extracts']]
  const url = `/api/roc/clients/${cid}`
  const name = (i: number) => d.people.find((p) => p.id === i)?.name ?? ''
  const drafts = d.events.filter((e) => !e.confirmed_at).length
  return (
    <div className="mx-auto max-w-6xl space-y-5">
      <Head title="Statutory registers" about="Filled from the company record. Nothing is typed twice."><Button disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/registers/all.pdf`, name: `Statutory registers ${d.name}.zip` })}><Download className="h-4 w-4" /> All registers</Button></Head>
      <Tabs label="Parts of registers" tabs={tabs} at={tab} go={setTab} />
      <Refused e={get.error as Error | null} />
      {drafts > 0 && <p className="rounded-md border border-warning/40 bg-warning/10 px-4 py-2 text-sm">{drafts} {drafts === 1 ? 'change is' : 'changes are'} not confirmed yet, so not in the registers. <Link className="text-primary hover:underline" to="/roc/record?tab=history">See them</Link></p>}
      {tab === 'registers' && <>
        <Table heads={['Register', 'Under', 'Last entry', 'Now', '']} empty="" rows={d.registers.map((r) => [
          <><span className="font-medium">{r.name}</span><span className="block text-xs text-muted-foreground">{r.form}</span><Papers files={r.pages} canDrop={d.can.approve} /></>, r.law, r.last ? <span className="whitespace-nowrap">{dmy(r.last)}</span> : 'None', now(r),
          <div className="flex justify-end gap-1">{d.can.prepare && <AddPaper url={`${url}/registers/${r.key}/files`} label="Signed page" />}{(['pdf', 'xlsx'] as const).map((k) => <Button key={k} size="sm" variant="outline" aria-label={`${r.name}, ${k === 'pdf' ? 'PDF' : 'Excel'}`} disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/registers/${r.key}.${k}`, name: `${r.name} ${d.name}.${k}` })}>{k === 'pdf' && <Download className="h-3.5 w-3.5" />} {k === 'pdf' ? 'PDF' : 'Excel'}</Button>)}</div>,
        ])} />
        <Card><CardContent className="space-y-1 p-4 text-sm"><p className="font-medium">Signing</p><p className="text-muted-foreground">Each entry has a place for the signature of the person the Board or partners authorised. Print, sign, and add the signed page here.</p><p className="text-muted-foreground">{d.signs_name ? `${[d.signs_name, d.signs_as].filter(Boolean).join(', ')} signs.` : 'Type who signs in the company record, under Details.'}</p></CardContent></Card>
        {!llp && <p className="text-xs text-muted-foreground">Registers of debenture holders, sweat equity, employee stock options, buy-back and deposits are not in the app. The columns follow copies of the forms on professional websites, so compare the first print with your office format.</p>}
      </>}
      {tab === 'certificates' && <Table right={[3]} heads={['Certificate', 'Holder', 'Share numbers', 'Shares', 'Given on', 'Now', '']} empty="No paper certificates." rows={[...d.certificates].sort((a, b) => Number(!!a.ended) - Number(!!b.ended)).map((c) => [<><span className="font-medium">{c.no}</span><span className="block text-xs text-muted-foreground">{c.cls}</span></>, name(c.who), c.nos, inr(c.shares), <>{dmy(c.on)}<span className="block text-xs text-muted-foreground">{c.why}</span></>, c.ended ? <><Badge>Cancelled</Badge><span className="block text-xs text-muted-foreground">{c.end_why}</span></> : <Badge tone="high">In use</Badge>,
        !c.ended && <div className="text-right"><Button size="sm" variant="outline" aria-label={`Certificate ${c.no}, PDF`} disabled={get.isPending} onClick={() => get.mutate({ url: `${url}/certificate.pdf?cls=${encodeURIComponent(c.cls)}&no=${encodeURIComponent(c.no)}`, name: `Share certificate ${c.no} ${d.name}.pdf` })}><Download className="h-3.5 w-3.5" /> SH-1</Button></div>])} />}
      {tab === 'lists' && (llp ? <ListOn cid={cid} name={d.name} what="partners" title="Partners" start={d.incorporated} /> : <><ListOn cid={cid} name={d.name} what="holders" title="Shareholders" start={d.incorporated} /><ListOn cid={cid} name={d.name} what="directors" title="Directors and key managers" start={d.incorporated} /></>)}
    </div>
  )
}
