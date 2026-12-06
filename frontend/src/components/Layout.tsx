import { useEffect, useState } from 'react'
import { NavLink, Outlet, useLocation } from 'react-router-dom'
import { LayoutGroup, motion } from 'framer-motion'
import { ChevronDown, Menu, Search, X } from 'lucide-react'
import { LocaleToggle } from './ui/LocaleToggle'
import { useT } from '../i18n'
import { AuthWidget } from './AuthWidget'
import { RouteBoundary } from './RouteBoundary'
import { Tape } from './Tape'
import { CommandPalette } from './CommandPalette'
import { JourneyRail } from './JourneyRail'
import { useBuildCheck } from '../hooks/useBuildCheck'
import { useSpotlight } from '../hooks/useSpotlight'
import { DESKS, JOURNEY, META } from '../lib/journey'
import { captureSession, syncWatchlist, useAccount } from '../lib/account'
import '../pages/RadarPage.css'

/**
 * The shell every page lives in: masthead, tape, page, journey rail.
 *
 * Navigation is grouped by what the pages are — the earnings loop (numbered, because
 * order is the point), the research desks behind one menu, and the meta pages — instead
 * of a row of equal tabs that no longer fits.
 */

function DeskMenu() {
  const { t } = useT()
  const { pathname } = useLocation()
  const [open, setOpen] = useState(false)
  const active = DESKS.some((d) => pathname.startsWith(d.to))
  useEffect(() => setOpen(false), [pathname])
  return (
    <div className={`nav-menu${open ? ' is-open' : ''}`} onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" className={`nav-menu__btn${active ? ' active' : ''}`} aria-expanded={open} aria-haspopup="true"
        onClick={() => setOpen((o) => !o)}>
        {t('nav.desks')}<ChevronDown size={13} />
        {active && <motion.span layoutId="nav-ink" className="nav__ink" transition={{ type: 'spring', stiffness: 520, damping: 40 }} />}
      </button>
      <div className="nav-menu__panel" role="menu">
        {DESKS.map((d) => (
          <NavLink key={d.to} to={d.to} role="menuitem">{t(d.nav as 'nav.calendar')}</NavLink>
        ))}
      </div>
    </div>
  )
}

function marketClock(now: Date): { label: string; cls: string } {
  const et = new Date(now.toLocaleString('en-US', { timeZone: 'America/New_York' }))
  const mins = et.getHours() * 60 + et.getMinutes()
  const wk = et.getDay() >= 1 && et.getDay() <= 5
  const hhmm = et.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false })
  if (wk && mins >= 570 && mins < 960) return { label: `${hhmm} ET · OPEN`, cls: 'is-open' }
  if (wk && ((mins >= 240 && mins < 570) || (mins >= 960 && mins < 1200))) return { label: `${hhmm} ET · EXT`, cls: 'is-ext' }
  return { label: `${hhmm} ET · CLOSED`, cls: '' }
}

