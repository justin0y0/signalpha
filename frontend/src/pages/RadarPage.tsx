import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Bell, Check, Plus, X } from 'lucide-react'
import { PageHead } from '../components/PageHead'
import { authHeaders, setWatchlist, toggleWatch, useAccount } from '../lib/account'
import { useT } from '../i18n'
import './RadarPage.css'

/**
 * My stocks: the stocks a visitor follows, ordered by when they report, each with the one
 * call the model makes well (will this report move more than usual?), the stock's usual
 * earnings move, what options price, and what happened last time. The list works without
 * an account; signing in turns on the evening alert before and after each report.
 */
type Row = {
  ticker: string; name: string | null; band: number | null
  next?: { date: string; days: number; session: string | null; prob_move: number | null; tier: string | null; implied: number | null; expected?: boolean
    timing?: { days_vs_last_year: number | null; bucket: string | null; revised_from: string | null } }
  last?: { date: string; move: number | null; x_band: number | null; moved: boolean | null; flagged: boolean }
}
type Me = { email: string; verified?: boolean; tg_connected?: boolean; tg_link?: string; newsletter?: boolean }

const pct = (v: number | null | undefined, d = 1) => (v == null ? '—' : `${(v * 100).toFixed(d)}%`)
const SUGGEST = ['AAPL', 'NVDA', 'MSFT', 'TSLA', 'AMZN', 'META', 'GOOGL', 'NFLX']

