import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Download, KeyRound, LogOut } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Navigate } from 'react-router-dom'
import { UploadTray } from '@/components/PortalFolders'
import { usePortalChats } from '@/components/PortalMessages'
import { PortalView, sizeText, type PDoc, type PHome, type PRequest } from '@/components/PortalHome'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { Input, Label } from '@/components/ui/input'
import { FirmLogos, type Sister } from '@/components/FirmLogos'
import { api, download, saveBlob, getPortalToken, setPortalToken } from '@/lib/api'
import { shrink, useUploads } from '@/lib/uploads'
import { fmtDate } from '@/lib/utils'

type FirmT = { name: string; logo_url: string | null; primary_color: string | null; slug: string | null; sister?: Sister }
type PMe = { user: { name: string; email: string; mfa_enabled: boolean }; needs_mfa: boolean; firm: FirmT; companies: { id: number; name: string; level: 'admin' | 'staff' }[] }

function useFirm(firm?: FirmT) {
  useEffect(() => {
    if (!firm) return
    if (firm.primary_color) document.documentElement.style.setProperty('--brand', firm.primary_color)
    document.title = firm.name
  }, [firm])
}

function Shell({ firm, right, children }: { firm?: FirmT; right?: React.ReactNode; children: React.ReactNode }) {
  useFirm(firm)
  return (
    <div className="min-h-screen">
      <header className="border-b border-border bg-card">
        <div className="mx-auto flex min-h-16 max-w-5xl flex-wrap items-center gap-3 px-4 py-2">
          <FirmLogos firm={firm} />
          {!firm?.sister && <span className="font-semibold">{firm?.name}</span>}
          <div className="ml-auto flex flex-wrap items-center gap-2">{right}</div>
        </div>
      </header>
      <main className="mx-auto max-w-5xl p-4 md:py-6">{children}</main>
    </div>
  )
}

function Small({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <Card className="mx-auto mt-6 max-w-md">
      <CardHeader><CardTitle>{title}</CardTitle></CardHeader>
      <CardContent className="space-y-4 text-sm">{children}</CardContent>
    </Card>
  )
}

