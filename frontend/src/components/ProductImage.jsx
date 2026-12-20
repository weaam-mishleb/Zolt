/**
 * ProductImage — a designed tile for every product, with the real photo on top
 * when one exists.
 *
 * THE TILE IS ALWAYS THERE. It is a pure function of the product — no network,
 * nothing to fail — so every product renders identically on first paint in the
 * search dropdown, the cart and the comparison table.
 *
 * THE PHOTO IS AN UPGRADE LAYERED OVER IT, never a dependency. An earlier version
 * dropped photos because Open Food Facts covered 7% of our GTINs and patchy
 * coverage reads as broken. The image CDN of Rami Levy's online store is keyed
 * by plain barcode and covers far more — measured on the live catalogue: 39 of
 * the 40 most-stocked products, 13 of 40 random ones. The photo starts invisible
 * and only fades in once it has actually loaded; a miss (the CDN answers 403) just
 * leaves the tile showing. So a product either has a photo or a designed tile,
 * and never a broken-image icon or a layout jump.
 *
 * Caveat, stated where the URL lives: these are the retailer's and the
 * manufacturers' photos, hot-linked without a licence. Fine for a portfolio demo;
 * a commercial launch needs a licensed catalogue (GS1 Israel) instead.
 *
 * Two signals carry the identity:
 *   HUE from the MANUFACTURER, so a brand becomes recognisable down a long list —
 *     every Osem product shares a colour family. Falls back to the barcode, then
 *     the name, so a tile always has a stable seed and never changes between
 *     renders.
 *   GLYPH from an inferred CATEGORY. At 40px a carton, a bottle, an apple and a
 *     loaf are distinguishable in a way a Hebrew initial is not, which is why the
 *     mark is a shape rather than a letter.
 */
import { useMemo, useState } from 'react'

/**
 * Photo URL for a barcode, or null when it cannot have one.
 *
 * Only real GTINs (8–14 digits) are worth a request. Chain-internal codes are
 * stored as `<chain GTIN>_<code>` and weighed produce often carries a short
 * in-store code; neither is in any catalogue, so asking would only buy a 403.
 */
export function photoUrl(barcode) {
  const code = String(barcode || '')
  return /^\d{8,14}$/.test(code) ? `https://img.rami-levy.co.il/product/${code}/small.jpg` : null
}

const SIZES = {
  sm: { box: 'h-10 w-10', icon: 'h-5 w-5' },
  md: { box: 'h-14 w-14', icon: 'h-7 w-7' },
  lg: { box: 'h-20 w-20', icon: 'h-9 w-9' },
}

/**
 * FNV-1a — a deterministic 32-bit hash. Same seed, same tile, on every surface and
 * every device, forever.
 *
 * The previous `h * 31 + charCode` version clustered badly here: Hebrew codepoints
 * all sit in a narrow high range, so neighbouring product names produced adjacent
 * results and, once squeezed into a 115° arc, two shades of the same teal. FNV-1a
 * avalanches — one different character moves the whole value.
 */
function hash(seed) {
  let h = 0x811c9dc5
  const s = String(seed || '')
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i)
    h = Math.imul(h, 0x01000193)
  }
  return h >>> 0
}

// Six fixed stops instead of a continuous hue. A continuous range makes ADJACENT
// products land on near-identical tiles; discrete anchors guarantee that two rows
// in a list are either the same colour or clearly a different one, never almost.
// All six stay in the brand's cool arc — no muddy browns, no alarm reds in a
// grocery list — so the set still reads as one system.
const PALETTE = [158, 187, 212, 244, 268, 322]

// Hebrew keyword → category. ORDER MATTERS: first match wins, so families that a
// broader rule would swallow come first. חלב must be tested before the litre rule
// or every milk carton renders as a soft-drink bottle.
const CATEGORIES = [
  ['dairy', /חלב|גבינ|יוגורט|שמנת|קוטג|לבן|חמאה|מעדן/],
  ['produce', /עגבני|מלפפון|תפוח|בננה|גזר|בצל|פלפל|חסה|אבוקדו|תפוז|לימון|אבטיח|מלון|תות|ענב|תמר|בטטה|קישוא|חציל/],
  ['bakery', /לחם|פיתה|לחמני|בגט|חלה|מאפה|טוסט|בורקס|רוגלך/],
  ['meat', /בשר|עוף|הודו|דג |סלמון|אנטרקוט|שניצל|קבב|נקניק|טונה|פילה|כרעי|שוק /],
  ['drink', /שתי|מים|קולה|סודה|מיץ|בירה|יין|משקה|תה |קפה|אנרגיה/],
]

