import { chainName } from '../utils/chainName.js'
import { ChevronLeft } from 'lucide-react'
import { storeLabel } from '../utils/storeLabel.js'
import ChainLogo from './ChainLogo.jsx'
import Price from './Price.jsx'


/**
 * Every branch in the city, cheapest first, with a bar the length of its total.
 *
 * The numbers are a real ranking, which is why they are shown. The bar lets a
 * shopper see at a glance whether second place is a few shekels behind or far
 * off, something a column of totals makes them work out. A branch missing items
 * is listed after the complete ones, because its total is partial and would
 * otherwise look like a bargain.
 */
export default function StoreRanking({ stores, winnerStoreId, onSelect }) {
  const max = Math.max(...stores.map((s) => s.total || 0), 1)
  let place = 0

  return (
    <section aria-labelledby="ranking-title">
      <h3 id="ranking-title" className="mb-2 text-sm font-semibold text-ink-soft">
        כל הסניפים בעיר
      </h3>
      <ol className="overflow-hidden rounded-[var(--radius-card)] border border-line bg-white">
        {stores.map((s) => {
          const isWinner = s.store_id === winnerStoreId
          const complete = s.is_complete
          if (complete) place += 1
          return (
            <li key={s.store_id} className="border-b border-line last:border-b-0">
              <button
                type="button"
                onClick={() => onSelect?.(s.store_id)}
                className="group grid w-full grid-cols-[2rem_1fr_auto_1rem] items-center gap-x-3 px-3 py-3 text-right transition-colors hover:bg-wash sm:px-4"
              >
                <span
                  className={`num grid h-7 w-7 place-items-center rounded-full text-sm font-bold ${
                    isWinner ? 'bg-tag text-ink' : complete ? 'bg-wash text-ink-soft' : 'bg-alert-soft text-alert'
                  }`}
                >
                  <span className="sr-only">{complete ? 'מקום ' : 'סכום חלקי'}</span>
                  {complete ? place : <span aria-hidden="true">!</span>}
                </span>

                <span className="flex min-w-0 items-start gap-2.5">
                <ChainLogo chainId={s.chain_id} name={chainName(s.chain_id, s.chain_name)} size={32} className="mt-0.5" />
                <span className="min-w-0 flex-1">
                  <span className="block break-words font-semibold leading-tight">{chainName(s.chain_id, s.chain_name)}</span>
                  <span className="block break-words text-[0.8125rem] text-mute">
                    {storeLabel(s)}
                    {s.address ? `, ${s.address}` : ''}
                  </span>
                  <span className="mt-1.5 flex items-center gap-2">
                    <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-wash">
                      <span
                        className={`block h-full rounded-full ${
                          isWinner ? 'bg-ink' : complete ? 'bg-ink/35' : 'bg-alert/40'
                        }`}
                        style={{ width: `${Math.max(6, (s.total / max) * 100)}%` }}
                      />
                    </span>
                    {!complete ? (
                      <span className="shrink-0 text-xs font-semibold text-alert">
                        {s.missing_count === 1 ? 'חסר מוצר' : `חסרים ${s.missing_count}`}
                      </span>
                    ) : s.pct_above_cheapest > 0 ? (
                      <span dir="ltr" className="num shrink-0 text-xs font-semibold text-alert">
                        +{s.pct_above_cheapest}%
                        <span className="sr-only" dir="rtl"> יותר מהזול</span>
                      </span>
                    ) : null}
                  </span>
                </span>
                </span>

                <Price
                  value={s.total}
                  className={`text-lg font-bold ${complete ? '' : 'text-mute'}`}
                  agorotClassName="text-[0.6em]"
                />
                <ChevronLeft
                  size={16}
                  aria-hidden="true"
                  className="text-mute transition-transform group-hover:-translate-x-0.5"
                />
              </button>
            </li>
          )
        })}
      </ol>
    </section>
  )
}