const Err = ({ e }: { e: unknown }) => (e ? <p role="alert" className="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{(e as Error).message}</p> : null)

/** The one-time link from the firm: /welcome#key. The key sits after the #, so it isn't sent to the server or kept in its logs. */
export function WelcomePage() {
  const [key] = useState(() => window.location.hash.slice(1))
  const [pw, setPw] = useState('')
  const [again, setAgain] = useState('')
  const who = useQuery({ queryKey: ['welcome'], queryFn: () => api('/api/portal/welcome/check', { body: { key } }), retry: false, staleTime: Infinity })
  const go = useMutation({
    mutationFn: () => api('/api/portal/welcome', { body: { key, password: pw } }),
    onSuccess: (r) => { setPortalToken(r.token); window.location.replace('/portal') },
  })
  return (
    <Shell firm={who.data?.firm}>
      <Small title={who.data ? `Welcome, ${who.data.name}` : 'Your login'}>
        <Err e={who.error ?? go.error} />
        {who.data && (
          <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
            <p>Choose a password. You will sign in with it and <b>{who.data.email}</b>.</p>
            <input type="email" autoComplete="username" value={who.data.email} readOnly hidden />
            <div><Label hint="at least 10 characters">Password</Label><Input aria-label="Password" type="password" autoComplete="new-password" minLength={10} required value={pw} onChange={(e) => setPw(e.target.value)} /></div>
            <div><Label>Type it again</Label><Input aria-label="Type it again" type="password" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} /></div>
            {again && pw !== again && <p className="text-xs text-danger">The two don't match yet.</p>}
            <Button className="w-full" disabled={pw.length < 10 || pw !== again || go.isPending}>Continue</Button>
          </form>
        )}
      </Small>
    </Shell>
  )
}

/** A master document that someone shared: /shared#key. */
export function SharedPage() {
  const [key] = useState(() => window.location.hash.slice(1))
  const [done, setDone] = useState(false)
  const doc = useQuery({ queryKey: ['shared'], queryFn: () => api('/api/portal/shared', { body: { key } }), retry: false, staleTime: Infinity })
  const get = useMutation({
    mutationFn: () => api<Blob>('/api/portal/shared/file', { body: { key } }),
    onSuccess: (b) => { saveBlob(b, doc.data.filename); setDone(true) },
  })
  return (
    <Shell firm={doc.data?.firm}>
      <Small title={doc.data ? doc.data.title : 'Shared document'}>
        <Err e={doc.error ?? get.error} />
        {doc.data && (
          <>
            <p>From <b>{doc.data.company}</b>.<br /><span className="text-muted-foreground">{doc.data.filename}, {sizeText(doc.data.size)}. The link works till {fmtDate(doc.data.until)}.</span></p>
            <Button className="h-11 w-full" disabled={get.isPending} onClick={() => get.mutate()}><Download className="h-4 w-4" /> {get.isPending ? 'Downloading…' : done ? 'Download again' : 'Download'}</Button>
          </>
        )}
      </Small>
    </Shell>
  )
}

function Authenticator() {
  const qc = useQueryClient()
  const [code, setCode] = useState('')
  const setup = useQuery<{ secret: string; qr: string }>({ queryKey: ['mfa'], queryFn: () => api('/api/portal/mfa/setup', { method: 'POST' }), retry: false, staleTime: Infinity, gcTime: 0 })
  const on = useMutation({ mutationFn: () => api('/api/portal/mfa/enable', { body: { code } }), onSuccess: () => qc.invalidateQueries({ queryKey: ['portal-me'] }) })
  return (
    <Small title="One more step to protect your documents">
      <p>Install Google Authenticator or Microsoft Authenticator on your phone, tap +, and scan this picture. From now on you sign in with your password and the 6-digit code it shows.</p>
      <Err e={setup.error ?? on.error} />
      {setup.data && (
        <>
          <img src={setup.data.qr} alt="QR code for the authenticator app" className="mx-auto h-48 w-48" />
          <p className="text-center text-xs text-muted-foreground">Can't scan? Type this key in the app:<br /><code className="break-all text-foreground">{setup.data.secret}</code></p>
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); on.mutate() }}>
            <div><Label>6-digit code from the app</Label><Input aria-label="6-digit code" inputMode="numeric" autoComplete="one-time-code" maxLength={6} value={code} onChange={(e) => setCode(e.target.value.replace(/\D/g, ''))} /></div>
            <Button className="w-full" disabled={code.length !== 6 || on.isPending}>Turn on and continue</Button>
          </form>
        </>
      )}
    </Small>
  )
}

function ChangePassword({ onDone }: { onDone: () => void }) {
  const [cur, setCur] = useState('')
  const [pw, setPw] = useState('')
  const go = useMutation({ mutationFn: () => api('/api/portal/change-password', { body: { current_password: cur, new_password: pw } }), onSuccess: (r) => { setPortalToken(r.token); onDone() } })
  return (
    <Small title="Change password">
      <Err e={go.error} />
      <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); go.mutate() }}>
        <div><Label>Current password</Label><Input aria-label="Current password" type="password" autoComplete="current-password" value={cur} onChange={(e) => setCur(e.target.value)} /></div>
        <div><Label hint="at least 10 characters">New password</Label><Input aria-label="New password" type="password" autoComplete="new-password" value={pw} onChange={(e) => setPw(e.target.value)} /></div>
        <div className="flex gap-2"><Button disabled={!cur || pw.length < 10 || go.isPending}>Save</Button><Button type="button" variant="outline" onClick={onDone}>Cancel</Button></div>
      </form>
    </Small>
  )
}

