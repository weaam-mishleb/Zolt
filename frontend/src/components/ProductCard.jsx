import { Check, Plus } from 'lucide-react'
import ProductImage from './ProductImage.jsx'

/**
 * One product on a shelf (home page carousels and the category modal).
 *
 * Once a product is in the basket the card says so, with the count, instead
 * of offering "add" again as if nothing had happened. Tapping still adds one
 * more, the same as before.
 */
export default function ProductCard({ product: p, qty = 0, onAdd, className = '' }) {
  const inBasket = qty > 0
  return (
    <article className={`flex flex-col rounded-[12px] border border-line bg-white p-3 ${className}`}>
      <ProductImage
        barcode={p.barcode}
        name={p.name}
        manufacturer={p.manufacturer}
        unitOfMeasure={p.unit_of_measure}
        isWeighted={p.is_weighted}
        size="lg"
        className="mx-auto"
      />
      {/* Fixed height, not min-height: every card in a row must end at the same
          line or the shelf looks ragged. */}
      <p className="mt-2.5 line-clamp-2 h-9 text-[0.8125rem] font-medium leading-[1.15rem] text-ink">{p.name}</p>
      <p className="mt-0.5 break-words text-[0.6875rem] text-mute">{p.manufacturer || ' '}</p>
      <button
        type="button"
        onClick={() => onAdd?.(p)}
        aria-label={inBasket ? `בסל ${qty}, הוספת עוד ${p.name}` : `הוספה לסל: ${p.name}`}
        className={`mt-2.5 flex items-center justify-center gap-1 rounded-[8px] py-1.5 text-[0.8125rem] font-semibold transition-colors ${
          inBasket
            ? 'bg-ink text-white hover:bg-ink-soft'
            : 'border border-ink text-ink hover:bg-ink hover:text-white'
        }`}
      >
        {inBasket ? (
          <>
            <Check size={14} aria-hidden="true" />
            <span className="num">בסל {qty}</span>
          </>
        ) : (
          <>
            <Plus size={14} aria-hidden="true" />
            הוספה
          </>
        )}
      </button>
    </article>
  )
}
