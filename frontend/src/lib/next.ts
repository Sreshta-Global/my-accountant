// A link opened while signed out (from the work tracker, say) is kept for this tab and followed after sign-in.
const KEY = 'ma_next'

export function rememberNext() {
  const { pathname, search, hash } = window.location
  if (pathname !== '/open') return
  try {
    sessionStorage.setItem(KEY, pathname + search + hash)
  } catch {
    /* storage unavailable */
  }
}

export function takeNext(): string | null {
  try {
    const v = sessionStorage.getItem(KEY)
    sessionStorage.removeItem(KEY)
    return v?.startsWith('/open') ? v : null
  } catch {
    return null
  }
}
