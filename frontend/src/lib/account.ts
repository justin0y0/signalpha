import { useEffect, useState } from 'react'

/**
 * Who is signed in (a session token from the email link) and which stocks they follow.
 *
 * The watchlist lives in this browser first, so a visitor can star stocks and use the
 * radar without an account. Once signed in, the browser's list and the account's list are
 * merged and every change is saved to the account, which is what the evening alerts read.
 */
const SESSION = 'sa_session'
const WATCH = 'sa_watch'
const listeners = new Set<() => void>()
const notify = () => listeners.forEach((f) => f())

const read = <T,>(k: string, d: T): T => { try { const v = localStorage.getItem(k); return v ? (JSON.parse(v) as T) : d } catch { return d } }
const write = (k: string, v: unknown) => { try { localStorage.setItem(k, JSON.stringify(v)) } catch { /* storage blocked */ } }

export const getSession = (): string | null => read<string | null>(SESSION, null)
export function setSession(tok: string | null) {
  try { if (tok) localStorage.setItem(SESSION, JSON.stringify(tok)); else localStorage.removeItem(SESSION) } catch { /* blocked */ }
  try { localStorage.removeItem('sa_email') } catch { /* old email-only sign-in */ }
  notify()
}
export const authHeaders = (): Record<string, string> => { const s = getSession(); return s ? { 'X-Session': s } : {} }

/** The email link lands on /radar#s=<token>: keep it, and take it out of the address bar. */
export function captureSession() {
  const m = window.location.hash.match(/[#&]s=([A-Za-z0-9_-]{20,})/)
  if (!m) return
  setSession(m[1])
  history.replaceState(null, '', window.location.pathname + window.location.search)
  syncWatchlist()
}

export const getWatchlist = (): string[] => read<string[]>(WATCH, [])

async function save(list: string[]) {
  const s = getSession()
  if (!s) return
  try {
    await fetch('/api/v1/me/watchlist', { method: 'PUT', headers: { 'Content-Type': 'application/json', 'X-Session': s }, body: JSON.stringify({ tickers: list }) })
  } catch { /* offline: the browser copy is kept */ }
}

export async function syncWatchlist() {
  const s = getSession()
  if (!s) return
  try {
    const r = await fetch('/api/v1/me/watchlist', { headers: { 'X-Session': s } })
    if (r.status === 401) { setSession(null); return }
    const server: string[] = (await r.json()).tickers ?? []
    const merged = Array.from(new Set([...getWatchlist(), ...server])).sort()
    write(WATCH, merged)
    notify()
    if (merged.length !== server.length) await save(merged)
  } catch { /* keep local */ }
}

export function toggleWatch(ticker: string) {
  const t = ticker.toUpperCase()
  const cur = getWatchlist()
  const next = cur.includes(t) ? cur.filter((x) => x !== t) : [...cur, t].sort()
  write(WATCH, next)
  notify()
  save(next)
}

export function setWatchlist(list: string[]) {
  const next = Array.from(new Set(list.map((t) => t.toUpperCase()))).sort()
  write(WATCH, next)
  notify()
  save(next)
}

export function useAccount() {
  const [, tick] = useState(0)
  useEffect(() => {
    const f = () => tick((n) => n + 1)
    listeners.add(f)
    window.addEventListener('storage', f)
    return () => { listeners.delete(f); window.removeEventListener('storage', f) }
  }, [])
  return { session: getSession(), watchlist: getWatchlist() }
}