export function PortalPage() {
  const me = useQuery<PMe>({ queryKey: ['portal-me'], queryFn: () => api('/api/portal/me'), enabled: !!getPortalToken(), retry: false })
  const [picked, setPicked] = useState<number>()
  const [pw, setPw] = useState(false)
  if (!getPortalToken()) return <Navigate to="/client" replace />
  if (!me.data) return <div className="p-8 text-sm text-muted-foreground">{me.error ? (me.error as Error).message : 'Loading…'}</div>
  const { companies, firm, user, needs_mfa } = me.data
  const co = companies.find((c) => c.id === picked) ?? companies[0]
  const signOut = () => { setPortalToken(null); window.location.href = `/client${firm.slug ? `?firm=${firm.slug}` : ''}` }
  if (needs_mfa || pw || !co) {
    return (
      <Shell firm={firm} right={<Button size="sm" variant="ghost" onClick={signOut}><LogOut className="h-3.5 w-3.5" /> Sign out</Button>}>
        {needs_mfa ? <Authenticator /> : pw ? <ChangePassword onDone={() => setPw(false)} /> : <p className="text-sm">No company is linked to your login now. Please ask your accountant.</p>}
      </Shell>
    )
  }
  return <Company key={co.id} id={co.id} firm={firm} menu={<Menu name={user.name} email={user.email} companies={companies} at={co.id} onPick={setPicked} onPassword={() => setPw(true)} onSignOut={signOut} />} />
}

function Menu({ name, email, companies, at, onPick, onPassword, onSignOut }: { name: string; email: string; companies: PMe['companies']; at: number; onPick: (id: number) => void; onPassword: () => void; onSignOut: () => void }) {
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!open) return
    const out = (e: Event) => { if (e instanceof KeyboardEvent ? e.key === 'Escape' : !box.current?.contains(e.target as Node)) setOpen(false) }
    document.addEventListener('pointerdown', out)
    document.addEventListener('keydown', out)
    return () => { document.removeEventListener('pointerdown', out); document.removeEventListener('keydown', out) }
  }, [open])
  const row = 'flex min-h-11 w-full cursor-pointer items-center gap-2.5 rounded-lg px-3 text-left font-medium hover:bg-tint focus-visible:outline-2 focus-visible:outline-violet'
  return (
    <div ref={box} className="relative">
      <button aria-label="Your account" aria-expanded={open} onClick={() => setOpen(!open)} className="grid h-11 w-11 cursor-pointer place-items-center rounded-full bg-tint font-bold text-violet hover:bg-[#e9e1fa] focus-visible:outline-3 focus-visible:outline-[#a57efd]">{name.split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase()}</button>
      {open && (
        <div className="absolute right-0 top-13 z-20 w-72 rounded-2xl border border-hair bg-white p-2 shadow-xl">
          <div className="border-b border-hair px-3 pb-2.5 pt-1.5"><b className="block font-semibold">{name}</b><span className="break-all text-[13.5px] text-dim">{email}</span></div>
          {companies.length > 1 && <div className="max-h-60 overflow-y-auto border-b border-hair py-1.5">{companies.map((c) => <button key={c.id} aria-current={c.id === at} className={`${row} ${c.id === at ? 'text-violet' : ''}`} onClick={() => { onPick(c.id); setOpen(false) }}>{c.name}</button>)}</div>}
          <div className="pt-1.5"><button className={row} onClick={onPassword}><KeyRound className="h-4 w-4" /> Change password</button><button className={row} onClick={onSignOut}><LogOut className="h-4 w-4" /> Sign out</button></div>
        </div>
      )}
    </div>
  )
}

async function withFiles(files: File[], fields: Record<string, string> = {}) {
  const form = new FormData()
  Object.entries(fields).forEach(([k, v]) => form.append(k, v))
  for (const f of files) form.append('files', await shrink(f))
  return form
}

