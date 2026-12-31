import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useState } from 'react'
import { Field, Tick } from '@/components/proposals/bits'
import { Button } from '@/components/ui/button'
import { Input, Select } from '@/components/ui/input'
import { api } from '@/lib/api'
import { SETUP, type SetupAll } from '@/lib/proposals'
import { Dialog, Problem } from '@/pages/Registrations'

type S = SetupAll['services'][0]
export type OwnValue = { name: string; kind: 'recurring' | 'onetime'; task: boolean }

export function OwnFields({ v, put }: { v: OwnValue; put: (x: Partial<OwnValue>) => void }) {
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-[1fr_11rem]">
        <Field label="Name of the service"><Input required minLength={2} maxLength={200} placeholder="Accounting" value={v.name} onChange={(e) => put({ name: e.target.value })} /></Field>
        <Field label="The work is"><Select value={v.kind} onChange={(e) => put({ kind: e.target.value as OwnValue['kind'] })}><option value="recurring">Regular</option><option value="onetime">Done once</option></Select></Field>
      </div>
      <div><Tick on={v.task} set={(task) => put({ task })}>Make a task in Work Tracker when the client accepts</Tick><p className="mt-1 pl-6 text-xs text-muted-foreground">{v.task ? (v.kind === 'recurring' ? 'One task, to start the work. It does not repeat every month.' : 'One task with the lines of its scope as steps.') : 'Nothing goes to Work Tracker for this service.'}</p></div>
    </>
  )
}

/** A service that Work Tracker does not have. */
export function AddOwn({ name = '', close, done }: { name?: string; close: () => void; done: (s: S) => void }) {
  const qc = useQueryClient()
  const [v, setV] = useState<OwnValue>({ name, kind: 'recurring', task: true })
  const go = useMutation({ mutationFn: () => api<S>(`${SETUP}/services`, { body: v }), onSuccess: async (s) => { await qc.invalidateQueries({ queryKey: ['proposal-setup'] }); done(s); close() } })
  return (
    <Dialog title="Add your own service" close={close}>
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <OwnFields v={v} put={(x) => setV({ ...v, ...x })} />
        <Problem e={go.error} />
        <Button type="submit" disabled={go.isPending}>Add the service</Button>
        <p className="text-xs text-muted-foreground">It stays in your list for the next proposals.</p>
      </form>
    </Dialog>
  )
}
