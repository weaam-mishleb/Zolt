import { chainName } from '../utils/chainName.js'
import Price, { ils } from './Price.jsx'
import { storeLabel } from '../utils/storeLabel.js'
import ChainLogo from './ChainLogo.jsx'


/**
 * The winning basket, set as a shelf tag — the one loud element on the page.
 *
 * The fine print answers the two questions a shopper asks next: how much does
 * this save me compared with the next chain, and compared with the country.
 *
 * The national average is of shelf prices, so it is set against this basket
 * BEFORE its promotions; against the final total it would count them as savings.
 */
export default function PriceTag({ winner, runnerUp, city, itemCount, nationalAverage }) {
  const vsRunnerUp = runnerUp ? runnerUp.total - winner.total : 0
  const vsNational = nationalAverage != null ? nationalAverage - (winner.base_total ?? winner.total) : 0

  return (
    <section
      aria-label={`הסל הכי זול ב${city}`}
      className="tag-land relative overflow-hidden rounded-[var(--radius-tag)] bg-tag text-ink shadow-[0_2px_0_var(--color-tag-deep),0_0_0_1px_rgba(255,229,0,0.6),0_10px_44px_-6px_rgba(255,214,0,0.75)]"
    >
      <h2 className="bg-ink px-4 py-1.5 text-[0.8125rem] font-semibold text-tag sm:px-5">
        הסל הכי זול ב{city}
      </h2>

      <div className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2 px-4 pt-3 sm:px-5">
        <div className="flex min-w-0 items-center gap-3">
          <ChainLogo chainId={winner.chain_id} name={chainName(winner.chain_id, winner.chain_name)} size={44} />
          <div className="min-w-0">
            <p className="text-lg font-bold leading-tight sm:text-xl">{chainName(winner.chain_id, winner.chain_name)}</p>
            <p className="mt-0.5 break-words text-sm text-ink-soft">
              {storeLabel(winner)}
              {winner.address ? `, ${winner.address}` : ''}
            </p>
          </div>
        </div>
        <Price
          value={winner.total}
          srLabel="סך הכל"
          className="font-price text-[3.75rem] font-bold tracking-[0.01em] sm:text-[4.5rem]"
          agorotClassName="text-[0.42em] ms-[0.08em]"
        />
      </div>

      <div className="mx-4 mt-3 border-t-2 border-dashed border-ink/25 sm:mx-5" />

      <ul className="flex flex-wrap gap-x-5 gap-y-1 px-4 pb-3.5 pt-2.5 text-[0.8125rem] font-medium sm:px-5">
        {vsRunnerUp > 0.005 && (
          <li>
            <strong className="num font-bold">{ils.format(vsRunnerUp)}</strong> פחות מהסניף הזול של{' '}
            {chainName(runnerUp.chain_id, runnerUp.chain_name)}
          </li>
        )}
        {vsNational > 0.005 && (
          <li>
            <strong className="num font-bold">{ils.format(vsNational)}</strong> פחות מהממוצע הארצי, לפני מבצעים (אומדן)
          </li>
        )}
        {winner.total_savings > 0 && (
          <li>
            כולל <strong className="num font-bold">{ils.format(winner.total_savings)}</strong> הנחות מבצע
          </li>
        )}
        <li className="text-ink-soft">{itemCount === 1 ? 'מוצר אחד' : `${itemCount} מוצרים`}</li>
      </ul>
    </section>
  )
}
