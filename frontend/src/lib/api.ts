import { rememberNext } from './next'

const TOKEN_KEY = 'ma_token'

/** Runs when the staff sign-in ends in another tab. */
export function onSignedOut(fn: () => void) {
  const h = (e: StorageEvent) => { if ((e.key === TOKEN_KEY || e.key === null) && !getToken()) fn() }
  window.addEventListener('storage', h)
  return () => window.removeEventListener('storage', h)
}

export function getToken() {
  try {
    return localStorage.getItem(TOKEN_KEY)
  } catch {
    return null
  }
}
export function setToken(t: string | null) {
  try {
    if (t) localStorage.setItem(TOKEN_KEY, t)
    else localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* storage unavailable */
  }
}

// Clients have their own sign-in, kept apart from the staff's and gone when the tab is closed.
const PORTAL_KEY = 'ma_portal_token'
export function getPortalToken() {
  try {
    return sessionStorage.getItem(PORTAL_KEY)
  } catch {
    return null
  }
}
export function setPortalToken(t: string | null) {
  try {
    if (t) sessionStorage.setItem(PORTAL_KEY, t)
    else sessionStorage.removeItem(PORTAL_KEY)
  } catch {
    /* storage unavailable */
  }
}

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

export async function api<T = any>(path: string, opts: { method?: string; body?: unknown; form?: FormData } = {}): Promise<T> {
  const headers: Record<string, string> = {}
  const portal = path.startsWith('/api/portal/')
  const token = portal ? getPortalToken() : getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let body: BodyInit | undefined
  if (opts.form) body = opts.form
  else if (opts.body !== undefined) {
    headers['Content-Type'] = 'application/json'
    body = JSON.stringify(opts.body)
  }
  const res = await fetch(path, { method: opts.method ?? (body ? 'POST' : 'GET'), headers, body })
  // A staff page left open after signing out in another tab has no token any more: it needs the sign-in page too.
  if (res.status === 401 && (token || (!portal && path !== '/api/auth/login' && path !== '/api/auth/tracker'))) {
    if (portal) setPortalToken(null)
    else setToken(null)
    if (!portal) rememberNext()
    window.location.href = portal ? '/client' : '/login'
  }
  if (!res.ok) {
    let msg = res.statusText
    try {
      const j = await res.json()
      msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)
    } catch {
      /* not json */
    }
    throw new ApiError(res.status, msg)
  }
  const ct = res.headers.get('content-type') ?? ''
  return (ct.includes('application/json') ? res.json() : res.blob()) as Promise<T>
}

export async function download(path: string, filename: string) {
  saveBlob(await api<Blob>(path), filename)
}

export function saveBlob(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  URL.revokeObjectURL(url)
}
