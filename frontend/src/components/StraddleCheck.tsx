import { useEffect, useMemo, useRef, useState } from 'react'
import { motion } from 'framer-motion'
import { Crosshair } from 'lucide-react'
import { useT } from '../i18n'

/**
 * Straddle Check — "is the move priced?" for one stock.
 *
 * Every past earnings reaction is a dot, placed by its size; colour is the direction.
 * Two reference lines: the stock's usual move (its band) and what the straddle is
 * pricing for the next report. Drag anywhere on the plot to ask "how often has this
 * name moved more than X?".
 *
 * This is description, not prediction — the honest version of the comparison options
 * traders pay data vendors for. The one forward-looking number on the card is the
 * breakout model's, labelled as such.
 */

type Payload = {
  ticker: string
  band: number | null
  history: { date: string; move: number }[]
  next: { earnings_date: string; implied_move_pct: number | null; prob_move: number | null; move_tier: string | null; timing?: Timing | null } | null
  straddles?: Book
}
type Book = {
  rows: { date: string; implied: number | null; moved: number | null; ret_close: number; ret_open: number | null }[]
  all: { n: number; mean: number; won: number; mean_open: number | null; won_open: number | null; since: string | null; stocks: number } | null
}
type Timing = {
  days_vs_last_year: number | null; last_year: string | null; bucket: string | null
  history: { n: number; excess: number; fell: number } | null; revised_from: string | null; revised_seen: string | null
}

const W = 640
const H = 150
const PAD = 18
const R = 4.2

