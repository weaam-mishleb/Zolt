import { useEffect, useRef, useState } from 'react'

import { getCategory } from '../api'
import { X } from 'lucide-react'
import ProductCard from './ProductCard.jsx'
import { useModalFocus } from '../hooks/useModalFocus'
import { usePrices } from '../hooks/usePrices'

/**
 * The expanded shelf: one category as a grid, up to 50 products.
 *
 * A grid rather than a longer carousel. Past roughly a dozen cards a horizontal
 * shelf stops being browsable — you cannot see how much is left or jump back —
 * and the honest answer to "show me everything" is a layout you can scan, not a
 * longer swipe.
 */
export default function CategoryModal({ slug, title, onClose, onAdd, basketQty = {} }) {
  const [products, setProducts] = useState(null)
  const prices = usePrices(products)
  const windowRef = useRef(null)
  const panelRef = useRef(null)
  useModalFocus(windowRef, panelRef, true)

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
      ref={windowRef}
      className="fixed inset-0 z-50 flex items-end justify-center bg-ink/40 p-0 sm:items-center sm:p-6"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        ref={panelRef}
        tabIndex={-1}
        // Bottom sheet on a phone, centred panel on a desktop — the same shape a
        // native app uses at each size.
        className="sheet-up flex max-h-[88vh] w-full max-w-4xl flex-col overflow-hidden outline-none rounded-t-[18px] bg-page sm:rounded-[var(--radius-card)]"
        onClick={(e) => e.stopPropagation()}
      >
        <header className="flex items-center justify-between gap-3 border-b border-line bg-white px-5 py-3">
          <h2 className="font-display text-[2.2rem] font-bold leading-none">{title}</h2>
          <button
            type="button"
            onClick={onClose}
            aria-label="סגירה"
            className="grid h-9 w-9 shrink-0 place-items-center rounded-full text-mute transition-colors hover:bg-wash hover:text-ink"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </header>

        <div className="scrollbar-hide pb-safe grow overflow-y-auto p-4 sm:p-5">
          <p className="mb-3 text-sm text-ink-soft">המחיר הוא הנמוך ביותר בארץ.</p>
          <p role="status" className="sr-only">
            {products === null ? 'טוען מוצרים…' : `${products.length} מוצרים`}
          </p>
          {products === null ? (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5" aria-hidden="true">
              {Array.from({ length: 10 }, (_, i) => (
                <div key={i} className="h-[17rem] animate-pulse rounded-[12px] bg-wash" />
              ))}
            </div>
          ) : products.length === 0 ? (
            <p className="py-10 text-center text-sm text-mute">אין כרגע מוצרים במחלקה הזאת.</p>
          ) : (
            <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:grid-cols-5">
              {products.map((p) => (
                <ProductCard key={p.id} product={p} price={prices[p.id]} qty={basketQty[p.id] || 0} onAdd={onAdd} />
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
