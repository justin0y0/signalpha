import { Star } from 'lucide-react'
import { toggleWatch, useAccount } from '../lib/account'
import { useT } from '../i18n'

/** Follow / unfollow a stock. A span, not a button, so it can sit inside a clickable row. */
export function StarButton({ ticker, label = false }: { ticker: string; label?: boolean }) {
  const { t } = useT()
  const { watchlist } = useAccount()
  const on = watchlist.includes(ticker.toUpperCase())
  const flip = (e: React.MouseEvent | React.KeyboardEvent) => { e.preventDefault(); e.stopPropagation(); toggleWatch(ticker) }
  return (
    <span role="button" tabIndex={0} className={`star-btn${on ? ' is-on' : ''}${label ? ' has-label' : ''}`}
      aria-pressed={on} aria-label={on ? t('watch.remove') : t('watch.add')} title={on ? t('watch.remove') : t('watch.add')}
      onClick={flip} onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') flip(e) }}>
      <Star size={label ? 14 : 13} fill={on ? 'currentColor' : 'none'} />
      {label && <span>{on ? t('watch.following') : t('watch.follow')}</span>}
    </span>
  )
}
