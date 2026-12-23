import { useEffect, useState } from 'react'

import { getDiscovery } from '../api'
import CategoryCarousel from './CategoryCarousel.jsx'
import CategoryModal from './CategoryModal.jsx'
import { usePrices } from '../hooks/usePrices'

/**
 * The eight discovery shelves.
 *
 * Icons are inline SVG rather than lucide-react. The suggestion was reasonable, but
 * this app currently ships react + react-dom and nothing else, and pulling an icon
 * library in for eight glyphs adds a dependency and a bundle for marks we can draw
 * once. They are deliberately the same weight and 24×24 grid as the product-tile
 * glyphs, so the header icon and the tile beneath it read as one family.
 */
const ST = {
  fill: 'none',
  stroke: 'currentColor',
  strokeWidth: 1.8,
  strokeLinecap: 'round',
  strokeLinejoin: 'round',
}
const Svg = ({ children }) => (
  <svg viewBox="0 0 24 24" className="h-[18px] w-[18px]" aria-hidden="true">
    {children}
  </svg>
)

const ICONS = {
  dairy: <Svg><path d="M7 10.5 12 6l5 4.5V19a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1v-8.5ZM7 10.5h10M12 6V3.5" {...ST} /></Svg>,
  pantry: <Svg><path d="M5 8h14M5 8V6a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v2M6 8v11a1 1 0 0 0 1 1h10a1 1 0 0 0 1-1V8M10 12h4" {...ST} /></Svg>,
  snacks: <Svg><path d="M7.5 7.5h9V19a1 1 0 0 1-1 1H8.5a1 1 0 0 1-1-1V7.5ZM7.5 7.5 9 4.5h6l1.5 3M11 11.5h2" {...ST} /></Svg>,
  drinks: <Svg><path d="M10.2 3.5h3.6V6c0 .9.4 1.3 1 1.9.7.7 1.2 1.5 1.2 2.7V19a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1v-8.4c0-1.2.5-2 1.2-2.7.6-.6 1-1 1-1.9V3.5Z" {...ST} /></Svg>,
  butchery: <Svg><path d="M6.5 14.8c0-4 2.7-7.3 6.3-7.3 3 0 5 2 5 4.8 0 1.7-.9 3-2.3 3.7-1.2.6-1.7 1.3-1.9 2.4-.2 1.2-1.1 1.9-2.5 1.9-2.7 0-4.6-2.2-4.6-5.5Z" {...ST} /><circle cx="11" cy="13" r="1.9" {...ST} /></Svg>,
  frozen: <Svg><path d="M12 3v18M4.2 7.5l15.6 9M19.8 7.5l-15.6 9M12 6.6 9.6 4.8M12 6.6l2.4-1.8M12 17.4l-2.4 1.8M12 17.4l2.4 1.8" {...ST} /></Svg>,
  pharm: <Svg><path d="M9.5 9h5a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1h-5a1 1 0 0 1-1-1v-9a1 1 0 0 1 1-1ZM11 9V6.5h2V9M11 4.2h2M9.5 13h5" {...ST} /></Svg>,
  health: <Svg><path d="M12 20c0-5 2.5-8.5 7-9.5-.5 5-3.5 8-7 9.5ZM12 20c0-4-2-6.8-5.5-7.7C7 16 9 18.7 12 20ZM12 20v-3" {...ST} /></Svg>,
}

export default function DiscoveryView({ onAdd, basketQty = {} }) {
  const [categories, setCategories] = useState(null)
  const [expanded, setExpanded] = useState(null)
  const prices = usePrices(categories?.flatMap((c) => c.products))

  useEffect(() => {
    let cancelled = false
    getDiscovery()
      .then((data) => !cancelled && setCategories(data?.categories || []))
      // Discovery is a shop window. If it fails, the app still compares prices —
      // an empty section is a far better outcome than an error blocking the page.
      .catch(() => !cancelled && setCategories([]))
    return () => {
      cancelled = true
    }
  }, [])

  if (categories === null) {
    // Skeleton shelves, so the page does not jump when the data lands.
    return (
      <div className="mt-10 space-y-7" aria-hidden="true">
        {[0, 1].map((i) => (
          <div key={i}>
            <div className="mb-3 h-6 w-44 animate-pulse rounded-[6px] bg-wash" />
            <div className="-mx-4 flex gap-3 overflow-hidden px-4">
              {[0, 1, 2, 3, 4].map((j) => (
                <div key={j} className="h-[17rem] w-[8.75rem] shrink-0 animate-pulse rounded-[12px] bg-wash" />
              ))}
            </div>
          </div>
        ))}
      </div>
    )
  }
  if (!categories.length) return null

  return (
    <div className="mt-10">
      <h2 className="font-display text-[2.6rem] font-bold leading-none">מה קונים השבוע?</h2>
      <p className="mb-6 mt-1 text-sm text-ink-soft">המוצרים שנמכרים בהכי הרבה סניפים, והמחיר הכי נמוך של כל אחד בארץ</p>
      {categories.map((c) => (
        <CategoryCarousel
          key={c.slug}
          title={c.title}
          icon={ICONS[c.slug]}
          products={c.products}
          prices={prices}
          onAdd={onAdd}
          basketQty={basketQty}
          onShowMore={() => setExpanded(c)}
        />
      ))}
      {expanded && (
        <CategoryModal
          slug={expanded.slug}
          title={expanded.title}
          onAdd={onAdd}
          basketQty={basketQty}
          onClose={() => setExpanded(null)}
        />
      )}
    </div>
  )
}
