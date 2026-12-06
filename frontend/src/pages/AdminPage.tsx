import { useState, useEffect, useCallback } from 'react'
import { useT } from '../i18n'

type Urow = {
  email: string; name?: string; role?: string; tier?: string; verified?: boolean;
  tg_connected?: boolean; created_at?: string; last_seen?: string; trial_ends_at?: string
}
type Data = {
  total: number; verified: number; telegram_connected: number;
  by_role: { role: string; n: number }[]; users: Urow[]
}

type Traffic = {
  days: number
  totals: { visitors: number; views: number; users: number; verified: number; waitlist: number; raw_visitors: number }
  daily: { day: string; visitors: number; views: number }[]
  signups: { day: string; n: number }[]
  pages: { path: string; views: number; visitors: number }[]
  stocks: { path: string; visitors: number }[]
  referrers: { source: string; visitors: number }[]
  campaigns: { utm: string; visitors: number }[]
  devices: { device: string; visitors: number }[]
}

/** Visits, sources and pages from the site's own anonymous beacon (api/routes/traffic.py). */
function TrafficPanel({ token }: { token: string }) {
  const [d, setD] = useState<Traffic | null>(null)
  const [days, setDays] = useState(30)
  const [all, setAll] = useState(false)
  useEffect(() => {
    fetch(`/api/v1/admin/traffic?days=${days}${all ? '&all=1' : ''}`, { headers: { 'X-Admin-Token': token } })
      .then((r) => (r.ok ? r.json() : null)).then(setD).catch(() => setD(null))
  }, [token, days, all])
  const preview = async () => {
    const r = await fetch('/api/v1/auth/admin/newsletter', { headers: { 'X-Admin-Token': token } })
    if (!r.ok) return
    const url = URL.createObjectURL(new Blob([await r.text()], { type: 'text/html' }))
    window.open(url, '_blank')
  }
  if (!d) return null
  const max = Math.max(1, ...d.daily.map((x) => x.visitors))
  const list = (rows: { k: string; v: number }[]) => (
    <table className="adm-table adm-mini"><tbody>
      {rows.map((r) => <tr key={r.k}><td className="adm-mono">{r.k}</td><td className="adm-c">{r.v}</td></tr>)}
      {rows.length === 0 && <tr><td className="adm-empty">—</td></tr>}
    </tbody></table>
  )
  return (
    <section className="adm-traffic">
      <div className="adm-head">
        <h2 className="adm-h2">Traffic · last {d.days} days</h2>
        <div className="adm-head-actions">
          {[7, 30, 90].map((n) => <button key={n} className={'adm-ghost' + (days === n ? ' is-on' : '')} onClick={() => setDays(n)}>{n}d</button>)}
          <button className={'adm-ghost' + (all ? ' is-on' : '')} onClick={() => setAll(!all)} title="Include hits from browsers that never moved a mouse, tapped or typed (mostly cloud bots)">{all ? 'All hits' : 'People only'}</button>
          <button className="adm-ghost" onClick={preview}>Preview Sunday email</button>
        </div>
      </div>
      <div className="adm-stats">
        <div className="adm-stat"><div className="adm-stat-n">{d.totals.visitors}</div><div className="adm-stat-l">{all ? 'visitors (all hits)' : `people · ${d.totals.raw_visitors} raw hits`}</div></div>
        <div className="adm-stat"><div className="adm-stat-n">{d.totals.views}</div><div className="adm-stat-l">page views</div></div>
        <div className="adm-stat"><div className="adm-stat-n">{d.totals.users}</div><div className="adm-stat-l">accounts ({d.totals.verified} verified)</div></div>
        <div className="adm-stat"><div className="adm-stat-n">{d.totals.waitlist}</div><div className="adm-stat-l">said what they'd pay for</div></div>
      </div>
      <div className="adm-bars" title="visitors per day">
        {d.daily.map((x) => <div key={x.day} className="adm-bar" style={{ height: `${(x.visitors / max) * 100}%` }} title={`${x.day}: ${x.visitors} visitors, ${x.views} views`} />)}
      </div>
      <div className="adm-grid">
        <div><h3>Where they came from</h3>{list(d.referrers.map((r) => ({ k: r.source, v: r.visitors })))}</div>
        <div><h3>Pages</h3>{list(d.pages.map((r) => ({ k: r.path, v: r.visitors })))}</div>
        <div><h3>Stocks looked up</h3>{list(d.stocks.map((r) => ({ k: r.path.replace('/predict/', ''), v: r.visitors })))}</div>
        <div><h3>Campaigns (utm_source)</h3>{list(d.campaigns.map((r) => ({ k: r.utm, v: r.visitors })))}<h3>Devices</h3>{list(d.devices.map((r) => ({ k: r.device, v: r.visitors })))}</div>
      </div>
    </section>
  )
}

