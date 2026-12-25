import { chainName } from '../utils/chainName.js'
import { useEffect, useRef, useState } from 'react'
import { storeLabel } from '../utils/storeLabel.js'
import { ChevronDown, TriangleAlert } from 'lucide-react'
import { basketAtStore } from '../api'
import MatchNote from './MatchNote.jsx'
import ProductImage from './ProductImage.jsx'
import PromotionBadge, { promoLabel } from './promotions/PromotionBadge.jsx'
import PromotionList from './promotions/PromotionList.jsx'
import { useMediaQuery } from '../hooks/useMediaQuery.js'
import Price, { ils } from './Price.jsx'
import PriceTag from './PriceTag.jsx'
import ChainLogo from './ChainLogo.jsx'
import StoreRanking from './StoreRanking.jsx'
import { scrollBehavior } from '../lib/a11y'


// A product the feed shipped with no name falls back to its code. Internal
// (non-GTIN) codes are stored namespaced as "<chainId>_<code>" so they stay
// unique across chains — that namespace is a storage detail, not something to
// put in front of a shopper.
const productCode = (barcode) => (barcode || '').replace(/^\d{13}_/, '')
const displayName = (p) => p.name || productCode(p.barcode)

function itemsByProduct(store) {
  const map = {}
  for (const it of store.items) map[it.product_id] = it
  return map
}

// Basket quantity is NOT on `products` — that array is a `ProductBrief`
// (id/name/barcode only, see schemas.py). It lives on the store items, where the
// backend writes one entry per requested product for EVERY store, found or not
// (comparison.py builds `items_out` by iterating `pids`). So any store is a
// complete source and they all agree; scanning them just tolerates a short list.
function qtyByProduct(stores) {
  const map = {}
  for (const s of stores) {
    for (const it of s.items) {
      if (map[it.product_id] == null && it.quantity != null) map[it.product_id] = it.quantity
    }
  }
  return map
}

// Weighted items (meat, produce) are legitimately fractional — 0.5 kg must not
// render as "×0.5000" or get rounded away to "×1".
const qtyLabel = (q) => `×${Number.isInteger(q) ? q : Number(q.toFixed(2))}`

function QtyBadge({ qty }) {
  if (qty == null) return null
  // `self-start` keeps it hugging its content — the flex-col parents in both
  // layouts would otherwise stretch it across the whole cell. If a sibling ever
  // joins it, space them with `gap`, never `ml-*`/`mr-*`: a physical margin
  // opens on the wrong side once the flow is RTL.
  return (
    <span className="num inline-flex shrink-0 items-center justify-center self-start rounded-full bg-wash px-2 py-0.5 text-[0.6875rem] font-semibold leading-tight text-ink-soft">
      <span className="sr-only">כמות </span>
      {qtyLabel(qty)}
    </span>
  )
}

// A promotion that EXISTS on this line but has not been unlocked yet.
//
// Deliberately a different colour from PromotionBadge. That badge means "you
// saved this"; this one means "you could". Styling them alike would read as a
// discount that has not happened — and the backend only sends this field when the
// offer would genuinely make the line cheaper, so the tag must not overclaim what
// it is: an invitation, not a receipt.
function UpsellTag({ promo }) {
  const label = promoLabel(promo)
  if (!label) return null
  const need = promo.units_needed
  return (
    <span className="inline-flex items-center gap-1 rounded-[var(--radius-tag)] border border-dashed border-tag-deep bg-tag-soft px-2 py-1 text-[0.6875rem] font-semibold leading-none text-ink">
      <span>{label}</span>
      {need > 0 && (
        <span className="font-medium text-ink-soft">
          (עוד {Number.isInteger(need) ? need : Number(need.toFixed(2))})
        </span>
      )}
    </span>
  )
}