function categoryFor(name, unitOfMeasure, isWeighted) {
  const text = `${name || ''} ${unitOfMeasure || ''}`
  for (const [category, pattern] of CATEGORIES) {
    if (pattern.test(text)) return category
  }
  // Sold by weight with no keyword hit is overwhelmingly the produce counter.
  if (isWeighted) return 'produce'
  // A volume unit with no keyword hit is a bottle of something.
  if (/ליטר|מ"ל|מ'ל|מל\b|ml|liter|litre/i.test(text)) return 'drink'
  return 'packet'
}

/** One flat 24×24 line glyph per category, stroked in currentColor. */
function CategoryGlyph({ category, className }) {
  const st = {
    stroke: 'currentColor',
    strokeWidth: 1.9,
    strokeLinejoin: 'round',
    strokeLinecap: 'round',
    fill: 'none',
  }
  const paths = {
    // a gable-top carton — reads as milk rather than as a plain box
    dairy: <path d="M7 10.5 12 6l5 4.5V19a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1v-8.5ZM7 10.5h10M12 6V3.5" {...st} />,
    produce: (
      <>
        <path d="M12 8.5c-3 0-5 2.2-5 5.4C7 17.5 9.6 21 12 21s5-3.5 5-7.1c0-3.2-2-5.4-5-5.4Z" {...st} />
        <path d="M12 8.5V6m0 0c1.6-.4 2.8-1.4 3.2-2.6-1.7-.2-2.9.6-3.2 2.6Z" {...st} />
      </>
    ),
    bakery: (
      <>
        <path d="M4.5 13.5c0-3.3 3.4-6 7.5-6s7.5 2.7 7.5 6v4a1 1 0 0 1-1 1h-13a1 1 0 0 1-1-1v-4Z" {...st} />
        <path d="M9 9.8 7.7 12M13 9.6 11.7 12M17 10.2 15.7 12.4" {...st} />
      </>
    ),
    meat: (
      <>
        <path d="M6.5 14.8c0-4 2.7-7.3 6.3-7.3 3 0 5 2 5 4.8 0 1.7-.9 3-2.3 3.7-1.2.6-1.7 1.3-1.9 2.4-.2 1.2-1.1 1.9-2.5 1.9-2.7 0-4.6-2.2-4.6-5.5Z" {...st} />
        <circle cx="11" cy="13" r="1.9" {...st} />
      </>
    ),
    drink: <path d="M10.2 3.5h3.6V6c0 .9.4 1.3 1 1.9.7.7 1.2 1.5 1.2 2.7V19a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1v-8.4c0-1.2.5-2 1.2-2.7.6-.6 1-1 1-1.9V3.5Z" {...st} />,
    packet: (
      <>
        <path d="M7.5 7.5h9V19a1 1 0 0 1-1 1H8.5a1 1 0 0 1-1-1V7.5Z" {...st} />
        <path d="M7.5 7.5 9 4.5h6l1.5 3M11 11.5h2" {...st} />
      </>
    ),
  }
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" aria-hidden="true">
      {paths[category] ?? paths.packet}
    </svg>
  )
}

export default function ProductImage({
  barcode,
  name,
  manufacturer = null,
  unitOfMeasure = null,
  isWeighted = false,
  size = 'md',
  className = '',
}) {
  const s = SIZES[size] ?? SIZES.md
  // Brand first: it groups a shelf visually. Barcode, then name, only as fallbacks.
  const hue = useMemo(
    () => PALETTE[hash(manufacturer || barcode || name) % PALETTE.length],
    [manufacturer, barcode, name],
  )
  const category = useMemo(
    () => categoryFor(name, unitOfMeasure, isWeighted),
    [name, unitOfMeasure, isWeighted],
  )
  const src = photoUrl(barcode)
  // Keyed by URL, so a recycled component (a list re-ordering) never shows the
  // previous product's photo or carries over its "failed" flag.
  const [photo, setPhoto] = useState({ src: null, state: 'loading' })
  const state = photo.src === src ? photo.state : 'loading'

  return (
    <div
      className={
        `${s.box} ${className} relative shrink-0 overflow-hidden rounded-xl ` +
        'ring-1 ring-black/5 dark:ring-white/10'
      }
      // Inline because the hue is data-derived; Tailwind cannot enumerate a palette
      // it never sees at build time.
      style={{
        background: `linear-gradient(140deg,
          hsl(${hue} 62% 96%) 0%,
          hsl(${hue} 55% 90%) 55%,
          hsl(${hue + 12} 48% 86%) 100%)`,
      }}
      // Decorative: the product name is already displayed beside this tile, so
      // announcing it again would just make a screen reader repeat itself.
      role="presentation"
    >
      <div
        className="flex h-full w-full items-center justify-center"
        style={{ color: `hsl(${hue} 42% 42%)` }}
      >
        <CategoryGlyph category={category} className={`${s.icon} opacity-75`} />
      </div>
      {/* A soft top highlight gives the tile a light source, so it reads as a
          designed surface rather than a flat empty box. */}
      <div className="pointer-events-none absolute inset-0 bg-gradient-to-b from-white/45 to-transparent" />
      {src && state !== 'failed' && (
        <img
          src={src}
          alt=""
          loading="lazy"
          decoding="async"
          // The page's URL is nobody else's business.
          referrerPolicy="no-referrer"
          onLoad={() => setPhoto({ src, state: 'loaded' })}
          onError={() => setPhoto({ src, state: 'failed' })}
          className={
            'absolute inset-0 h-full w-full bg-white object-contain p-1 ' +
            'transition-opacity duration-300 ' +
            (state === 'loaded' ? 'opacity-100' : 'opacity-0')
          }
        />
      )}
    </div>
  )
}
