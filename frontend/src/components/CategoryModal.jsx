import { useEffect, useState } from 'react'

import { getCategory } from '../api'
import ProductImage from './ProductImage.jsx'

/**
 * The expanded shelf: one category as a grid, up to 50 products.
 *
 * A grid rather than a longer carousel. Past roughly a dozen cards a horizontal
 * shelf stops being browsable — you cannot see how much is left or jump back —
 * and the honest answer to "show me everything" is a layout you can scan, not a
 * longer swipe.
 */
export default function CategoryModal({ slug, title, onClose, onAdd }) {
  const [products, setProducts] = useState(null)

  useEffect(() => {
    let cancelled = false
    getCategory(slug, 50)
      .then((d) => !cancelled && setProducts(d?.products || []))
      .catch(() => !cancelled && setProducts([]))
    return () => {
      cancelled = true
    }
  }, [slug])

  // Escape closes, and the body stops scrolling behind the sheet — without this
  // a phone scrolls the page under the overlay, which feels broken.
  useEffect(() => {
    const onKey = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    const prev = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = prev
    }
  }, [onClose])

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-slate-900/40 p-0 backdrop-blur-sm sm:items-center sm:p-6"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        // Bottom sheet on a phone, centred panel on a desktop — the same shape a
        // native app uses at each size.
        className="animate-in flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden rounded-t-3xl bg-white shadow-2xl ring-1 ring-slate-900/10 sm:rounded-3xl"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-5 py-4">
          <h3 className="text-lg font-black tracking-tight text-slate-800">{title}</h3>
          <button
            type="button"
            onClick={onClose}
            aria-label="סגירה"
            className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-slate-400 transition-colors hover:bg-slate-100 hover:text-slate-600"
          >
            ✕
          </button>
        </header>

        <div className="scrollbar-hide grow overflow-y-auto p-5">
          {products === null ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5" aria-hidden="true">
              {Array.from({ length: 10 }, (_, i) => (
                <div key={i} className="h-[190px] animate-pulse rounded-2xl bg-slate-200/60" />
              ))}
            </div>
          ) : products.length === 0 ? (
            <p className="py-10 text-center text-sm text-slate-400">אין מוצרים להצגה במחלקה זו.</p>
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
              {products.map((p) => (
                <article
                  key={p.id}
                  className="flex flex-col rounded-2xl border border-slate-200/70 bg-white p-3 shadow-sm transition-shadow hover:shadow-md"
                >
                  <ProductImage
                    barcode={p.barcode}
                    name={p.name}
                    manufacturer={p.manufacturer}
                    unitOfMeasure={p.unit_of_measure}
                    isWeighted={p.is_weighted}
                    size="lg"
                    className="mx-auto"
                  />
                  {/* Fixed height so every card in a row ends on the same line —
                      names here run from three characters to sixty. */}
                  <p className="mt-2.5 line-clamp-2 h-8 text-[12px] font-semibold leading-tight text-slate-800">
                    {p.name}
                  </p>
                  <p className="mt-0.5 truncate text-[10px] text-slate-400">{p.manufacturer || ' '}</p>
                  <button
                    type="button"
                    onClick={() => onAdd?.(p)}
                    className="mt-2.5 rounded-xl bg-emerald-50 py-1.5 text-[12px] font-bold text-emerald-700 transition-colors hover:bg-emerald-100 active:bg-emerald-200"
                  >
                    + הוסף
                  </button>
                </article>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