const fmtDate = (s?: string) => {
  if (!s) return '—'
  try { return new Date(s).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) }
  catch { return '—' }
}

export function AdminPage() {
  const { t } = useT()
  const [token, setToken] = useState<string>(() => localStorage.getItem('sa_admin') || '')
  const [input, setInput] = useState('')
  const [data, setData] = useState<Data | null>(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)

  const load = useCallback(async (tok: string) => {
    if (!tok) return
    setLoading(true); setErr('')
    try {
      const r = await fetch('/api/v1/auth/admin/users', { headers: { 'X-Admin-Token': tok } })
      if (r.status === 401) { setErr('Wrong admin token.'); setData(null); localStorage.removeItem('sa_admin'); setToken(''); return }
      if (!r.ok) { setErr('Failed to load (' + r.status + ').'); return }
      const d = await r.json()
      setData(d)
    } catch {
      setErr('Network error.')
    } finally {
      setLoading(false)
    }
  }, [])

  useEffect(() => { if (token) load(token) }, [token, load])

  const unlock = () => {
    const t = input.trim()
    if (!t) return
    localStorage.setItem('sa_admin', t); setToken(t); setInput('')
  }
  const lock = () => { localStorage.removeItem('sa_admin'); setToken(''); setData(null); setErr('') }

  return (
    <div className="adm-wrap">
      <style>{CSS}</style>

      {!data ? (
        <div className="adm-gate">
          <div className="adm-eyebrow">{t('adm.eyebrow')}</div>
          <h1 className="adm-gate-title">{t('adm.gate.title')}</h1>
          <p className="adm-gate-sub">{t('adm.gate.sub')}</p>
          <input className="adm-input" type="password" placeholder={t('adm.gate.placeholder')} value={input}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => { if (e.key === 'Enter') unlock() }} />
          {err && <div className="adm-err">{err}</div>}
          <button className="adm-btn" onClick={unlock} disabled={loading}>
            {loading ? 'Checking…' : 'Unlock'}
          </button>
        </div>
      ) : (
        <div className="adm-dash">
          <div className="adm-head">
            <div>
              <div className="adm-eyebrow">{t('adm.eyebrow')}</div>
              <h1 className="adm-h1">{t('adm.users')}</h1>
            </div>
            <div className="adm-head-actions">
              <button className="adm-ghost" onClick={() => load(token)} disabled={loading}>
                {loading ? '…' : 'Refresh'}
              </button>
              <button className="adm-ghost" onClick={lock}>{t('adm.lock')}</button>
            </div>
          </div>

          <TrafficPanel token={token} />

          <div className="adm-stats">
            <div className="adm-stat">
              <div className="adm-stat-n">{data.total}</div>
              <div className="adm-stat-l">{t('adm.stat.signups')}</div>
            </div>
            <div className="adm-stat">
              <div className="adm-stat-n">{data.verified}</div>
              <div className="adm-stat-l">{t('adm.stat.verified')}</div>
            </div>
            <div className="adm-stat">
              <div className="adm-stat-n adm-cyan">{data.telegram_connected}</div>
              <div className="adm-stat-l">{t('adm.stat.telegram')}</div>
            </div>
          </div>

          {data.by_role?.length > 0 && (
            <div className="adm-roles">
              {data.by_role.map(r => (
                <span key={r.role} className="adm-role-chip">{r.role} <b>{r.n}</b></span>
              ))}
            </div>
          )}

          <div className="adm-table-wrap">
            <table className="adm-table">
              <thead>
                <tr>
                  <th>{t('col.email')}</th><th>{t('col.name')}</th><th>{t('col.role')}</th><th>{t('col.tier')}</th>
                  <th className="adm-c">{t('adm.th.verified')}</th><th className="adm-c">{t('adm.th.tg')}</th>
                  <th className="adm-c">{t('adm.th.joined')}</th><th className="adm-c">{t('adm.th.lastSeen')}</th>
                </tr>
              </thead>
              <tbody>
                {data.users.map(u => (
                  <tr key={u.email}>
                    <td className="adm-mono">{u.email}</td>
                    <td>{u.name || '—'}</td>
                    <td>{u.role || '—'}</td>
                    <td><span className={'adm-tier ' + (u.tier === 'free_trial' || u.tier === 'beta' ? 'trial' : 'paid')}>{u.tier || '—'}</span></td>
                    <td className="adm-c">{u.verified ? <span className="adm-ok">✓</span> : <span className="adm-dim">—</span>}</td>
                    <td className="adm-c">{u.tg_connected ? <span className="adm-dot" /> : <span className="adm-dim">—</span>}</td>
                    <td className="adm-c adm-dim">{fmtDate(u.created_at)}</td>
                    <td className="adm-c adm-dim">{fmtDate(u.last_seen)}</td>
                  </tr>
                ))}
                {data.users.length === 0 && (
                  <tr><td colSpan={8} className="adm-empty">{t('adm.empty')}</td></tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  )
}

const CSS = `
.adm-wrap{min-height:100vh;background:#0c0b0a;color:#f2ecdf;
  font-family:var(--font-sans,Inter,system-ui,sans-serif);
  background-image:radial-gradient(800px 400px at 80% -10%,rgba(245, 181, 68,.10),transparent 60%),
    radial-gradient(700px 380px at 5% 0%,rgba(143, 199, 255,.08),transparent 60%);
  padding:48px 24px;display:flex;justify-content:center}
.adm-eyebrow{font-family:var(--font-mono,monospace);font-size:11px;letter-spacing:.28em;
  color:var(--accent-cyan,#f5b544);text-transform:uppercase;margin-bottom:12px}
.adm-gate{max-width:380px;width:100%;margin-top:14vh;text-align:center;
  background:rgba(26, 24, 22,.6);border:1px solid rgba(236, 226, 205,.14);border-radius:18px;padding:38px 32px;
  backdrop-filter:blur(14px)}
.adm-gate-title{font-size:24px;font-weight:700;letter-spacing:-.02em;margin:0 0 8px}
.adm-gate-sub{color:#9a9184;font-size:14px;line-height:1.55;margin:0 0 22px}
.adm-input{width:100%;font-family:var(--font-mono,monospace);font-size:14px;color:#f2ecdf;
  background:#0a0f1c;border:1px solid rgba(236, 226, 205,.16);border-radius:11px;
  padding:12px 14px;outline:none;margin-bottom:12px}
.adm-input:focus{border-color:var(--accent-cyan,#f5b544)}
.adm-btn{width:100%;font-weight:600;font-size:14px;color:#0c0b0a;
  background:linear-gradient(120deg,var(--accent-cyan,#f5b544),#ffd58a);border:none;border-radius:11px;
  padding:12px;cursor:pointer}
.adm-btn:disabled{opacity:.6;cursor:default}
.adm-err{font-size:12.5px;color:var(--down,#ff7d6b);margin-bottom:12px}
.adm-dash{max-width:1000px;width:100%}
.adm-head{display:flex;justify-content:space-between;align-items:flex-end;margin-bottom:26px;gap:16px}
.adm-h1{font-size:28px;font-weight:740;letter-spacing:-.02em;margin:0}
.adm-head-actions{display:flex;gap:8px}
.adm-ghost{font-size:13px;color:#d9d1c0;background:rgba(26, 24, 22,.6);
  border:1px solid rgba(236, 226, 205,.16);border-radius:10px;padding:8px 16px;cursor:pointer}
.adm-ghost:hover{border-color:rgba(236, 226, 205,.32)}
.adm-ghost:disabled{opacity:.5;cursor:default}
.adm-stats{display:grid;grid-template-columns:repeat(3,1fr);gap:14px;margin-bottom:18px}
.adm-stat{background:rgba(26, 24, 22,.55);border:1px solid rgba(236, 226, 205,.13);border-radius:15px;padding:20px 22px}
.adm-stat-n{font-size:34px;font-weight:760;letter-spacing:-.02em;line-height:1}
.adm-cyan{color:var(--accent-cyan,#f5b544)}
.adm-stat-l{font-size:12.5px;color:#9a9184;margin-top:8px}
.adm-roles{display:flex;flex-wrap:wrap;gap:8px;margin-bottom:22px}
.adm-role-chip{font-size:12px;color:#d9d1c0;background:rgba(26, 24, 22,.5);
  border:1px solid rgba(236, 226, 205,.13);border-radius:999px;padding:5px 13px}
.adm-role-chip b{color:#f2ecdf;margin-left:3px}
.adm-table-wrap{background:rgba(26, 24, 22,.45);border:1px solid rgba(236, 226, 205,.12);
  border-radius:15px;overflow:hidden;overflow-x:auto}
.adm-table{width:100%;border-collapse:collapse;font-size:13px;min-width:720px}
.adm-table th{text-align:left;font-size:11px;letter-spacing:.04em;text-transform:uppercase;
  color:#9a9184;font-weight:600;padding:13px 16px;border-bottom:1px solid rgba(236, 226, 205,.12);background:rgba(0,0,0,.18)}
.adm-table td{padding:12px 16px;border-bottom:1px solid rgba(236, 226, 205,.07);color:#d9d1c0}
.adm-table tr:last-child td{border-bottom:none}
.adm-table tr:hover td{background:rgba(245, 181, 68,.03)}
.adm-c{text-align:center}
.adm-mono{font-family:var(--font-mono,monospace);font-size:12.5px;color:#f2ecdf}
.adm-dim{color:#7d7568}
.adm-ok{color:var(--up,#63e6a8);font-weight:700}
.adm-dot{display:inline-block;width:8px;height:8px;border-radius:50%;
  background:var(--up,#63e6a8);box-shadow:0 0 8px var(--up,#63e6a8)}
.adm-tier{font-family:var(--font-mono,monospace);font-size:11px;padding:3px 8px;border-radius:6px}
.adm-tier.trial{color:#f5b544;background:rgba(245, 181, 68,.1)}
.adm-tier.paid{color:var(--up,#63e6a8);background:rgba(99, 230, 168,.1)}
.adm-empty{text-align:center;color:#7d7568;padding:30px}
@media(max-width:680px){.adm-stats{grid-template-columns:1fr}}
.adm-traffic{margin:0 0 28px}
.adm-h2{font-family:var(--font-display);font-size:1.3rem;font-weight:430;margin:0}
.adm-ghost.is-on{border-color:var(--signal);color:var(--text-primary)}
.adm-bars{display:flex;align-items:flex-end;gap:3px;height:90px;margin:14px 0 18px;padding:6px;border:1px solid var(--border);border-radius:var(--radius-sm)}
.adm-bar{flex:1;min-height:2px;background:var(--signal);opacity:.85;border-radius:2px 2px 0 0}
.adm-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:16px}
.adm-grid h3{font:600 .62rem var(--font-mono);letter-spacing:.1em;text-transform:uppercase;color:var(--text-tertiary);margin:0 0 6px}
.adm-mini td{padding:4px 8px;font-size:.78rem}
`
