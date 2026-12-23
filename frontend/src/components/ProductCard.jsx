import { Check, Plus } from 'lucide-react'
import Price from './Price.jsx'
import ProductImage from './ProductImage.jsx'
import { useOpenFamily } from '../hooks/useOpenFamily'

/**
 * One product on a shelf (home page carousels, the category window and the
 * window of a product's flavors).
 *
 * The product itself opens its other flavors; the button adds it. Once it is in
 * the basket the card says so, with the count, instead of offering "add" again
 * as if nothing had happened. Tapping still adds one more, the same as before.
 *
 * `onOpen` replaces what tapping the product does. `price` is the lowest one in
 * `city`, or in the whole country without a city (undefined while it loads: the
 * line keeps its place, so nothing moves when the price arrives).
 */
export default function ProductCard({ product: p, qty = 0, onAdd, onOpen, price, city, className = '' }) {
  const openFamily = useOpenFamily()
  return (
    <article className={`flex flex-col rounded-[12px] border border-line bg-white p-3 ${className}`}>
      <button
        type="button"
        onClick={() => (onOpen ?? openFamily)(p)}
        aria-haspopup={onOpen ? undefined : 'dialog'}
        className="group flex grow flex-col rounded-[8px] text-right"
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
        {/* Fixed height, not min-height: every card in a row must end at the same
            line or the shelf looks ragged. */}
        <span className="mt-2.5 line-clamp-2 h-9 w-full break-words text-[0.8125rem] font-medium leading-[1.15rem] text-ink group-hover:underline">{p.name}</span>
        <span className="mt-0.5 w-full break-words text-[0.6875rem] text-mute">{p.manufacturer || ' '}</span>
        {!onOpen && (
          <span className="mt-1 text-[0.75rem] font-medium text-ink underline underline-offset-2">מוצרים דומים</span>
        )}
      </button>
      <p className="mt-1.5 flex min-h-5 items-center gap-1 text-[0.75rem] text-ink-soft">
        {price != null ? (
          <>
            מ־
            <Price value={price} className="text-[0.9375rem] font-bold text-ink" agorotClassName="text-[0.65em]" />
          </>
        ) : (
          city && 'אין מחיר בעיר'
        )}
      </p>
      <AddButton product={p} qty={qty} onAdd={onAdd} className="mt-2" />
    </article>
  )
}

export function AddButton({ product: p, qty, onAdd, className = '' }) {
  const inBasket = qty > 0
  return (
    <button
      type="button"
      onClick={() => onAdd?.(p)}
      aria-label={inBasket ? `בסל ${qty}, הוספת עוד ${p.name}` : `הוספה לסל: ${p.name}`}
      className={`flex items-center justify-center gap-1 rounded-[8px] border border-ink py-1.5 text-[0.8125rem] font-semibold transition-colors ${
        inBasket ? 'bg-ink text-white hover:bg-ink-soft' : 'text-ink hover:bg-ink hover:text-white'
      } ${className}`}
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
  )
}