// The offer the engine turned DOWN on a line that did get a discount.
//
// Plain text, not a badge. There are already two badges competing on this row —
// violet "you saved this" and amber "you could" — and this is neither. It is the
// reasoning behind the price: a shopper who knows the branch advertises "3 ב-17"
// can see that we compared it and charged the cheaper side. The backend only sends
// it when the rival is genuinely not cheaper, so the claim is safe to make.
function AlternativeNote({ promo }) {
  const label = promoLabel(promo)
  if (!label) return null
  // `block` + `whitespace-normal`: in a 150px desktop column this has to WRAP
  // rather than be hidden or clipped. Showing the runner-up is the point — a
  // shopper who knows the branch advertises "3 ב-17" needs to see we compared it
  // at every screen size, not just on a phone.
  return (
    <span className="block whitespace-normal text-[0.625rem] font-medium leading-tight text-mute">
      יש גם {label}, יקר יותר
    </span>
  )
}

// One basket line's price, shared by both layouts so the promotion rules cannot
// drift apart between them.
function LinePrice({ it, align = 'center' }) {
  if (!it || !it.found) {
    return (
      <span className="inline-block rounded-[var(--radius-tag)] bg-alert-soft px-2 py-1 text-xs font-semibold text-alert">
        חסר
      </span>
    )
  }
  const discounted = it.original_line_total != null && it.original_line_total > it.line_total
  if (!discounted) return ils.format(it.line_total)
  return (
    <span
      className={`flex flex-col leading-tight ${align === 'end' ? 'items-end' : 'items-center'}`}
    >
      <span className="flex items-baseline gap-1">
        <s className="num text-[0.6875rem] text-mute decoration-alert/60">
          <span className="sr-only">מחיר מקורי </span>
          {ils.format(it.original_line_total)}
        </s>
        <span className="num rounded-[3px] bg-tag px-1 font-bold text-ink">
          <span className="sr-only">במבצע </span>
          {ils.format(it.line_total)}
        </span>
      </span>
      {it.applied_promotion && (
        <PromotionBadge promo={it.applied_promotion} size="xs" showIcon={false} />
      )}
    </span>
  )
}

// ── Desktop matrix ─────────────────────────────────────────────────────────
// Sleek data-table cells: only subtle horizontal separators; the winner column
// is tinted green for grouping (no heavy grid lines).
// The store header is sticky VERTICALLY only, so `backdrop-blur` is safe here —
// it is the horizontally-pinned product column that Safari drops when a cell
// gets its own compositing layer. Keep the two apart.

// ── Column widths live here, once. ──
// Header and body cells MUST carry the same width AND the same horizontal
// padding, or the sticky header drifts out of line with the column scrolling
// under it. Bundling both in one constant is what stops them drifting apart.
const STORE_COL = 'w-[150px] min-w-[150px] px-3'
// 11rem, and it must STAY equal to `scroll-padding-inline-end` in index.css —
// that padding exists solely to clear this pinned column, so a mismatch lands
// every snap slightly off.
// Pinning the width is what fixed the "squished, cut-off" store cards: the store
// columns already carried min-w-[150px], but this column had no width at all,
// and auto table layout handed it whatever the longest product name asked for.
// All three of w/min-w/max-w are needed, and `max-w` is the one that carries the
// narrow end: without it the column took 371px of a 375px viewport.
const PRODUCT_COL = 'w-[11rem] min-w-[11rem] max-w-[11rem] px-3'

function thClass(isWinner, incomplete) {
  // `h-px` is load-bearing, not a typo. A table cell always stretches to the row
  // height, but a CHILD's `h-full` only resolves against a *definite* height —
  // with none, the child collapses to its own content and `mt-auto` has no slack
  // to push into, so every total sits at a different level. `h-px` supplies that
  // definite height (the cell still stretches to the row), which is what puts all
  // the prices on one baseline. Safari in particular needs it.
  const base =
    `snap-store-col sticky top-0 z-20 h-px ${STORE_COL} py-2.5 align-top ` +
    'border-b border-l border-line transition-colors duration-200'
  if (isWinner) return `${base} bg-tag-soft/95 backdrop-blur-md`
  if (incomplete) return `${base} bg-alert-soft/80 backdrop-blur-md`
  return `${base} bg-white/90 backdrop-blur-md`
}

