import { ChevronLeft } from 'lucide-react'
import ProductCard from './ProductCard.jsx'

/**
 * One horizontally-scrollable shelf.
 *
 * The scroll mechanics are borrowed from the comparison matrix, which already had
 * to solve this: `.scrollbar-hide` and `.snap-stores` live in index.css because
 * Tailwind ships neither and this project has no plugin. Reusing them keeps one
 * swipe feel across the app instead of two that are almost the same.
 *
 * `proximity` snapping, not `mandatory` — mandatory fights a partially-visible
 * last card and jerks the swipe back, which is the same lesson the store columns
 * taught.
 */
export default function CategoryCarousel({ title, icon, products, onAdd, onShowMore, basketQty = {}, prices = {} }) {
  if (!products?.length) return null

  return (
    <section className="mt-8 first:mt-0">
      <header className="mb-3 flex items-center gap-2 px-0.5">
        <span className="text-ink-soft">{icon}</span>
        <h3 className="text-lg font-semibold">{title}</h3>
        <button
          type="button"
          onClick={onShowMore}
          aria-label={`הכל: ${title}`}
          className="ms-auto flex shrink-0 items-center gap-0.5 rounded-[8px] px-2 py-1 text-sm font-medium text-ink-soft transition-colors hover:bg-wash hover:text-ink"
        >
          הכל
          <ChevronLeft size={15} aria-hidden="true" />
        </button>
      </header>

      {/* -mx-4 + px-4: the shelf bleeds to the screen edge so a card can sit
          half-off it, which is what signals "this scrolls". `relative`: the prices
          hold text for screen readers that is positioned, and without it that
          text would stretch the whole page sideways. */}
      <div className="relative snap-stores scrollbar-hide -mx-4 flex gap-3 overflow-x-auto px-4 pb-1">
        {products.map((p) => (
          <ProductCard
            key={p.id}
            product={p}
            price={prices[p.id]}
            qty={basketQty[p.id] || 0}
            onAdd={onAdd}
            className="snap-store-col w-[8.75rem] shrink-0"
          />
        ))}
        {/* A trailing card as well as the header button: on a phone the thumb is
            already at the end of the shelf when the urge to see more arrives. */}
        <button
          type="button"
          onClick={onShowMore}
          aria-label={`כל המחלקה: ${title}`}
          className="snap-store-col flex w-[8.75rem] shrink-0 flex-col items-center justify-center gap-2 rounded-[12px] border border-dashed border-line p-3 text-ink-soft transition-colors hover:bg-white hover:text-ink"
        >
          <span className="grid h-10 w-10 place-items-center rounded-full border border-line bg-white">
            <ChevronLeft size={18} aria-hidden="true" />
          </span>
          <span className="text-[0.8125rem] font-medium">כל המחלקה</span>
        </button>
      </div>
    </section>
  )
}