export function Layout() {
  const { t } = useT()
  const [open, setOpen] = useState(false)
  const [palette, setPalette] = useState(false)
  const [now, setNow] = useState(() => new Date())
  const location = useLocation()
  useBuildCheck()
  useSpotlight()

  useEffect(() => { setOpen(false); window.scrollTo({ top: 0 }) }, [location.pathname])
  // the email link lands with #s=<session>; afterwards keep this browser's list in sync
  useEffect(() => { captureSession(); syncWatchlist() }, [])
  const { watchlist } = useAccount()
  // A title per page for the browser tab, history and crawlers that run the app (the
  // server-side one comes from api/routes/seo.py for the first load).
  useEffect(() => {
    const p = location.pathname
    const stock = p.match(/^\/predict\/([^/]+)/)
    const name = stock ? `${decodeURIComponent(stock[1]).toUpperCase()} earnings`
      : ({ '/brief': t('nav.brief'), '/arena': t('nav.arena'), '/model': t('nav.model'), '/strategy': t('nav.strategy'),
           '/autopilot': t('nav.autopilot'), '/library': t('nav.library'), '/markets': t('nav.markets'), '/oracle': t('nav.oracle'),
           '/pro': t('nav.pro'), '/about': t('nav.about'), '/radar': t('nav.radar'), '/contact': t('nav.contact'), '/legal': t('nav.legal') } as Record<string, string>)[p]
    document.title = name ? `${name} · SignAlpha` : 'SignAlpha · Earnings season, on autopilot'
  }, [location.pathname, t])
  // Anonymous visit count (api/routes/traffic.py): a random id kept in this browser, the
  // page, the referring site and any utm_source. No cookies, nothing personal.
  // A visit only counts once the browser has seen a person: a mouse move, a tap, a key or a
  // wheel. Headless renderers from cloud networks load pages and leave without any of
  // these; until 2026-12 they were ~95% of the "visitors". The owner's own browser (the
  // one with the admin token) is not counted.
  useEffect(() => {
    try {
      if (navigator.webdriver || localStorage.getItem('sa_admin')) return
      const q = new URLSearchParams(location.search)
      const utm = q.get('utm_source') || q.get('ref') || sessionStorage.getItem('sa_utm') || undefined
      if (utm) sessionStorage.setItem('sa_utm', utm)
      const send = () => {
        let vid = localStorage.getItem('sa_vid')
        if (!vid) { vid = Math.random().toString(36).slice(2) + Date.now().toString(36); localStorage.setItem('sa_vid', vid) }
        const first = !sessionStorage.getItem('sa_seen')
        sessionStorage.setItem('sa_seen', '1')
        const body = JSON.stringify({ path: location.pathname, vid, utm, w: window.innerWidth, h: true,
                                      lang: localStorage.getItem('sa_locale') || navigator.language,
                                      ref: first ? document.referrer || undefined : undefined })
        navigator.sendBeacon?.('/api/v1/t', new Blob([body], { type: 'application/json' }))
      }
      if (sessionStorage.getItem('sa_h')) { send(); return }
      const evs = ['pointermove', 'pointerdown', 'touchstart', 'keydown', 'wheel'] as const
      const go = () => { off(); sessionStorage.setItem('sa_h', '1'); send() }
      const off = () => evs.forEach((e) => window.removeEventListener(e, go))
      evs.forEach((e) => window.addEventListener(e, go, { passive: true }))
      return off
    } catch { /* storage blocked: skip */ }
  }, [location.pathname, location.search])
  const [community, setCommunity] = useState<{ community_url: string | null; telegram_channel: string | null } | null>(null)
  useEffect(() => { fetch('/api/v1/site/config').then((r) => (r.ok ? r.json() : null)).then(setCommunity).catch(() => {}) }, [])
  useEffect(() => {
    document.body.style.overflow = open ? 'hidden' : ''
    return () => { document.body.style.overflow = '' }
  }, [open])
  useEffect(() => { const id = setInterval(() => setNow(new Date()), 30_000); return () => clearInterval(id) }, [])
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); setPalette((p) => !p) }
      else if (e.key === '/' && !/input|textarea|select/i.test((e.target as HTMLElement)?.tagName ?? '')) { e.preventDefault(); setPalette(true) }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])

  const clock = marketClock(now)
  const all = [...JOURNEY, ...DESKS, ...META]

  const link = (l: { to: string; nav: string; step?: string }) => (
    <NavLink key={l.to} to={l.to} end={l.to === '/'}>
      {({ isActive }) => (
        <>
          {l.step && <span className="nav__step">{l.step}</span>}
          {t(l.nav as 'nav.calendar')}
          {isActive && <motion.span layoutId="nav-ink" className="nav__ink" transition={{ type: 'spring', stiffness: 520, damping: 40 }} />}
        </>
      )}
    </NavLink>
  )

  return (
    <div className="app-shell">
      <header className="masthead">
        <div className="masthead__row">
          <NavLink to="/" className="brand" aria-label="SignAlpha">
            <div className="brand-mark">
              <svg viewBox="0 0 24 24" fill="none" xmlns="http://www.w3.org/2000/svg">
                <path d="M2 14 H8 L10 9 L13 19 L15.5 5 L17.5 14 H22" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </div>
            <div className="brand-name">
              <span className="brand-name__sign">Sign</span><span className="brand-name__al">Alpha</span>
            </div>
          </NavLink>

          <LayoutGroup>
            <nav className="nav" aria-label="Primary">
              {JOURNEY.map(link)}
              <span className="nav__sep" />
              <DeskMenu />
              <span className="nav__sep" />
              {META.map(link)}
            </nav>
          </LayoutGroup>

          <div className="masthead__right">
            <span className={`mast-clock ${clock.cls}`}><i />{clock.label}</span>
            <button type="button" className="kbd-btn" onClick={() => setPalette(true)} aria-label={t('cmdk.aria')}>
              <Search size={13} /> <span className="kbd-btn__txt">{t('cmdk.button')}</span> <kbd>⌘K</kbd>
            </button>
            <LocaleToggle />
            <NavLink to="/radar" className={({ isActive }) => `mast-radar${isActive ? ' active' : ''}`}>
              ★ <span>{t('nav.radar')}</span>{watchlist.length > 0 && <i>{watchlist.length}</i>}
            </NavLink>
            <AuthWidget />
            <button className="nav-burger" onClick={() => setOpen((o) => !o)} aria-label="Menu">
              {open ? <X size={20} /> : <Menu size={20} />}
            </button>
          </div>
        </div>
        <Tape />
      </header>

      {open && <div className="nav-overlay" onClick={() => setOpen(false)} />}
      <nav className={`nav--mobile ${open ? 'nav--mobile-open' : ''}`}>
        <div className="nav--mobile-inner">
          <button type="button" className="nav--mobile-search" onClick={() => { setOpen(false); setPalette(true) }}>
            <Search size={15} /> {t('cmdk.button')}
          </button>
          {all.map((l) => (
            <NavLink key={l.to} to={l.to} end={l.to === '/'} className="nav--mobile-link">
              {'step' in l && <span className="nav__step">{l.step}</span>}{t(l.nav as 'nav.calendar')}
            </NavLink>
          ))}
          <div className="nav--mobile-foot"><LocaleToggle /></div>
        </div>
      </nav>

      <main className="app-main">
        <RouteBoundary key={location.pathname}>
          <div className="route-enter" key={location.pathname}>
            <Outlet />
            <JourneyRail />
          </div>
        </RouteBoundary>
      </main>

      <footer className="colophon">
        <span className="serif">SignAlpha</span>
        <span>{t('footer.line')}</span>
        <NavLink to="/legal">{t('nav.legal')}</NavLink>
        <NavLink to="/contact">{t('nav.contact')}</NavLink>
        {community?.community_url && <a href={community.community_url} target="_blank" rel="noreferrer">{t('nav.community')}</a>}
        {community?.telegram_channel && <a href={community.telegram_channel} target="_blank" rel="noreferrer">Telegram</a>}
      </footer>

      <CommandPalette open={palette} onClose={() => setPalette(false)} />
    </div>
  )
}
