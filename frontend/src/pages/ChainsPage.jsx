import { useEffect, useMemo, useState } from 'react'
import { ChevronLeft, Search } from 'lucide-react'
import { getChains } from '../api'
import ChainLogo from '../components/ChainLogo.jsx'
import { chainName } from '../utils/chainName.js'
import { usePageTitle } from '../hooks/usePageTitle'

/** Every chain with a live branch, largest first. A tap opens the chain. */
export default function ChainsPage({ navigate }) {
  usePageTitle('כל הרשתות')
  const [chains, setChains] = useState(null)
  const [error, setError] = useState(false)
  const [filter, setFilter] = useState('')

  useEffect(() => {
    getChains().then(setChains).catch(() => setError(true))
  }, [])

  const shown = useMemo(() => {
    const f = filter.trim()
    if (!chains || !f) return chains
    return chains.filter((c) => chainName(c.chain_id, c.chain_name).includes(f) || c.chain_name.includes(f))
  }, [chains, filter])

  return (
    <div className="mx-auto w-full max-w-6xl flex-1 px-4 pb-12 pt-8">
      <h1 className="text-[2.25rem] font-light leading-[1.1] tracking-[-0.02em] sm:text-[3rem]">באיזו רשת אתם קונים?</h1>
      <p className="mt-3 max-w-[52ch] text-[0.9375rem] leading-relaxed text-ink-soft">
        בוחרים רשת, עיר וסניף, ורואים כמה עולה הסל שלכם בסניף הזה בדיוק.
      </p>

      <div className="relative mt-6 max-w-md">
        <Search size={18} aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-3.5 my-auto text-mute" />
        <input
          type="search"
          name="chain-search"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          data-1p-ignore
          data-lpignore="true"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          placeholder="חיפוש רשת"
          aria-label="חיפוש רשת"
          className="w-full rounded-[10px] border border-line bg-white py-2.5 pr-10 pl-3 outline-none transition focus:border-ink"
        />
      </div>

      {error && <p role="alert" className="mt-8 text-alert">לא הצלחנו לטעון את הרשתות. נסו לרענן את הדף.</p>}

      {!chains && !error && (
        <ul className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3" aria-hidden="true">
          {Array.from({ length: 9 }, (_, i) => (
            <li key={i} className="h-[76px] animate-pulse rounded-[var(--radius-card)] bg-white" />
          ))}
        </ul>
      )}

      {shown && (
        <ul className="mt-6 grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {shown.map((c) => (
            <li key={c.chain_id}>
              <a
                href={`/chains/${c.chain_id}`}
                onClick={(e) => {
                  e.preventDefault()
                  navigate(`/chains/${c.chain_id}`)
                }}
                className="group flex items-center gap-3.5 rounded-[var(--radius-card)] border border-line bg-white px-4 py-3.5 transition-colors hover:border-ink"
              >
                <ChainLogo chainId={c.chain_id} name={c.chain_name} size={40} />
                <span className="min-w-0 flex-1">
                  <span className="block break-words font-semibold">{chainName(c.chain_id, c.chain_name)}</span>
                  <span className="num block text-sm text-mute">
                    {c.store_count === 1 ? 'סניף אחד' : `${c.store_count} סניפים`}
                    {c.city_count > 1 ? ` ב-${c.city_count} ערים` : ''}
                  </span>
                </span>
                <ChevronLeft size={18} aria-hidden="true" className="shrink-0 text-mute transition-transform group-hover:-translate-x-0.5" />
              </a>
            </li>
          ))}
          {shown.length === 0 && <li className="text-ink-soft">אין רשת בשם הזה.</li>}
        </ul>
      )}
    </div>
  )
}