function tdClass(isWinner) {
  // Same STORE_COL as the header, so width and px-3 can never diverge. py-2
  // keeps rows tight so more products fit on a screen.
  const base =
    `snap-store-col ${STORE_COL} py-2 text-center tabular-nums ` +
    'border-b border-l border-line transition-colors duration-200'
  return isWinner
    ? `${base} bg-tag-soft/60 font-bold text-ink group-hover:bg-tag-soft`
    : `${base} bg-white font-medium text-ink-soft group-hover:bg-wash/60`
}

// Pinned-right product column.
// THE WEBKIT RTL FIX: solid opaque background + z-index, and NO transform on the
// sticky cell itself. A `transform`/`will-change` on a position:sticky element
// makes Safari drop it during scroll (the pinned column vanished and reappeared).
// The GPU layer is promoted once on the SCROLL CONTAINER instead (see below), so
// the whole scroll area repaints as one stable layer.
// The left edge gets a hairline border AND a soft shadow so the column reads as
// floating above the cards that scroll under it. A box-shadow is safe here where
// a blur is not: `box-shadow` paints into the existing layer, it does not promote
// a compositing layer the way backdrop-filter/transform/will-change do. That
// distinction is the whole reason this column survives a Safari scroll.
const STICKY =
  'sticky right-0 border-l border-line shadow-[-8px_0_12px_-8px_rgba(22,33,62,0.14)]'
// SOLID backgrounds, deliberately — and every hover state below is solid too.
// A translucent background on a pinned cell lets the scrolling store cards show
// straight through it. No backdrop-blur and no transform on these either: a
// compositing layer on a horizontally-pinned cell is exactly what made Safari
// drop this column mid-scroll.
// `align-bottom` puts the label just above its own column instead of floating in
// the middle of a header sized by the tallest store card, which read as a large
// empty box.
const stickyHead = `${STICKY} ${PRODUCT_COL} top-0 z-40 bg-page py-2.5 text-right align-bottom text-xs font-semibold text-mute border-b border-line`
// No per-row bottom border: the product column should read as ONE list, not a
// stack of disconnected cells. Separation comes from the row spacing itself —
// which is also why the tint runs unbroken from the header down.
const stickyBody = `${STICKY} ${PRODUCT_COL} z-30 bg-page py-2 text-right transition-colors duration-200 group-hover:bg-wash`

// Its place among every complete branch in the city, not among the columns.
const placeLabel = (s, completeCount) => (s.rank ? `מקום ${s.rank} מתוך ${completeCount}` : null)