export function StraddleCheck({ ticker }: { ticker: string }) {
  const { t } = useT()
  const [data, setData] = useState<Payload | null>(null)
  const [thr, setThr] = useState<number | null>(null)
  const [drag, setDrag] = useState(false)
  const svgRef = useRef<SVGSVGElement | null>(null)

  useEffect(() => {
    let alive = true
    fetch(`/api/v1/moves/${encodeURIComponent(ticker)}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => { if (alive) setData(d) })
      .catch(() => { if (alive) setData(null) })
    return () => { alive = false }
  }, [ticker])

  const implied = data?.next?.implied_move_pct ?? null
  const band = data?.band ?? null
  const moves = useMemo(() => (data?.history ?? []).map((h) => ({ ...h, abs: Math.abs(h.move) })), [data])

  const xmax = useMemo(() => {
    const m = Math.max(0.02, ...moves.map((x) => x.abs), implied ?? 0, band ?? 0)
    return Math.min(0.3, m * 1.08)
  }, [moves, implied, band])
  const x = (v: number) => PAD + (Math.min(v, xmax) / xmax) * (W - 2 * PAD)
  const inv = (px: number) => Math.max(0, Math.min(xmax, ((px - PAD) / (W - 2 * PAD)) * xmax))

  // Beeswarm: stack dots in columns so ties stay visible instead of overprinting.
  const dots = useMemo(() => {
    const cols = new Map<number, number>()
    const sorted = [...moves].sort((a, b) => a.abs - b.abs)
    return sorted.map((m) => {
      const cx = PAD + (Math.min(m.abs, xmax) / xmax) * (W - 2 * PAD)
      const col = Math.round(cx / (R * 2.1))
      const k = cols.get(col) ?? 0
      cols.set(col, k + 1)
      const lane = k % 2 === 0 ? k / 2 : -(k + 1) / 2
      return { ...m, cx, cy: H / 2 + lane * (R * 2.15) }
    })
  }, [moves, xmax])

  const active = thr ?? implied ?? band ?? null
  const n = moves.length
  const over = active != null ? moves.filter((m) => m.abs > active).length : 0
  const meanAbs = n ? moves.reduce((s, m) => s + m.abs, 0) / n : null
  const overImplied = implied != null ? moves.filter((m) => m.abs > implied).length : null
  const recent = moves.slice(-8)
  const recentMean = recent.length ? recent.reduce((s, m) => s + m.abs, 0) / recent.length : null

  if (!data || n < 4) return null

  const pointer = (clientX: number) => {
    const svg = svgRef.current
    if (!svg) return
    const r = svg.getBoundingClientRect()
    setThr(inv(((clientX - r.left) / r.width) * W))
  }

  const ratio = implied && meanAbs ? meanAbs / implied : null

  return (
    <motion.div className="card straddle" initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.3 }}>
      <div className="straddle__head">
        <h3 className="card-title"><Crosshair size={12} style={{ marginRight: 6, verticalAlign: 'middle' }} />{t('straddle.title')}</h3>
        <span className="straddle__pro">{t('pro.badge.beta')}</span>
      </div>
      <p className="straddle__lede">{t('straddle.lede', { n })}</p>

      <div className="straddle__cells">
        <div><span>{t('straddle.cell.usual')}</span><b>{band != null ? `±${(band * 100).toFixed(1)}%` : '—'}</b></div>
        <div><span>{t('straddle.cell.avg')}</span><b>{meanAbs != null ? `±${(meanAbs * 100).toFixed(1)}%` : '—'}</b>
          {recentMean != null && <i>{t('straddle.cell.recent', { v: (recentMean * 100).toFixed(1) })}</i>}</div>
        <div className="is-amber"><span>{t('straddle.cell.implied')}</span><b>{implied != null ? `±${(implied * 100).toFixed(1)}%` : '—'}</b>
          {overImplied != null && <i>{t('straddle.cell.exceeded', { k: overImplied, n })}</i>}</div>
        <div><span>{t('straddle.cell.ratio')}</span><b>{ratio != null ? `${ratio.toFixed(2)}×` : '—'}</b>
          {ratio != null && <i>{ratio >= 1 ? t('straddle.cell.ratioHi') : t('straddle.cell.ratioLo')}</i>}</div>
      </div>

      <svg
        ref={svgRef}
        className="straddle__plot"
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label={t('straddle.aria', { ticker: data.ticker })}
        onPointerDown={(e) => { (e.target as Element).setPointerCapture?.(e.pointerId); setDrag(true); pointer(e.clientX) }}
        onPointerMove={(e) => { if (drag || e.pointerType === 'mouse') pointer(e.clientX) }}
        onPointerUp={() => setDrag(false)}
        onPointerLeave={() => { if (!drag) setThr(null) }}
      >
        <line x1={PAD} x2={W - PAD} y1={H / 2} y2={H / 2} className="straddle__axis" />
        {active != null && (
          <rect x={x(active)} y={6} width={Math.max(0, W - PAD - x(active))} height={H - 28} className="straddle__over" />
        )}
        {band != null && <g><line x1={x(band)} x2={x(band)} y1={8} y2={H - 22} className="straddle__band" /><text x={x(band)} y={H - 8} className="straddle__lbl">{t('straddle.lbl.usual')}</text></g>}
        {implied != null && <g><line x1={x(implied)} x2={x(implied)} y1={8} y2={H - 22} className="straddle__implied" /><text x={x(implied)} y={H - 8} className="straddle__lbl straddle__lbl--amber">{t('straddle.lbl.implied')}</text></g>}
        {dots.map((d) => (
          <circle key={d.date} cx={d.cx} cy={d.cy} r={R}
            className={`straddle__dot ${d.move >= 0 ? 'is-up' : 'is-down'}${active != null && d.abs > active ? ' is-over' : ''}`}>
            <title>{`${d.date}: ${d.move >= 0 ? '+' : ''}${(d.move * 100).toFixed(2)}%`}</title>
          </circle>
        ))}
        {active != null && (
          <g pointerEvents="none">
            <line x1={x(active)} x2={x(active)} y1={4} y2={H - 22} className="straddle__thr" />
            <text x={Math.min(x(active) + 6, W - 120)} y={16} className="straddle__thrlbl">±{(active * 100).toFixed(1)}%</text>
          </g>
        )}
        {[0, xmax / 2, xmax].map((v) => <text key={v} x={x(v)} y={H - 22 + 12} className="straddle__tick">{(v * 100).toFixed(0)}%</text>)}
      </svg>

      <p className="straddle__read">
        {active != null && t('straddle.read', { v: (active * 100).toFixed(1), k: over, n, p: Math.round((over / n) * 100) })}
        {thr == null && <span className="tertiary"> {t('straddle.hint')}</span>}
      </p>
      {data.next?.prob_move != null && (
        <p className="straddle__model">
          {t('straddle.model', { p: Math.round(data.next.prob_move * 100), tier: t(`move.${data.next.move_tier ?? 'normal'}` as 'move.normal') })}
        </p>
      )}
      {(() => {
        const tm = data.next?.timing
        if (!tm) return null
        const lines: string[] = []
        if (tm.history && tm.days_vs_last_year != null && (tm.bucket === 'late' || tm.bucket === 'early')) {
          lines.push(t(tm.bucket === 'late' ? 'timing.late' : 'timing.early', {
            d: Math.abs(tm.days_vs_last_year), prev: tm.last_year ?? '', n: tm.history.n.toLocaleString(),
            ex: `${Math.abs(tm.history.excess * 100).toFixed(2)} pts`, fell: `${Math.round(tm.history.fell * 100)}%`,
          }))
        }
        if (tm.revised_from) lines.push(t('timing.revised', { from: tm.revised_from, seen: tm.revised_seen ?? '' }))
        return lines.length ? <p className="straddle__timing"><b>{t('timing.label')}</b> · {lines.join(' ')}</p> : null
      })()}
      {(() => {
        const bk = data.straddles
        if (!bk || (!bk.rows.length && !bk.all)) return null
        const rows = bk.rows.slice(-8).reverse()
        const won = bk.rows.filter((r) => r.ret_close > 0).length
        const avg = bk.rows.length ? bk.rows.reduce((a, r) => a + r.ret_close, 0) / bk.rows.length : null
        const sg = (v: number) => `${v >= 0 ? '+' : '−'}${Math.abs(v * 100).toFixed(0)}%`
        return (
          <div className="straddle__book">
            <h4>{t('straddle.book.h')}</h4>
            {bk.rows.length > 0 && avg != null && (
              <>
                <p>{t('straddle.book.p', { k: won, n: bk.rows.length, avg: sg(avg) })}</p>
                <div className="table-scroll">
                  <table className="data-table">
                    <thead><tr><th>{t('straddle.book.col.date')}</th><th className="r">{t('straddle.book.col.priced')}</th><th className="r">{t('straddle.book.col.moved')}</th><th className="r">{t('straddle.book.col.pl')}</th></tr></thead>
                    <tbody>
                      {rows.map((r) => (
                        <tr key={r.date} style={{ cursor: 'default' }}>
                          <td className="mono">{r.date}</td>
                          <td className="r mono">{r.implied != null ? `±${(r.implied * 100).toFixed(1)}%` : '—'}</td>
                          <td className="r mono">{r.moved != null ? `±${(r.moved * 100).toFixed(1)}%` : '—'}</td>
                          <td className={`r mono ${r.ret_close >= 0 ? 'is-up' : 'is-down'}`}>{sg(r.ret_close)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </>
            )}
            {bk.all && <p className="straddle__fine">{t('straddle.book.all', {
              n: bk.all.n.toLocaleString(), since: bk.all.since ?? '2024', avg: sg(bk.all.mean), won: `${Math.round(bk.all.won * 100)}%`,
              avgOpen: bk.all.mean_open != null ? sg(bk.all.mean_open) : '—', wonOpen: bk.all.won_open != null ? `${Math.round(bk.all.won_open * 100)}%` : '—',
            })}</p>}
          </div>
        )
      })()}
      <p className="straddle__fine">{t('straddle.fine')}</p>
    </motion.div>
  )
}
