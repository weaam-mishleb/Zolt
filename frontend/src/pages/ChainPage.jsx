import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, ChevronLeft, MapPin, Search } from 'lucide-react'
import { getChainBranches, getChains } from '../api'
import ChainLogo from '../components/ChainLogo.jsx'
import { chainName } from '../utils/chainName.js'
import { storeLabel } from '../utils/storeLabel.js'
import { matchCities } from '../utils/matchCities.js'
import { announce } from '../lib/announce'
import { usePageTitle } from '../hooks/usePageTitle'
import { useFocusRescue } from '../hooks/useFocusRescue'

/**
 * One chain: first the city, then the branch.
 *
 * A city with a single branch goes straight to it, since a list of one is a
 * step with nothing to choose. The city list carries how many branches each has,
 * so the shopper can tell before tapping.
 */
const UNKNOWN = 'עיר לא ידועה'
const ONLINE = 'קניות אונליין'

function cityOf(b) {
  // The server flags web shops and delivery-only venues (`online`).
  if (b.online) return ONLINE
  return b.city || UNKNOWN
}

export default function ChainPage({ chainId, navigate }) {
  const [chain, setChain] = useState(null)
  const [branches, setBranches] = useState(null)
  const [error, setError] = useState(false)
  const [filter, setFilter] = useState('')
  const [city, setCity] = useState(null)

  useEffect(() => {
    setBranches(null)
    setCity(null)
    getChainBranches(chainId)
      .then((all) => {
        setBranches(all)
        announce(`${chainName(chainId, all[0]?.chain_name)}, ${all.length} סניפים`)
      })
      .catch(() => setError(true))
    getChains()
      .then((all) => setChain(all.find((c) => c.chain_ids.includes(chainId)) ?? null))
      .catch(() => {})
  }, [chainId])

  const byCity = useMemo(() => {
    const m = new Map()
    for (const b of branches ?? []) {
      const c = cityOf(b)
      if (!m.has(c)) m.set(c, [])
      m.get(c).push(b)
    }
    return m
  }, [branches])

  // A chain in one city skips the city step entirely.
  useEffect(() => {
    if (byCity.size === 1) setCity([...byCity.keys()][0])
  }, [byCity])

  function pickCity(c) {
    const list = byCity.get(c)
    if (list.length === 1) navigate(`/store/${list[0].id}`)
    else setCity(c)
  }

  // Alphabetical; the web shop and branches with no known city come last.
  const rank = (c) => (c === ONLINE ? 1 : c === UNKNOWN ? 2 : 0)
  const sorted = [...byCity.keys()].sort((a, b) => rank(a) - rank(b) || a.localeCompare(b, 'he'))
  const cities = matchCities(sorted, filter)
  const name = chainName(chainId, chain?.chain_name ?? branches?.[0]?.chain_name)
  usePageTitle(name ? `סניפי ${name}` : error ? 'הרשת לא נמצאה' : null)
  const stepRef = useRef(null)
  useFocusRescue(stepRef, city)
  const cityBranches = city ? byCity.get(city) ?? [] : []

  return (
    <div className="mx-auto w-full max-w-3xl flex-1 px-4 pb-12 pt-6">
      <a
        href="/chains"
        onClick={(e) => {
          e.preventDefault()
          navigate('/chains')
        }}
        className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink"
      >
        <ArrowRight size={16} aria-hidden="true" />
        כל הרשתות
      </a>

      <div className="mt-4 flex items-center gap-4">
        <ChainLogo chainId={chainId} name={name} size={52} />
        <div className="min-w-0">
          <h1 className="text-[2rem] font-light leading-tight tracking-[-0.01em]">{name || (error ? 'הרשת לא נמצאה' : <span className="sr-only">טוען את הרשת…</span>)}</h1>
          {branches && (
            <p className="num text-sm text-mute">
              {branches.length === 1 ? 'סניף אחד' : `${branches.length} סניפים`}
              {byCity.size > 1 ? ` ב-${byCity.size} ערים` : ''}
            </p>
          )}
        </div>
      </div>

      {error && <p role="alert" className="mt-8 text-alert">לא הצלחנו לטעון את הסניפים של הרשת הזאת.</p>}
      {!branches && !error && <div className="mt-8 h-64 animate-pulse rounded-[var(--radius-card)] bg-white" />}

      {branches && !city && (
        <section className="mt-8" aria-labelledby="pick-city">
          <h2 ref={stepRef} tabIndex={-1} id="pick-city" className="font-semibold">באיזו עיר?</h2>
          {byCity.size > 8 && (
            <div className="relative mt-3">
              <Search size={18} aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-3.5 my-auto text-mute" />
              <input
                type="search"
                name="city-search"
                autoComplete="off"
                autoCorrect="off"
                spellCheck={false}
                data-1p-ignore
                data-lpignore="true"
                value={filter}
                onChange={(e) => setFilter(e.target.value)}
                placeholder="חיפוש עיר"
                aria-label="חיפוש עיר"
                className="w-full rounded-[10px] border border-line bg-white py-2.5 pr-10 pl-3 outline-none transition focus:border-ink"
              />
            </div>
          )}
          <ul className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-3">
            {cities.map((c) => (
              <li key={c}>
                <button
                  type="button"
                  onClick={() => pickCity(c)}
                  className="flex w-full items-center justify-between gap-2 rounded-[10px] border border-line bg-white px-3.5 py-3 text-right transition-colors hover:border-ink"
                >
                  <span className="min-w-0 break-words font-medium">{c}</span>
                  <span className="num shrink-0 text-xs text-mute">
                    {byCity.get(c).length > 1 ? `${byCity.get(c).length} סניפים` : ''}
                  </span>
                </button>
              </li>
            ))}
            {cities.length === 0 && <li className="col-span-full text-ink-soft">לרשת אין סניף בעיר הזאת.</li>}
          </ul>
        </section>
      )}

      {branches && city && (
        <section className="mt-8" aria-labelledby="pick-branch">
          <div className="flex items-baseline justify-between gap-3">
            <h2 ref={stepRef} tabIndex={-1} id="pick-branch" className="font-semibold">
              איזה סניף ב{city}?
            </h2>
            {byCity.size > 1 && (
              <button type="button" onClick={() => setCity(null)} className="text-sm font-medium text-ink-soft hover:text-ink">
                עיר אחרת
              </button>
            )}
          </div>
          <ul className="mt-3 overflow-hidden rounded-[var(--radius-card)] border border-line bg-white">
            {cityBranches.map((b) => (
              <li key={b.id} className="border-b border-line last:border-b-0">
                <a
                  href={`/store/${b.id}`}
                  onClick={(e) => {
                    e.preventDefault()
                    navigate(`/store/${b.id}`)
                  }}
                  className="group flex items-center gap-3 px-4 py-3.5 transition-colors hover:bg-wash"
                >
                  <MapPin size={18} aria-hidden="true" className="shrink-0 text-ink" />
                  <span className="min-w-0 flex-1">
                    <span className="block break-words font-medium">{storeLabel(b)}</span>
                    {b.address && <span className="block break-words text-sm text-mute">{b.address}</span>}
                  </span>
                  <ChevronLeft size={18} aria-hidden="true" className="shrink-0 text-mute" />
                </a>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  )
}
