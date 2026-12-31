import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef, useState } from 'react'
import { api, ApiError } from './api'

export type UploadT = { id: number; name: string; folder: number; file: File; replaces?: number; state: 'waiting' | 'sending' | 'done' | 'same' | 'failed'; error?: string; /** it may go through another time */ retry?: boolean }

const AT_ONCE = 3
const MAX_SIDE = 2400 // enough to read a bill's small print
const BIG = 1.5 * 1024 * 1024

/** A phone's photo of a bill is 4 to 8 MB; at this size it is a tenth of that and reads the same. */
export async function shrink(f: File): Promise<File> {
  if (!/^image\/(jpeg|png)$/.test(f.type) || f.size < BIG) return f
  try {
    const img = await createImageBitmap(f)
    const k = Math.min(1, MAX_SIDE / Math.max(img.width, img.height))
    const c = document.createElement('canvas')
    c.width = Math.round(img.width * k)
    c.height = Math.round(img.height * k)
    const g = c.getContext('2d')!
    g.fillStyle = '#fff'
    g.fillRect(0, 0, c.width, c.height)
    g.drawImage(img, 0, 0, c.width, c.height)
    img.close()
    const b = await new Promise<Blob | null>((ok) => c.toBlob(ok, 'image/jpeg', 0.85))
    return b && b.size < f.size ? new File([b], f.name.replace(/\.\w+$/, '') + '.jpg', { type: 'image/jpeg' }) : f
  } catch {
    return f // sent as it is
  }
}

/** Files going up a few at a time, each on its own, so that one bad file or a dropped connection doesn't lose the rest. */
export function useUploads(companyId: number) {
  const qc = useQueryClient()
  const [items, setItems] = useState<UploadT[]>([])
  const next = useRef(1)
  const going = useRef(new Set<number>())
  const set = (id: number, x: Partial<UploadT>) => setItems((a) => a.map((u) => (u.id === id ? { ...u, ...x } : u)))
  const busy = items.some((u) => u.state === 'waiting' || u.state === 'sending')

  useEffect(() => {
    for (const u of items) {
      if (going.current.size >= AT_ONCE) break
      if (u.state !== 'waiting' || going.current.has(u.id)) continue
      going.current.add(u.id)
      void (async () => {
        set(u.id, { state: 'sending' })
        try {
          const form = new FormData()
          form.append('files', await shrink(u.file))
          if (u.replaces) form.append('replaces', String(u.replaces))
          const r = await api(`/api/portal/folders/${u.folder}/files`, { form })
          going.current.delete(u.id)
          set(u.id, { state: r.added ? 'done' : 'same' })
        } catch (e) {
          going.current.delete(u.id)
          set(u.id, { state: 'failed', retry: !(e instanceof ApiError) || e.status >= 500, error: e instanceof TypeError ? 'The connection dropped' : (e as Error).message })
        }
      })()
    }
  }, [items])

  const finished = items.filter((u) => u.state === 'done' || u.state === 'same').length
  const show = busy ? Math.floor(finished / 5) : -1 // the lists are read again every few files, and at the end
  useEffect(() => {
    void qc.invalidateQueries({ queryKey: ['portal-home', companyId] })
    void qc.invalidateQueries({ queryKey: ['portal-files'] })
  }, [show, qc, companyId])

  useEffect(() => {
    if (!busy) return
    const stay = (e: BeforeUnloadEvent) => e.preventDefault()
    window.addEventListener('beforeunload', stay)
    return () => window.removeEventListener('beforeunload', stay)
  }, [busy])

  const add = (folder: number, files: File[], replaces?: number) =>
    setItems((a) => [...a, ...files.filter((f) => !f.name.startsWith('.') && !/^(thumbs\.db|desktop\.ini)$/i.test(f.name)).map((file) => ({ id: next.current++, name: file.name, folder, file, replaces, state: 'waiting' as const }))]) // the list stays until they close it
  return {
    items, busy, add,
    retry: () => setItems((a) => a.map((u) => (u.retry && u.state === 'failed' ? { ...u, state: 'waiting', error: undefined } : u))),
    clear: () => setItems([]),
  }
}
