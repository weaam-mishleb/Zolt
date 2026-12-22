import { useEffect, useState } from 'react'
import { ArrowLeft } from 'lucide-react'
import { getSubstitutes } from '../api'
import Price from './Price.jsx'
import ProductImage from './ProductImage.jsx'

/**
 * "Same thing, cheaper": for basket items with an equivalent product that costs
 * clearly less per liter, kilo or unit in this city, one suggestion each, with a
 * button that swaps it into the basket.
 *
 * Best-effort by design. The comparison above is the answer the shopper asked
 * for; this is extra, so a failure (or an API without the route yet) renders
 * nothing rather than an error.
 */
export default function Substitutes({ city, storeId = null, storeName = null, items, products, onSwap }) {
  const [rows, setRows] = useState([])
  const key = `${city}|${storeId ?? ''}|${items.map((i) => `${i.product_id}:${i.quantity}`).join(',')}`

  useEffect(() => {
    let active = true
    setRows([])
    if (!city || !items.length) return undefined
    getSubstitutes(city, items, storeId)
      .then((data) => active && setRows(Array.isArray(data) ? data : []))
      .catch(() => active && setRows([]))
    return () => {
      active = false
    }
    // `key` captures city + store + items; the arrays themselves are new on every render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key])

  if (!rows.length) return null

  const original = (id) => products.find((p) => p.id === id)

  return (
    <section aria-labelledby="subs-title" className="rounded-[var(--radius-card)] border border-line bg-white">
      <header className="border-b border-line px-4 py-3 sm:px-5">
        <h3 id="subs-title" className="font-semibold">אותו דבר, בפחות כסף</h3>
        <p className="mt-0.5 text-[0.8125rem] text-mute">
          {storeName
            ? `מוצרים מקבילים שזולים יותר ב${storeName}, לפי מחיר לליטר, לק״ג או ליחידה`
            : `מוצרים מקבילים שזולים יותר ב${city}, לפי מחיר לליטר, לק״ג או ליחידה`}
        </p>
      </header>
      <ul className="divide-y divide-line">
        {rows.map((r) => {
          const from = original(r.product_id)
          const to = r.substitute
          return (
            <li key={r.product_id} className="px-4 py-3 sm:px-5">
              <p className="flex items-baseline gap-1.5 text-[0.8125rem] text-mute">
                <span>במקום</span>
                <span className="min-w-0 break-words font-medium text-ink-soft">{from?.name ?? 'המוצר בסל'}</span>
                {r.original_price != null && (
                  <Price value={r.original_price} className="shrink-0 text-[0.8125rem]" agorotClassName="text-[0.75em]" />
                )}
              </p>
              <div className="mt-2 flex items-center gap-3">
                <ArrowLeft size={16} aria-hidden="true" className="hidden shrink-0 text-mute sm:block" />
                <ProductImage
                  barcode={to.barcode}
                  name={to.name}
                  manufacturer={to.manufacturer}
                  size="sm"
                  className="ring-1 ring-line"
                />
                <div className="min-w-0 flex-1">
                  <p className="break-words text-sm font-semibold">{to.name}</p>
                  <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
                    <Price value={r.price} className="text-[0.9375rem] font-bold" agorotClassName="text-[0.65em]" />
                    <span className="num rounded-[var(--radius-tag)] bg-tag px-1.5 py-0.5 text-[0.6875rem] font-semibold text-ink shadow-[inset_0_-1px_0_var(--color-tag-deep)]">
                      {Math.round(r.saving_pct)}% פחות {r.unit_label}
                    </span>
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => onSwap(r.product_id, to)}
                  aria-label={`החלפה: ${from?.name ?? 'המוצר בסל'} ב־${to.name}`}
                  className="shrink-0 rounded-[8px] border border-ink px-3 py-1.5 text-sm font-semibold text-ink transition-colors hover:bg-ink hover:text-white"
                >
                  החלפה
                </button>
              </div>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
