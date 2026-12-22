import { useEffect, useState } from 'react'
import { ChevronLeft } from 'lucide-react'
import { getChains } from '../api'
import ChainLogo from './ChainLogo.jsx'
import { chainName } from '../utils/chainName.js'

/**
 * The home page's door into "my branch": the biggest chains as logos, and the
 * full list one tap away. For the shopper who already knows where they shop
 * and wants that branch's total, not a city-wide ranking.
 */
export default function ChainStrip({ navigate }) {
  const [chains, setChains] = useState(null)
  useEffect(() => {
    getChains().then(setChains).catch(() => setChains([]))
  }, [])
  if (chains && chains.length === 0) return null

  const go = (to) => (e) => {
    e.preventDefault()
    navigate(to)
  }

  return (
    <section className="mt-6" aria-labelledby="chains-strip">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="chains-strip" className="text-[0.9375rem] font-semibold">קונים תמיד באותו סניף? בחרו רשת</h2>
        <a href="/chains" onClick={go('/chains')} className="flex shrink-0 items-center gap-0.5 text-sm font-medium text-ink-soft hover:text-ink">
          כל הרשתות
          <ChevronLeft size={16} aria-hidden="true" />
        </a>
      </div>
      <ul className="scroll-row -mx-4 mt-3 flex gap-2.5 overflow-x-auto px-4 pb-1">
        {(chains ?? Array.from({ length: 8 }, (_, i) => ({ chain_id: `s${i}` }))).slice(0, 12).map((c) => (
          <li key={c.chain_id} className="shrink-0">
            {c.chain_name ? (
              <a
                href={`/chains/${c.chain_id}`}
                onClick={go(`/chains/${c.chain_id}`)}
                className="flex h-full w-[5.75rem] flex-col items-center gap-1.5 rounded-[12px] border border-line bg-white px-2 py-2.5 transition-colors hover:border-ink"
              >
                <ChainLogo chainId={c.chain_id} name={c.chain_name} size={32} />
                <span className="w-full break-words text-center text-xs font-medium">{chainName(c.chain_id, c.chain_name)}</span>
              </a>
            ) : (
              <span className="block h-[78px] w-[5.75rem] animate-pulse rounded-[12px] bg-white" />
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}