function ComparisonMatrix({ products, stores, winnerStoreId, qtyOf, picked, completeCount }) {
  // Bring the branch picked in the ranking into view. Moved by the distance
  // between the two, which holds whichever way the browser counts RTL scrolling.
  const scroller = useRef(null)
  useEffect(() => {
    const column = picked != null && scroller.current?.querySelector(`[data-store="${picked}"]`)
    if (!column) return
    const [box, col] = [scroller.current.getBoundingClientRect(), column.getBoundingClientRect()]
    scroller.current.scrollLeft += col.left + col.width / 2 - (box.left + box.width / 2)
  }, [picked, stores.length])
  const maps = Object.fromEntries(stores.map((s) => [s.store_id, itemsByProduct(s)]))

  return (
    // Single scroll context (w-full + overflow-x-auto). Table is min-w-max so it
    // grows past the viewport and scrolls natively in RTL.
    // Middle-click starts the browser's auto-scroll; on this RTL horizontal
    // scroller the GPU-layered sticky column then fails to repaint and part of
    // the table vanishes. Suppressing auto-scroll here (no links inside) removes
    // the trigger entirely.
    <div
      ref={scroller}
      onMouseDown={(e) => {
        if (e.button === 1) e.preventDefault()
      }}
      // translateZ(0) promotes the scroll area to one stable GPU layer so the
      // pinned column repaints with it (instead of per-cell layers that Safari
      // dropped mid-scroll).
      style={{ transform: 'translateZ(0)' }}
      // Reachable by keyboard, so the arrow keys can scroll to the far branches.
      tabIndex={0}
      role="region"
      aria-label="מחיר כל מוצר בכל סניף, טבלה נגללת"
      className="snap-stores scrollbar-hide w-full overflow-x-auto rounded-[var(--radius-card)] border border-line bg-white"
    >
      <table className="w-full min-w-max border-separate border-spacing-0 text-sm">
        <caption className="sr-only">שורה לכל מוצר בסל, עמודה לכל סניף</caption>
        <thead>
          <tr>
            <th scope="col" className={stickyHead}>מוצר</th>
            {stores.map((s) => {
              const isWinner = s.store_id === winnerStoreId
              return (
                <th key={s.store_id} data-store={s.store_id} scope="col" className={thClass(isWinner, !s.is_complete)}>
                  {/* h-full resolves against the th's h-px (which the row then
                      stretches), giving `mt-auto` on the total real slack to
                      push into. */}
                  <div className="flex h-full flex-col items-center gap-1">
                    {isWinner && (
                      <span className="rounded-[var(--radius-tag)] bg-ink px-2 py-0.5 text-[0.6875rem] font-semibold text-tag">
                        הכי זול
                      </span>
                    )}
                    {!s.is_complete && (
                      <span className="rounded-[var(--radius-tag)] bg-alert px-2 py-0.5 text-[0.6875rem] font-semibold text-white">
                        חסרים {s.missing_count}
                      </span>
                    )}
                    <ChainLogo chainId={s.chain_id} name={chainName(s.chain_id, s.chain_name)} size={28} />
                    <span className="font-semibold text-ink">{chainName(s.chain_id, s.chain_name)}</span>
                    <span className="text-xs text-ink-soft">{storeLabel(s)}</span>
                    {s.address && <span className="text-[0.6875rem] text-mute">{s.address}</span>}
                    {placeLabel(s, completeCount) && (
                      <span className="num text-[0.6875rem] text-ink-soft">{placeLabel(s, completeCount)}</span>
                    )}
                    {s.pct_above_cheapest > 0 && (
                      <span className="text-[0.6875rem] font-semibold text-alert">
                        <span dir="ltr" className="num">+{s.pct_above_cheapest}%</span> מהזול
                      </span>
                    )}
                    {/* The running total lives HERE rather than in a footer: the
                        number the shopper is actually comparing has to stay on
                        screen while the products scroll past it.

                        `mt-auto` drops it to the bottom of the cell, so a store
                        whose address wrapped to two lines still shows its total
                        on the same horizontal line as every other store. */}
                    <span className="mt-auto pt-1.5">
                      <Price
                        value={s.total}
                        className="font-price text-[1.75rem] font-bold text-ink"
                        agorotClassName="text-[0.45em]"
                      />
                    </span>
                    {/* Rendered even at zero savings, as a fixed-height empty
                        slot. Bottom-aligning the total ALONE is not enough: a
                        column carrying a savings line underneath would push its
                        price up by exactly that line's height. Reserving the row
                        in every column is what makes the prices truly level. */}
                    <span className="h-[15px] whitespace-nowrap text-[0.6875rem] font-semibold leading-[15px] text-save">
                      {s.total_savings > 0 ? `חסכת ${ils.format(s.total_savings)}` : ''}
                    </span>
                  </div>
                </th>
              )
            })}
          </tr>
        </thead>

        <tbody>
          {products.map((p) => (
            <tr key={p.id} className="group">
              <th scope="row" className={`font-normal ${stickyBody}`}>
                {/* Image + name share the sticky cell so the tile scrolls with
                    the product it belongs to. */}
                <div className="flex items-center gap-2.5">
                  <ProductImage
                    barcode={p.barcode}
                    name={p.name}
                    manufacturer={p.manufacturer}
                    unitOfMeasure={p.unit_of_measure}
                    isWeighted={p.is_weighted}
                    size="sm"
                    className="ring-1 ring-line"
                  />
                  <span className="flex min-w-0 flex-col gap-1">
                    <span className="break-words text-[0.8125rem] font-semibold leading-tight text-ink">
                      {displayName(p)}
                    </span>
                    {/* The quantity sits on the SECOND line, not beside the
                        name. Measured: inline, the badge took ~48px of the
                        ~112px of text width this column has, which truncated
                        even a 15-character name. */}
                    <QtyBadge qty={qtyOf[p.id]} />
                  </span>
                </div>
              </th>
              {stores.map((s) => {
                const isWinner = s.store_id === winnerStoreId
                const it = maps[s.store_id][p.id]
                return (
                  <td key={s.store_id} className={tdClass(isWinner)}>
                    <div className="flex flex-col items-center gap-1.5">
                      <LinePrice it={it} />
                      <MatchNote item={it} />
                      {it?.available_promotion && (
                        <UpsellTag promo={it.available_promotion} />
                      )}
                      {/* Shown at every width. The column is 150px, so this wraps
                          onto a second line rather than being hidden. */}
                      {it?.alternative_promotion && (
                        <AlternativeNote promo={it.alternative_promotion} />
                      )}
                      <PromotionList item={it} />
                    </div>
                  </td>
                )
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

// ── Mobile: one branch at a time ───────────────────────────────────────────
// A phone gets a branch SWITCHER and a plain vertical list, not a scaled-down
// matrix. The matrix asks the shopper to hold a row and a column in their head
// while swiping a viewport narrower than two columns; the pinned product column
// then eats 176px of a 375px screen to repeat labels they just read. Here the
// branch is picked once and the list answers "what does MY basket cost here".
function MobileComparison({ products, stores, winnerStoreId, qtyOf, picked, onPick, completeCount }) {
  // Derived, never stored: a new comparison replaces `stores` wholesale, and a
  // selection pointing at a branch no longer on screen falls through to the
  // winner, then the first branch, with no effect to keep in sync.
  const selected =
    stores.find((s) => s.store_id === picked) ||
    stores.find((s) => s.store_id === winnerStoreId) ||
    stores[0]
  const lines = itemsByProduct(selected)
  const isWinner = selected.store_id === winnerStoreId

  return (
    <div className="space-y-3">
      {/* Branch switcher: a row of chips, so nothing is pinned over it and no
          cell can be clipped mid-value. `relative` keeps the chips' sr-only text
          inside the scroller; without it the page itself grew to 954px. */}
      <div
        role="group"
        aria-label="בחירת סניף"
        className="snap-stores scrollbar-hide relative -mx-1 flex gap-2 overflow-x-auto px-1 py-1"
      >
        {stores.map((s) => {
          const active = s.store_id === selected.store_id
          return (
            <button
              key={s.store_id}
              type="button"
              aria-pressed={active}
              onClick={() => onPick(s.store_id)}
              className={`snap-store-col flex shrink-0 flex-col items-start gap-0.5 rounded-[var(--radius-tag)] border px-3 py-2 text-right transition-colors ${
                active ? 'border-ink bg-ink text-white' : 'border-line bg-white text-ink'
              }`}
            >
              <span
                className={`flex items-center gap-1 whitespace-nowrap text-[0.6875rem] font-medium ${
                  active ? 'text-white' : 'text-mute'
                }`}
              >
                {!s.is_complete && (
                  <>
                    <TriangleAlert size={11} aria-hidden="true" />
                    <span className="sr-only">חסרים מוצרים</span>
                  </>
                )}
                <ChainLogo chainId={s.chain_id} name={chainName(s.chain_id, s.chain_name)} size={16} />
                {chainName(s.chain_id, s.chain_name)}
              </span>
              <Price value={s.total} className="text-[0.9375rem] font-bold" agorotClassName="text-[0.65em]" />
            </button>
          )
        })}
      </div>

      <div
        className={`rounded-[var(--radius-card)] border p-4 ${
          isWinner ? 'border-tag-deep bg-tag-soft' : 'border-line bg-white'
        }`}
      >
        <div className="flex items-start justify-between gap-3">
          <div className="flex min-w-0 items-start gap-2.5">
            <ChainLogo chainId={selected.chain_id} name={chainName(selected.chain_id, selected.chain_name)} size={36} />
            <div className="min-w-0">
              <p className="break-words text-base font-semibold">{chainName(selected.chain_id, selected.chain_name)}</p>
              <p className="break-words text-sm text-ink-soft">{storeLabel(selected)}</p>
              {selected.address && <p className="break-words text-xs text-mute">{selected.address}</p>}
              {placeLabel(selected, completeCount) && (
                <p className="num text-xs text-ink-soft">{placeLabel(selected, completeCount)}</p>
              )}
            </div>
          </div>
          <div className="shrink-0 text-left">
            <Price
              value={selected.total}
              className="font-price text-[2.1rem] font-bold"
              agorotClassName="text-[0.45em]"
            />
            {selected.total_savings > 0 && (
              <div className="text-[0.6875rem] font-semibold text-save">
                חסכת {ils.format(selected.total_savings)}
              </div>
            )}
            {selected.pct_above_cheapest > 0 && (
              <div className="text-[0.6875rem] font-semibold text-alert">
                <span dir="ltr" className="num">+{selected.pct_above_cheapest}%</span> מהזול
              </div>
            )}
          </div>
        </div>
        {!selected.is_complete && (
          <p className="mt-3 rounded-[var(--radius-tag)] bg-alert-soft px-3 py-2 text-xs font-semibold text-alert">
            {selected.missing_count === 1
              ? 'חסר כאן מוצר אחד, הסכום חלקי'
              : `חסרים כאן ${selected.missing_count} מוצרים, הסכום חלקי`}
          </p>
        )}
      </div>

      <ul className="divide-y divide-line overflow-hidden rounded-[var(--radius-card)] border border-line bg-white">
        {products.map((p) => {
          const it = lines[p.id]
          const missing = !it || !it.found
          return (
            <li key={p.id} className={`px-3 py-2.5 ${missing ? 'bg-alert-soft/40' : ''}`}>
              <div className="flex items-center gap-3">
                <ProductImage barcode={p.barcode} name={p.name} size="sm" className="ring-1 ring-line" />
                <div className="flex min-w-0 flex-1 flex-col gap-1">
                  <span className="break-words text-[0.8125rem] font-semibold leading-tight">{displayName(p)}</span>
                  <MatchNote item={it} />
                  <QtyBadge qty={qtyOf[p.id]} />
                </div>
                <div className="num shrink-0 text-left text-sm font-semibold">
                  <LinePrice it={it} align="end" />
                </div>
              </div>
              {it?.available_promotion && (
                <div className="mt-1.5 flex justify-end">
                  <UpsellTag promo={it.available_promotion} />
                </div>
              )}
              {it?.alternative_promotion && (
                <div className="mt-1 flex justify-end">
                  <AlternativeNote promo={it.alternative_promotion} />
                </div>
              )}
              <PromotionList item={it} align="end" />
            </li>
          )
        })}
      </ul>
    </div>
  )
}

function ExactOnly({ checked, onChange }) {
  return (
    <label className="mt-4 flex cursor-pointer items-start gap-2.5 text-right text-sm">
      <input
        type="checkbox"
        checked={checked}
        onChange={(e) => onChange?.(e.target.checked)}
        className="mt-0.5 h-4 w-4 shrink-0 accent-ink"
      />
      <span>
        <span className="font-semibold">רק אותו ברקוד</span>
        <span className="block text-[0.8125rem] text-mute">
          אחרת, כשהמוצר עצמו לא נמכר בסניף, מחושב במקומו מוצר עם אותו שם או מוצר דומה, והוא מסומן. בפירות, בירקות
          ובמוצרים במשקל לכל רשת יש קוד משלה, ולכן הם עלולים להופיע כחסרים.
        </span>
      </span>
    </label>
  )
}

/**
 * The comparison, top to bottom in the order a shopper reads it:
 * the winning tag (where to go), every branch ranked (by how much), then the
 * per-product breakdown (why), folded away until it is asked for.
 *
 * The server sends the lines of ten branches and only the totals of the rest;
 * picking one of those in the ranking fetches its lines and adds its column.
 */
export default function ComparisonTable({
  result,
  nationalAverage = null,
  exactOnly = false,
  onExactOnly,
  extras = null,
  children,
}) {
  const { products, winner_store_id, city } = result
  // A server from before the full ranking sends only `stores`, ranks included.
  const ranking = result.ranking ?? result.stores
  const completeCount = result.complete_store_count
  const [added, setAdded] = useState([])
  const [loadingId, setLoadingId] = useState(null)
  const [loadError, setLoadError] = useState(false)
  const stores = [...result.stores, ...added]
  // Tailwind's `md`. Below it the matrix is not rendered AT ALL rather than
  // hidden: 10 branches × 50 lines is ~500 cells a phone would never paint.
  const isDesktop = useMediaQuery('(min-width: 768px)')
  const [showDetail, setShowDetail] = useState(false)
  const [picked, setPicked] = useState(null)
  const detailRef = useRef(null)

  if (!stores.length) {
    return (
      <div className="animate-in mt-8 rounded-[var(--radius-card)] border border-line bg-white p-8 text-center">
        <h2 className="font-semibold">אין בעיר הזאת סניף שמוכר את מוצרי הסל</h2>
        <p className="mt-1 text-sm text-mute">בחרו עיר קרובה ונסו שוב.</p>
        {exactOnly && <ExactOnly checked onChange={onExactOnly} />}
      </div>
    )
  }

  const winner = stores.find((s) => s.store_id === winner_store_id) || null
  // The ranking is cheapest first, so this is the next chain's cheapest branch.
  const runnerUp = winner
    ? ranking.find((s) => s.is_complete && s.chain_name !== winner.chain_name)
    : null
  const incompleteStores = stores.filter((s) => !s.is_complete)
  const productName = (id) => products.find((p) => p.id === id)?.name || `#${id}`
  const qtyOf = qtyByProduct(stores)
  const selected = ranking.length > result.stores.length
  const detailTitle = selected ? 'מחיר כל מוצר בסניפים נבחרים' : 'מחיר כל מוצר בכל סניף'

  // Tapping a branch in the ranking opens the breakdown at that branch, which on
  // a phone is the branch the per-product list then shows.
  const openAt = async (storeId) => {
    setLoadError(false)
    if (!stores.some((s) => s.store_id === storeId)) {
      if (loadingId) return
      setLoadingId(storeId)
      try {
        const items = products.map((p) => ({ product_id: p.id, quantity: qtyOf[p.id] ?? 1 }))
        const { stores: found } = await basketAtStore(storeId, items, exactOnly)
        if (!found.length) throw new Error('no lines')
        // On its own the branch is first of one; its real place is in the ranking.
        const { rank, pct_above_cheapest } = ranking.find((s) => s.store_id === storeId)
        setAdded((prev) => [...prev, { ...found[0], rank, pct_above_cheapest }])
      } catch {
        setLoadError(true)
        return
      } finally {
        setLoadingId(null)
      }
    }
    setPicked(storeId)
    setShowDetail(true)
    requestAnimationFrame(() => {
      detailRef.current?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' })
      detailRef.current?.focus({ preventScroll: true })
    })
  }

  return (
    <div className="mt-8 space-y-6">
      {winner ? (
        <PriceTag
          winner={winner}
          runnerUp={runnerUp}
          city={city}
          itemCount={products.length}
          nationalAverage={nationalAverage}
        />
      ) : (
        <div className="animate-in flex gap-3 rounded-[var(--radius-card)] border border-alert/30 bg-alert-soft p-4 text-alert">
          <TriangleAlert size={20} className="mt-0.5 shrink-0" aria-hidden="true" />
          <div>
            <h2 className="font-semibold">אף סניף בעיר לא מוכר את כל הסל</h2>
            <p className="mt-0.5 text-sm">הסכומים למטה חלקיים. אפשר להוציא מהסל את המוצרים החסרים ולהשוות שוב.</p>
          </div>
        </div>
      )}

      <ExactOnly checked={exactOnly} onChange={onExactOnly} />

      {loadError && (
        <p role="alert" className="rounded-[var(--radius-card)] border border-alert/30 bg-alert-soft p-4 text-sm text-alert">
          המחירים של הסניף לא נטענו. נסו שוב בעוד רגע.
        </p>
      )}

      <StoreRanking rows={ranking} winnerStoreId={winner_store_id} onSelect={openAt} loadingId={loadingId} />

      {extras}

      <section
        ref={detailRef}
        tabIndex={-1}
        id="comparison-detail"
        aria-label={detailTitle}
        className="scroll-mt-24"
      >
        <h3>
        <button
          type="button"
          aria-expanded={showDetail}
          aria-controls="comparison-detail-body"
          onClick={() => setShowDetail((v) => !v)}
          className="flex w-full items-center justify-between rounded-[var(--radius-card)] border border-line bg-white px-4 py-3 text-right font-semibold transition-colors hover:bg-wash"
        >
          {detailTitle}
          <ChevronDown
            size={18}
            aria-hidden="true"
            className={`text-mute transition-transform ${showDetail ? 'rotate-180' : ''}`}
          />
        </button>
        </h3>

        {showDetail && (
          <div id="comparison-detail-body" className="mt-3 space-y-3">
            {selected && (
              <p className="text-[0.8125rem] text-mute">
                מוצגים הסניפים הזולים של הרשתות, עד 10 סניפים. לחיצה על סניף אחר בדירוג מוסיפה אותו לכאן.
              </p>
            )}
            {isDesktop ? (
              <ComparisonMatrix
                products={products}
                stores={stores}
                winnerStoreId={winner_store_id}
                qtyOf={qtyOf}
                picked={picked}
                completeCount={completeCount}
              />
            ) : (
              <MobileComparison
                products={products}
                stores={stores}
                winnerStoreId={winner_store_id}
                qtyOf={qtyOf}
                picked={picked}
                onPick={setPicked}
                completeCount={completeCount}
              />
            )}

            {incompleteStores.length > 0 && (
              <div className="rounded-[var(--radius-card)] border border-line bg-white p-4">
                <h4 className="mb-2 text-sm font-semibold">מה חסר באיזה סניף</h4>
                <ul className="space-y-1 text-sm text-ink-soft">
                  {incompleteStores.map((s) => (
                    <li key={s.store_id}>
                      <span className="font-medium text-ink">
                        {chainName(s.chain_id, s.chain_name)}, {storeLabel(s)}:
                      </span>{' '}
                      {s.missing_product_ids.map(productName).join(', ')}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </section>

      {children}
    </div>
  )
}
