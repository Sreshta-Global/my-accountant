import { Download, Link2Off, Mail, MoreHorizontal, X } from 'lucide-react'
import { useEffect, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import type { PDoc } from '@/components/PortalHome'
import { saveBlob } from '@/lib/api'
import { cn, fmtDate } from '@/lib/utils'

export type ShareActions = {
  link: (d: PDoc) => Promise<{ key: string; until: string }>
  stop: (d: PDoc) => Promise<unknown>
  file: (d: PDoc) => Promise<Blob>
}

const WhatsApp = () => (
  <svg viewBox="0 0 24 24" aria-hidden className="h-6 w-6" fill="currentColor"><path d="M12 2a10 10 0 0 0-8.6 15.1L2 22l5-1.3A10 10 0 1 0 12 2Zm0 18.2a8.2 8.2 0 0 1-4.2-1.2l-.3-.2-3 .8.8-2.9-.2-.3A8.2 8.2 0 1 1 12 20.2Zm4.5-6.1c-.2-.1-1.5-.7-1.7-.8-.2-.1-.4-.1-.6.1l-.8 1c-.1.2-.3.2-.5.1a6.7 6.7 0 0 1-3.3-2.9c-.3-.4.2-.4.7-1.3.1-.2 0-.3 0-.5l-.8-1.8c-.2-.5-.4-.4-.6-.4h-.5a1 1 0 0 0-.7.3 2.9 2.9 0 0 0-.9 2.2c0 1.3.9 2.5 1.1 2.7.1.2 1.8 2.8 4.5 3.9 1.7.7 2.3.8 3.2.6.5-.1 1.5-.6 1.7-1.2.2-.6.2-1.1.2-1.2-.1-.1-.3-.2-.5-.3Z" /></svg>
)

const GREEN = 'bg-[#dff7e7] text-[#128c4a]'
const TYPE: Record<string, string> = { pdf: 'application/pdf', png: 'image/png', jpg: 'image/jpeg', jpeg: 'image/jpeg' }
const typeOf = (name: string) => TYPE[name.split('.').pop()?.toLowerCase() ?? '']

/** The device's own share window can take the file: every phone, and most computers. */
function canSendFile(name: string) {
  const type = typeOf(name)
  try {
    return !!type && !!navigator.canShare?.({ files: [new File(['x'], name, { type })] })
  } catch {
    return false
  }
}

/** A mobile number as WhatsApp wants it: digits with the country code. Ten digits are an Indian mobile. Null when it can't be one. */
export function waNumber(typed: string): string | null {
  const plus = typed.trim().startsWith('+')
  let n = typed.replace(/\D/g, '')
  if (!plus) {
    n = n.replace(/^0+/, '')
    if (n.length === 10) n = `91${n}`
  }
  if (n.startsWith('91') && !/^91[6-9]\d{9}$/.test(n)) return null
  return n.length >= 11 && n.length <= 15 ? n : null
}

/** Send one master document by WhatsApp or email, as the file itself or as a link, or download it.
 *  A web page can't put a file into WhatsApp or a mail. A phone's share window can; on a computer the file is saved and the person attaches it. */
export function ShareDoc({ d, company, act, onDownload, onClose }: { d: PDoc; company: string; act: ShareActions; onDownload: () => void; onClose: () => void }) {
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [file, setFile] = useState<File | null>(null)
  const [as, setAs] = useState<'file' | 'link'>(() => matchMedia('(pointer: coarse)').matches ? 'file' : 'link')
  const [mobile, setMobile] = useState('')
  const [saved, setSaved] = useState<'w' | 'm' | ''>('') // saved on the computer, to be attached in WhatsApp or the mail
  const direct = canSendFile(d.filename)
  const phone = direct && matchMedia('(pointer: coarse)').matches
  const to = waNumber(mobile)
  const badMobile = !!mobile.trim() && !to
  const chat = (text: string) => `https://wa.me/${to ?? ''}?text=${encodeURIComponent(text)}`
  const title = `${d.title}, ${company}`
  useEffect(() => {
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', esc)
    return () => document.removeEventListener('keydown', esc)
  }, [onClose])
  const run = async (what: string, f: () => Promise<unknown>) => {
    setBusy(what)
    setErr('')
    try {
      await f()
    } catch (e) {
      if ((e as Error).name !== 'AbortError') setErr((e as Error).message) // they closed the phone's own window
    }
    setBusy('')
  }
  const message = async () => {
    const { key, until } = await act.link(d)
    return `${title}\n${window.location.origin}/shared#${key}\n\nThis link works till ${fmtDate(until)}.`
  }
  const whatsapp = () => {
    const tab = window.open('', '_blank') // opened at the click, or the browser blocks it
    void run('w', async () => {
      try {
        const url = chat(await message())
        if (tab) { tab.opener = null; tab.location.href = url } else window.location.href = url
      } catch (e) {
        tab?.close()
        throw e
      }
    })
  }
  const mail = () => run('m', async () => { window.location.href = `mailto:?subject=${encodeURIComponent(title)}&body=${encodeURIComponent(await message())}` })
  // The phone only opens its own window right after a tap, so the file is fetched on the first tap if it is slow and sent on the next.
  const send = (k: string) => run(k, async () => {
    const f = file ?? new File([await act.file(d)], d.filename, { type: typeOf(d.filename) })
    setFile(f)
    try {
      await navigator.share({ files: [f], title: d.title })
      onClose()
    } catch (e) {
      if ((e as Error).name === 'NotAllowedError') throw new Error('The file is ready. Press once more to send it.', { cause: e })
      throw e
    }
  })
  const save = (k: 'w' | 'm') => run(k, async () => {
    saveBlob(await act.file(d), d.filename)
    setSaved(k)
  })
  const row = (k: string, icon: ReactNode, label: string, note: string, go: () => unknown, tone = 'bg-tint text-violet') => (
    <button disabled={!!busy || (k === 'w' && badMobile)} onClick={() => void go()} className="flex min-h-16 w-full cursor-pointer items-center gap-3.5 rounded-2xl border border-hair px-4 py-2.5 text-left hover:bg-tint focus-visible:outline-3 focus-visible:outline-[#a57efd] disabled:opacity-60">
      <span className={cn('grid h-11 w-11 shrink-0 place-items-center rounded-full', tone)}>{icon}</span>
      <span className="min-w-0"><b className="block font-semibold">{busy === k ? 'One moment…' : label}</b><span className="block text-[13.5px] text-dim">{note}</span></span>
    </button>
  )
  return createPortal(
    <div className="fixed inset-0 z-50 flex items-end justify-center bg-[#1b1430]/50 sm:items-center sm:p-4" onPointerDown={(e) => e.target === e.currentTarget && onClose()}>
      <div role="dialog" aria-modal="true" aria-label={`Share ${d.title}`} className="max-h-dvh w-full overflow-y-auto rounded-t-3xl bg-white p-5 pb-[calc(20px+env(safe-area-inset-bottom,0px))] text-[15px] text-ink shadow-2xl sm:max-w-md sm:rounded-3xl sm:p-6">
        <div className="mb-4 flex items-start gap-3">
          <div className="min-w-0 flex-1"><h2 className="text-xl font-bold tracking-tight">Share</h2><p className="break-words text-dim">{d.title}</p></div>
          <button aria-label="Close" onClick={onClose} className="grid h-11 w-11 cursor-pointer place-items-center rounded-xl hover:bg-tint focus-visible:outline-3 focus-visible:outline-[#a57efd]"><X className="h-5 w-5" /></button>
        </div>
        <div role="group" aria-label="What to send" className="mb-3 grid grid-cols-2 gap-1 rounded-xl bg-tint p-1 font-semibold">
          {([['file', 'The file'], ['link', 'A link']] as const).map(([k, label]) => (
            <button key={k} aria-pressed={as === k} disabled={!!busy} onClick={() => { setAs(k); setSaved(''); setErr('') }} className={cn('min-h-11 cursor-pointer rounded-lg focus-visible:outline-3 focus-visible:outline-[#a57efd]', as === k ? 'bg-white text-violet shadow-sm' : 'text-dim')}>{label}</button>
          ))}
        </div>
        {saved ? (
          <div className="rounded-2xl border border-hair p-4">
            <p className="font-semibold">The file is saved in your Downloads.</p>
            <ol className="mt-2 list-decimal space-y-1 pl-5">
              <li>{saved === 'w' ? to ? 'Open WhatsApp below. It opens on their chat.' : 'Open WhatsApp below and choose the person.' : 'Open your email below and type the address.'}</li>
              <li>Drag <b className="break-words">{d.filename}</b> from Downloads into {saved === 'w' ? 'the chat' : 'the email'}, or use the {saved === 'w' ? '+' : 'attach'} button.</li>
              <li>Press Send.</li>
            </ol>
            <a href={saved === 'w' ? chat(title) : `mailto:?subject=${encodeURIComponent(title)}`} {...(saved === 'w' ? { target: '_blank', rel: 'noopener noreferrer' } : {})}
              className="mt-4 flex min-h-12 items-center justify-center gap-2 rounded-xl bg-violet px-4 font-semibold text-white hover:bg-violet-dark focus-visible:outline-3 focus-visible:outline-[#a57efd]">
              {saved === 'w' ? <><WhatsApp /> Open WhatsApp</> : <><Mail className="h-5 w-5" /> Open email</>}
            </a>
            <button onClick={() => setSaved('')} className="mt-1 min-h-11 w-full cursor-pointer font-semibold text-violet">Back</button>
          </div>
        ) : (
          <div className="grid gap-2.5">
            {!(phone && as === 'file') && (
              <label className="mb-1 block">
                <span className="mb-1 block text-[13.5px] font-semibold">WhatsApp number <span className="font-normal text-dim">(optional)</span></span>
                <input type="tel" inputMode="tel" autoComplete="off" placeholder="10-digit mobile" value={mobile} onChange={(e) => setMobile(e.target.value)} aria-invalid={badMobile} aria-describedby="share-mobile"
                  className={cn('h-12 w-full rounded-xl border bg-white px-3.5 text-base outline-none focus-visible:outline-3 focus-visible:outline-[#a57efd]', badMobile ? 'border-danger' : 'border-hair')} />
                <span id="share-mobile" className={cn('mt-1 block text-[13px]', badMobile ? 'text-danger' : 'text-dim')}>{badMobile ? 'Enter a 10-digit mobile number. For other countries, start with + and the country code.' : 'Leave it empty to choose the person in WhatsApp.'}</span>
              </label>
            )}
            {as === 'link' ? (
              <>
                {row('w', <WhatsApp />, 'WhatsApp', to ? 'Opens their chat with the message ready' : 'Opens WhatsApp with the message ready', whatsapp, GREEN)}
                {row('m', <Mail className="h-5 w-5" />, 'Email', 'Opens your mail with a link to the document', mail)}
              </>
            ) : (
              <>
                {row('w', <WhatsApp />, 'WhatsApp', phone ? 'Choose WhatsApp in the window that opens' : 'Saves the file, then you attach it in WhatsApp', () => phone ? send('w') : save('w'), GREEN)}
                {row('m', <Mail className="h-5 w-5" />, 'Email', phone ? 'Choose your mail app in the window that opens' : 'Saves the file, then you attach it to your email', () => phone ? send('m') : save('m'))}
                {direct && !phone && row('f', <MoreHorizontal className="h-5 w-5" />, 'Other apps on this computer', 'Attaches the file for you, if the app is in the list', () => send('f'))}
              </>
            )}
            {row('d', <Download className="h-5 w-5" />, 'Download', 'Saves it on this device', onDownload)}
          </div>
        )}
        {err && <p role="alert" className="mt-3 rounded-xl bg-saffron-soft px-3.5 py-2.5 text-[#5e3a00]">{err}</p>}
        <p className="mt-4 text-[13.5px] text-dim">{as === 'link' ? 'Anyone who has the link can open this document for 7 days. Send it only to people you trust.' : 'A file can’t be taken back once it is sent. A link ends by itself after 7 days.'}</p>
        {d.shared_until && (
          <div className="mt-3 flex flex-wrap items-center gap-x-3 rounded-xl bg-tint px-3.5 py-2 text-[13.5px]">
            <span className="flex-1">A link is open till {fmtDate(d.shared_until)}.</span>
            <button disabled={!!busy} onClick={() => void run('s', () => act.stop(d))} className="flex min-h-11 cursor-pointer items-center gap-1.5 font-semibold text-danger"><Link2Off className="h-4 w-4" /> Stop sharing</button>
          </div>
        )}
      </div>
    </div>, document.body)
}
