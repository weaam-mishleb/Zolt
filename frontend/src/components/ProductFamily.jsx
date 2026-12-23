import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, X } from 'lucide-react'
import { getFamily } from '../api'
import Price from './Price.jsx'
import ProductCard, { AddButton } from './ProductCard.jsx'
import ProductImage from './ProductImage.jsx'
import { useModalFocus } from '../hooks/useModalFocus'
import { usePrices } from '../hooks/usePrices'
import { announce } from '../lib/announce'

const FIRST_FLAVORS = 8

// The basket keeps the product, not this window's price and flavor of it.
// eslint-disable-next-line no-unused-vars
const plain = ({ price, flavor, flavors, ...product }) => product

/**
 * One product, its other flavors and sizes, and similar products, all of them
 * filtered by flavor with one tap.
 *
 * Tapping a card walks on to that product; the arrow walks back.
 */
export default function ProductFamily({ product, city, onClose, onAdd, basketQty = {} }) {
  const [trail, setTrail] = useState([product])
  const current = trail[trail.length - 1]
  const [answer, setFound] = useState(null) // null = loading, false = failed
  // Not the previous product's answer in the moment after walking on.
  const found = answer && answer.product.id !== current.id ? null : answer
  const [flavor, setFlavor] = useState(null)
  const [allFlavors, setAllFlavors] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const windowRef = useRef(null)
  const panelRef = useRef(null)
  const scrollRef = useRef(null)
  useModalFocus(windowRef, panelRef, true)

  useEffect(() => {
    let active = true
    setFound(null)
    setFlavor(null)
    setAllFlavors(false)
    getFamily(current.id, city)
      .then((data) => {
        if (!active) return
        setFound(data)
        announce(`${data.family.length + data.similar.length} מוצרים`)
      })
      .catch(() => active && setFound(false))
    return () => {
      active = false
    }
  }, [current.id, city, attempt])

  // Captured, and stopped there: a department or the basket may be open
  // underneath, and one Escape should close one window.
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      e.stopPropagation()
      onClose()
    }
    document.addEventListener('keydown', onKey, true)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey, true)
      document.body.style.overflow = prev
    }
  }, [onClose])

  function walk(next) {
    setTrail(next)
    scrollRef.current.scrollTop = 0
    panelRef.current.focus() // the card that was pressed is gone
  }

  // Most common first; what the shopper came with is always among them.
  const flavors = useMemo(() => {
    if (!found) return []
    const count = new Map()
    for (const p of [...found.family, ...found.similar]) for (const f of p.flavors) count.set(f, (count.get(f) || 0) + 1)
    return [...count].sort((a, b) => b[1] - a[1])
  }, [found])

  const match = (p) => !flavor || p.flavors.includes(flavor)
  const family = found ? found.family.filter(match) : []
  const similar = found ? found.similar.filter(match) : []
  const shownFlavors = allFlavors ? flavors : flavors.slice(0, FIRST_FLAVORS)
  const main = found ? found.product : current
  // Without a city, the lowest price in the country.
  const country = usePrices(city || !found ? null : [found.product, ...found.family, ...found.similar])
  const priceOf = (p) => (city ? p.price : country[p.id])
  const mainPrice = priceOf(main)

  function pick(f) {
    setFlavor(f)
    const n = found ? [...found.family, ...found.similar].filter((p) => !f || p.flavors.includes(f)).length : 0
    announce(n === 1 ? 'מוצר אחד' : `${n} מוצרים`)
  }

  const shelf = (title, products) =>
    products.length > 0 && (
      <section className="mt-6">
        <h3 className="mb-3 text-lg font-semibold">{title}</h3>
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
          {products.map((p) => (
            <ProductCard
              key={p.id}
              product={p}
              qty={basketQty[p.id] || 0}
              onAdd={() => onAdd(plain(p))}
              onOpen={() => walk([...trail, plain(p)])}
              price={priceOf(p)}
              city={city}
            />
          ))}
        </div>
      </section>
    )

  return (
    <div
      ref={windowRef}
      className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-labelledby="family-title"
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        className="sheet-up flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden outline-none rounded-t-[18px] bg-page sm:rounded-[var(--radius-card)]"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center gap-2 border-b border-line bg-white px-4 py-3 sm:px-5">
          {trail.length > 1 && (
            <button
              type="button"
              onClick={() => walk(trail.slice(0, -1))}
              aria-label={`חזרה: ${trail[trail.length - 2].name}`}
              className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-ink transition-colors hover:bg-wash"
            >
              <ArrowRight size={18} aria-hidden="true" />
            </button>
          )}
          <h2 className="min-w-0 flex-1 text-lg font-bold leading-tight">מוצרים דומים</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="סגירה"
            className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-mute transition-colors hover:bg-wash hover:text-ink"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </header>

        <div ref={scrollRef} className="scrollbar-hide pb-safe grow overflow-y-auto p-4 sm:p-5">
          <div className="flex flex-wrap items-center gap-3 rounded-[12px] border border-line bg-white p-3">
            <ProductImage
              barcode={main.barcode}
              name={main.name}
              manufacturer={main.manufacturer}
              unitOfMeasure={main.unit_of_measure}
              isWeighted={main.is_weighted}
              size="sm"
              className="ring-1 ring-line"
            />
            <div className="min-w-[8rem] flex-1">
              <p id="family-title" className="break-words font-semibold leading-snug">{main.name}</p>
              {main.manufacturer && <p className="break-words text-xs text-mute">{main.manufacturer}</p>}
              {mainPrice != null && (
                <p className="mt-1 flex flex-wrap items-center gap-x-1 text-xs text-ink-soft">
                  מ־
                  <Price value={mainPrice} className="text-[0.9375rem] font-bold text-ink" agorotClassName="text-[0.65em]" />
                  {city ? `ב${city}` : 'בסניף הכי זול בארץ'}
                </p>
              )}
            </div>
            <AddButton product={main} qty={basketQty[main.id] || 0} onAdd={() => onAdd(plain(main))} className="px-4" />
          </div>

          {flavors.length > 1 && (
            <div role="group" aria-label="סינון לפי טעם" className="mt-4 flex flex-wrap gap-2">
              <Chip on={!flavor} onClick={() => pick(null)}>כל הטעמים</Chip>
              {shownFlavors.map(([f, n]) => (
                <Chip key={f} on={flavor === f} onClick={() => pick(flavor === f ? null : f)}>
                  {f} <span className="num opacity-80">{n}</span>
                </Chip>
              ))}
              {flavors.length > FIRST_FLAVORS && (
                <button
                  type="button"
                  aria-expanded={allFlavors}
                  onClick={() => {
                    // Never hide the flavor that is filtering the list.
                    if (allFlavors && !flavors.slice(0, FIRST_FLAVORS).some(([f]) => f === flavor)) pick(null)
                    setAllFlavors(!allFlavors)
                  }}
                  className="rounded-full px-2.5 py-1.5 text-sm font-medium text-ink underline underline-offset-2 hover:bg-wash"
                >
                  {allFlavors ? 'פחות טעמים' : `עוד ${flavors.length - FIRST_FLAVORS} טעמים`}
                </button>
              )}
            </div>
          )}

          {found === null && (
            <div className="mt-6 grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5" aria-hidden="true">
              {Array.from({ length: 10 }, (_, i) => (
                <div key={i} className="h-[206px] animate-pulse rounded-[12px] bg-wash" />
              ))}
            </div>
          )}
          {found === false && (
            <div role="alert" className="py-10 text-center text-sm">
              <p className="text-alert">לא הצלחנו לטעון את המוצרים.</p>
              <button
                type="button"
                onClick={() => {
                  panelRef.current.focus()
                  setAttempt((n) => n + 1)
                }}
                className="mt-2 font-semibold text-ink underline underline-offset-2"
              >
                ניסיון נוסף
              </button>
            </div>
          )}
          {found && !found.family.length && !found.similar.length && (
            <p className="py-10 text-center text-sm text-ink-soft">לא מצאנו מוצרים דומים למוצר הזה.</p>
          )}
          {shelf('עוד מאותו מוצר', family)}
          {shelf('מוצרים דומים', similar)}
        </div>
      </div>
    </div>
  )
}

function Chip({ on, onClick, children }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`rounded-full border px-3 py-1.5 text-sm font-medium transition-colors ${
        on ? 'border-ink bg-ink text-white' : 'border-line bg-white text-ink hover:border-ink'
      }`}
    >
      {children}
    </button>
  )
}