function Company({ id, firm, menu }: { id: number; firm: FirmT; menu: React.ReactNode }) {
  useFirm(firm)
  const qc = useQueryClient()
  const [err, setErr] = useState<Error | null>(null)
  const home = useQuery<PHome>({ queryKey: ['portal-home', id], queryFn: () => api(`/api/portal/companies/${id}/home`), refetchInterval: (q) => (q.state.data?.registrations?.some((r) => r.stage < 3) ? 15_000 : 60_000) }) // an OTP is good for ten minutes only
  const done = { onError: (e: Error) => setErr(e), onSuccess: () => setErr(null), onSettled: () => qc.invalidateQueries({ queryKey: ['portal-home', id] }) }
  const send = useMutation({
    mutationFn: ({ r, files }: { r: PRequest; files: File[] }) => {
      const form = new FormData()
      files.forEach((f) => form.append('files', f))
      return api(`/api/portal/requests/${r.id}/files`, { form })
    }, ...done,
  })
  const up = useUploads(id)
  const chats = usePortalChats(id)
  const change = async <T,>(p: Promise<T>) => { const r = await p; setErr(null); await qc.invalidateQueries({ queryKey: ['portal-home', id] }); return r }
  const remove = useMutation({ mutationFn: (d: PDoc) => api(`/api/portal/docs/${d.id}`, { method: 'DELETE' }), ...done })
  if (!home.data) return <div className="p-8 text-sm text-muted-foreground">{home.error ? home.error.message : 'Loading…'}</div>
  return (
    <><PortalView data={home.data} chats={chats.data ?? []} firm={firm} menu={menu} notice={err && <div className="mb-4"><Err e={err} /></div>}
      busy={send.isPending ? send.variables.r.id : null} imagePath={(b) => `/api/portal/companies/${id}/banners/${b}/image`}
      onDownload={(d) => download(`/api/portal/docs/${d.id}/file`, d.filename).catch(setErr)}
      onSend={(r, files) => (r.folder_id ? up.add(r.folder_id, files) : send.mutate({ r, files }))} onRemove={(d) => remove.mutate(d)}
      onTaskFile={(f) => download(`/api/portal/task-files/${f.id}`, f.filename).catch(setErr)}
      tasks={{
        create: async ({ files, ...t }) => change(api(`/api/portal/companies/${id}/tasks`, { form: await withFiles(files, t) })),
        addFiles: async (t, files) => change(api(`/api/portal/tasks/${t.id}/files`, { form: await withFiles(files) })),
        cancel: (t) => change(api(`/api/portal/tasks/${t.id}/cancel`, { method: 'POST' })),
      }}
      registration={{
        load: (r) => api(`/api/portal/registrations/${r}`),
        edit: {
          start: () => change(api<{ id: number }>(`/api/portal/companies/${id}/registration`, { method: 'POST' })).then((r) => r.id),
          answer: (r, body) => api(`/api/portal/registrations/${r}/answers`, { method: 'PUT', body }),
          send: async (i, files) => api(`/api/portal/registration-items/${i}/files`, { form: await withFiles(files) }),
          drop: (f) => api(`/api/portal/registration-files/${f}`, { method: 'DELETE' }),
          letter: (i, name) => download(`/api/portal/registration-items/${i}/letter.pdf`, `${name}.pdf`),
          otp: (r, code) => api(`/api/portal/registrations/${r}/otp`, { body: code }),
        },
      }}
      share={{
        link: (d) => change(api(`/api/portal/docs/${d.id}/share`, { method: 'POST' })),
        stop: (d) => change(api(`/api/portal/docs/${d.id}/share`, { method: 'DELETE' })),
        file: (d) => api<Blob>(`/api/portal/docs/${d.id}/file`),
      }}
      folders={{
        scope: `own-${id}`,
        load: (f) => api(`/api/portal/folders/${f}/files`),
        edit: {
          make: (name, parent_id) => change(api(`/api/portal/companies/${id}/folders`, { body: { name, parent_id } }).then((r) => r.id as number)),
          change: (f, body) => change(api(`/api/portal/folders/${f}`, { method: 'PATCH', body })),
          drop: (f) => change(api(`/api/portal/folders/${f}`, { method: 'DELETE' })),
          dropFile: (f) => change(api(`/api/portal/docs/${f}`, { method: 'DELETE' })),
          upload: up.add,
          fail: setErr,
        },
      }} />
      <UploadTray {...up} /></>
  )
}
