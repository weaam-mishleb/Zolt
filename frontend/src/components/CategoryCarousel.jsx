import ProductImage from './ProductImage.jsx'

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
export default function CategoryCarousel({ title, icon, products, onAdd, onShowMore }) {
  if (!products?.length) return null

  return (
    <section className="mt-7 first:mt-0">
      <header className="mb-3 flex items-center gap-2.5 px-1">
        <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-white text-emerald-600 shadow-sm ring-1 ring-slate-900/5">
          {icon}
        </span>
        <h3 className="text-lg font-black tracking-tight text-slate-800">{title}</h3>
        <button
          type="button"
          onClick={onShowMore}
          className="ms-auto shrink-0 rounded-lg px-2 py-1 text-xs font-bold text-emerald-700 transition-colors hover:bg-emerald-50"
        >
          הצג הכל
        </button>
      </header>

      {/* -mx-4 + px-4: the shelf bleeds to the screen edge so a card can sit
          half-off it, which is what signals "this scrolls". The padding keeps the
          first card aligned with the headline above it. */}
      <div className="snap-stores scrollbar-hide -mx-4 flex gap-3 overflow-x-auto px-4 pb-1">
        {products.map((p) => (
          <article
            key={p.id}
            className="snap-store-col flex w-[132px] shrink-0 flex-col rounded-2xl border border-slate-200/70 bg-white p-3 shadow-sm ring-1 ring-slate-900/[0.03] transition-shadow hover:shadow-md"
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
            {/* Fixed height, not min-height: every card in a row must end at the
                same line or the shelf looks ragged, and product names here run
                from three characters to sixty. */}
            <p className="mt-2.5 line-clamp-2 h-8 text-[12px] font-semibold leading-tight text-slate-800">
              {p.name}
            </p>
            <p className="mt-0.5 truncate text-[10px] text-slate-400">
              {p.manufacturer || ' '}
            </p>
            <button
              type="button"
              onClick={() => onAdd?.(p)}
              className="mt-2.5 rounded-xl bg-emerald-50 py-1.5 text-[12px] font-bold text-emerald-700 transition-colors hover:bg-emerald-100 active:bg-emerald-200"
            >
              + הוסף
            </button>
          </article>
        ))}
        {/* A trailing card as well as the header button: on a phone the thumb is
            already at the end of the shelf when the urge to see more arrives, and
            reaching back up to the title is the wrong gesture. */}
        <button
          type="button"
          onClick={onShowMore}
          className="snap-store-col flex w-[132px] shrink-0 flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-emerald-300 bg-emerald-50/40 p-3 text-emerald-700 transition-colors hover:bg-emerald-50"
        >
          <span className="grid h-11 w-11 place-items-center rounded-full bg-white text-lg shadow-sm ring-1 ring-emerald-600/10">
            ←
          </span>
          <span className="text-[12px] font-bold leading-tight">הצג הכל</span>
        </button>
      </div>
    </section>
  )
}