export function RadarPage() {
  const { t, locale } = useT()
  const { session, watchlist } = useAccount()
  const [rows, setRows] = useState<Row[] | null>(null)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState<{ ticker: string; name: string }[]>([])
  const [me, setMe] = useState<Me | null>(null)
  const [email, setEmail] = useState('')
  const [sent, setSent] = useState<'idle' | 'sending' | 'sent' | 'error'>('idle')

  useEffect(() => {
    if (!watchlist.length) { setRows([]); return }
    fetch(`/api/v1/radar?tickers=${encodeURIComponent(watchlist.join(','))}`).then((r) => r.json()).then((d) => setRows(d.rows ?? [])).catch(() => setRows([]))
  }, [watchlist.join(',')])  // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!session) { setMe(null); return }
    fetch('/api/v1/auth/me', { headers: authHeaders() }).then((r) => (r.ok ? r.json() : null)).then(setMe).catch(() => setMe(null))
  }, [session])

  useEffect(() => {
    const s = q.trim()
    if (s.length < 1) { setHits([]); return }
    const id = setTimeout(() => {
      fetch(`/api/v1/search?q=${encodeURIComponent(s)}&limit=6`).then((r) => r.json()).then((d) => setHits(d.results ?? [])).catch(() => setHits([]))
    }, 150)
    return () => clearTimeout(id)
  }, [q])

  const add = (tk: string) => { if (!watchlist.includes(tk)) toggleWatch(tk); setQ(''); setHits([]) }
  const signIn = async (e: React.FormEvent) => {
    e.preventDefault()
    setSent('sending')
    try {
      const r = await fetch('/api/v1/auth/login', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email }) })
      const d = await r.json()
      setSent(d.ok === false ? 'error' : 'sent')
    } catch { setSent('error') }
  }
  const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(locale === 'zh' ? 'zh-CN' : 'en-US', { weekday: 'short', month: 'short', day: 'numeric' })
  const soon = useMemo(() => (rows ?? []).filter((r) => r.next && r.next.days <= 7).length, [rows])

  return (
    <div className="page-stack radar">
      <PageHead kicker={t('radar.kicker')} title={<>{t('radar.h.a')} <em>{t('radar.h.b')}</em></>} lede={t('radar.lede')} spike={0.55}>
        <div className="figs">
          <div><b>{watchlist.length}</b><span>{t('radar.fig.following')}</span></div>
          <div className="is-signal"><b>{soon}</b><span>{t('radar.fig.week')}</span></div>
        </div>
      </PageHead>

      <section className="radar__add">
        <div className="radar__search">
          <Plus size={14} />
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('radar.add')} aria-label={t('radar.add')}
            onKeyDown={(e) => { if (e.key === 'Enter' && hits[0]) add(hits[0].ticker) }} />
        </div>
        {hits.length > 0 && (
          <ul className="radar__hits">
            {hits.map((h) => (
              <li key={h.ticker}><button type="button" onClick={() => add(h.ticker)}><b>{h.ticker}</b> <span>{h.name}</span></button></li>
            ))}
          </ul>
        )}
        {watchlist.length === 0 && (
          <div className="radar__suggest">
            <span>{t('radar.try')}</span>
            {SUGGEST.map((s) => <button key={s} type="button" className="chip" onClick={() => add(s)}>+ {s}</button>)}
            <button type="button" className="chip" onClick={() => setWatchlist(SUGGEST)}>{t('radar.addAll')}</button>
          </div>
        )}
      </section>

      {rows && rows.length > 0 && (
        <div className="table-scroll">
          <table className="data-table radar__table">
            <thead>
              <tr>
                <th>{t('radar.col.stock')}</th><th>{t('radar.col.next')}</th><th className="r">{t('radar.col.risk')}</th>
                <th className="r">{t('radar.col.usual')}</th><th className="r">{t('radar.col.implied')}</th><th>{t('radar.col.last')}</th><th />
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.ticker} style={{ cursor: 'default' }}>
                  <td><Link to={`/predict/${r.ticker}`} className="radar__tk">{r.ticker}</Link><span className="radar__name">{r.name}</span></td>
                  <td>
                    {r.next ? (
                      <>
                        <b className="mono">{day(r.next.date)}</b>
                        <span className="radar__sub">
                          {r.next.session ? t(`when.${r.next.session.toLowerCase()}` as 'when.bmo') : t('radar.timeTba')}
                          {' · '}{r.next.days === 0 ? t('cal.today') : r.next.days === 1 ? t('cal.tomorrow') : t('cal.inDays', { n: r.next.days })}
                          {r.next.expected && <> · {t('radar.expected')}</>}
                          {r.next.timing && (r.next.timing.bucket === 'late' || r.next.timing.bucket === 'early') && r.next.timing.days_vs_last_year != null && (
                            <> · <span className={r.next.timing.bucket === 'late' ? 'is-down' : 'is-up'} title={t('radar.timing.tip')}>
                              {t(r.next.timing.bucket === 'late' ? 'radar.late' : 'radar.early', { d: Math.abs(r.next.timing.days_vs_last_year) })}</span></>
                          )}
                          {r.next.timing?.revised_from && <> · <span title={r.next.timing.revised_from}>{t('radar.moved')}</span></>}
                        </span>
                      </>
                    ) : <span className="radar__sub">{t('radar.noDate')}</span>}
                  </td>
                  <td className="r">
                    {r.next?.prob_move != null ? (
                      <>
                        <b className={`mono ${r.next.tier === 'breakout' ? 'is-signal' : ''}`}>{pct(r.next.prob_move, 0)}</b>
                        {r.next.tier === 'breakout' && <span className="radar__flag">{t('radar.flagged')}</span>}
                      </>
                    ) : <span className="radar__sub" title={t('radar.notScored.tip')}>{r.next ? t('radar.notScored') : '—'}</span>}
                  </td>
                  <td className="r mono">{r.band != null ? `±${pct(r.band)}` : '—'}</td>
                  <td className="r mono">{r.next?.implied != null ? `±${pct(r.next.implied)}` : '—'}</td>
                  <td>
                    {r.last?.move != null ? (
                      <span className="radar__last">
                        <b className={`mono ${r.last.move >= 0 ? 'is-up' : 'is-down'}`}>{r.last.move >= 0 ? '+' : '−'}{pct(Math.abs(r.last.move))}</b>
                        {r.last.x_band != null && <span className="radar__sub"> {r.last.x_band.toFixed(1)}× {t('radar.usual')}</span>}
                        {r.last.flagged && <span className="radar__sub"> · {r.last.moved ? t('radar.calledRight') : t('radar.calledWrong')}</span>}
                      </span>
                    ) : '—'}
                  </td>
                  <td className="r"><button type="button" className="radar__rm" onClick={() => toggleWatch(r.ticker)} aria-label={t('watch.remove')}><X size={13} /></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {rows && rows.length > 0 && <p className="page-note">{t('radar.note')}</p>}

      <section className="radar__alerts paper">
        <h3><Bell size={15} /> {t('radar.alerts.h')}</h3>
        {me ? (
          <ul>
            <li><Check size={13} /> {t('radar.alerts.email', { email: me.email })}</li>
            {me.tg_connected
              ? <li><Check size={13} /> {t('radar.alerts.tgOn')}</li>
              : me.tg_link && <li><a href={me.tg_link} target="_blank" rel="noreferrer">{t('radar.alerts.tg')} →</a></li>}
          </ul>
        ) : sent === 'sent' ? (
          <p>{t('radar.alerts.sent')}</p>
        ) : (
          <form onSubmit={signIn} className="radar__form">
            <p>{t('radar.alerts.p')}</p>
            <div>
              <input type="email" required placeholder="you@email.com" value={email} onChange={(e) => setEmail(e.target.value)} aria-label="email" />
              <button type="submit" className="btn btn-primary" disabled={sent === 'sending'}>{sent === 'sending' ? '…' : t('radar.alerts.cta')}</button>
            </div>
            {sent === 'error' && <p className="radar__err">{t('radar.alerts.err')}</p>}
            <p className="radar__fine">{t('radar.alerts.fine')}</p>
          </form>
        )}
      </section>
    </div>
  )
}
