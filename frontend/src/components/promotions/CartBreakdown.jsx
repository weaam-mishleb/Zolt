import { chainName } from '../../utils/chainName.js'
import PromotionBadge, { promoLabel } from './PromotionBadge.jsx'

/**
 * "Why is this cart cheaper?" — the transparency panel.
 *
 * With promotions the total stops being a number the user can verify by adding
 * up the lines, so the UI has to show its work: original price struck through,
 * the discounted price beside it, and which promotion caused it. A cheaper
 * number nobody understands is a number nobody trusts.
 *
 * Expected shape (from POST /basket/compare):
 *   store: {
 *     chain_name, store_name, address, total, base_total, total_savings,
 *     items: [{ product_id, name, quantity, unit_price, line_total,
 *               original_line_total, applied_promotion, found }],
 *     applied_promotions: [{ id, reward_kind, description, savings, ... }]
 *   }
 */

import { ils } from '../Price.jsx'
import ChainLogo from '../ChainLogo.jsx'
import MatchNote from '../MatchNote.jsx'

/** Original price struck through + the price actually paid. */
export function PriceWithDiscount({ original, final, className = '' }) {
  const discounted = original != null && final != null && original > final
  if (!discounted) {
    return <span className={`tabular-nums ${className}`}>{ils.format(final ?? 0)}</span>
  }
  return (
    <span className={`inline-flex items-baseline gap-1.5 ${className}`}>
      {/* <s> carries the "no longer valid" meaning for assistive tech, and the
          sr-only labels stop a screen reader announcing two bare numbers. */}
      <s className="text-xs tabular-nums text-mute decoration-alert/60">
        <span className="sr-only">מחיר מקורי </span>
        {ils.format(original)}
      </s>
      <span className="rounded-[3px] bg-tag px-1 font-bold tabular-nums text-ink">
        <span className="sr-only">מחיר לאחר הנחה </span>
        {ils.format(final)}
      </span>
    </span>
  )
}

/** One basket line: name, qty, promo badge, and the price pair.
 *
 * `name` is resolved by the caller: the comparison API returns product ids on
 * the line and the names once, in `result.products`.
 */
export function CartLineRow({ item }) {
  if (!item?.found) {
    return (
      <li className="flex items-center justify-between gap-3 py-2.5">
        <span className="min-w-0 break-words text-mute line-through">{item?.name}</span>
        <span className="shrink-0 rounded-[var(--radius-tag)] bg-alert-soft px-2 py-0.5 text-xs font-semibold text-alert">
          חסר בסניף
        </span>
      </li>
    )
  }

  return (
    <li className="flex items-start justify-between gap-3 py-2.5">
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <span className="min-w-0 break-words font-medium text-ink">{item.name}</span>
          {item.quantity > 1 && (
            <span className="num shrink-0 text-xs text-mute">× {item.quantity}</span>
          )}
          {item.applied_promotion && (
            <PromotionBadge promo={item.applied_promotion} size="xs" />
          )}
        </div>
        <MatchNote item={item} className="mt-0.5" />
        {item.applied_promotion?.description && (
          <p className="mt-0.5 break-words text-[0.6875rem] text-mute">
            {item.applied_promotion.description}
          </p>
        )}
      </div>
      <PriceWithDiscount
        original={item.original_line_total}
        final={item.line_total}
        className="shrink-0 text-sm"
      />
    </li>
  )
}

export default function CartBreakdown({ store, products = [] }) {
  if (!store) return null

  // Every field below tolerates absence: until promotions are loaded in an
  // environment the API returns plain base prices, and this panel must still
  // render a correct (just discount-free) receipt.
  const base = store.base_total ?? store.total
  const savings = store.total_savings ?? Math.max(0, base - store.total)
  const promos = store.applied_promotions ?? []
  const hasSavings = savings > 0.005

  const nameOf = (productId) =>
    products.find((p) => p.id === productId)?.name || `#${productId}`

  return (
    <section
      className="rounded-[var(--radius-card)] border border-line bg-white p-4 sm:p-5"
      aria-label="הקבלה בסניף הזול"
    >
      {/* The tag above already names the branch and the total; this is the
          receipt behind it, so its header only says whose receipt it is. */}
      <header className="flex items-center gap-3 border-b border-line pb-3">
        <ChainLogo chainId={store.chain_id} name={chainName(store.chain_id, store.chain_name)} size={36} />
        <div className="min-w-0">
          <h3 className="font-semibold">הקבלה ב{chainName(store.chain_id, store.chain_name)}</h3>
          <p className="mt-0.5 text-[0.8125rem] text-mute">כל מוצר והמחיר שתשלמו עליו, כולל מבצעים</p>
        </div>
      </header>

      {/* Per-line detail — this is the "show your work" part */}
      <ul className="divide-y divide-line">
        {(store.items ?? []).map((item) => (
          <CartLineRow
            key={item.product_id}
            item={{ ...item, name: item.name ?? nameOf(item.product_id) }}
          />
        ))}
      </ul>

      {/* Applied promotions — named, with the saving each one produced */}
      {promos.length > 0 && (
        <div className="mt-3 rounded-[var(--radius-tag)] bg-tag-soft p-3">
          <p className="mb-2 text-xs font-semibold text-ink">
            {promos.length} מבצעים הוחלו על הסל
          </p>
          <ul className="space-y-1.5">
            {promos.map((p) => (
              <li key={p.id} className="flex items-center justify-between gap-2 text-xs">
                <span className="flex min-w-0 items-center gap-2">
                  <PromotionBadge promo={p} size="xs" />
                  <span className="min-w-0 break-words text-ink-soft">{p.description}</span>
                </span>
                {p.savings > 0 && (
                  <span className="shrink-0 font-semibold tabular-nums text-save">
                    −{ils.format(p.savings)}
                  </span>
                )}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Totals — base → discounts → paid. The arithmetic must be visible. */}
      <dl className="mt-4 space-y-1.5 border-t border-line pt-3 text-sm">
        <div className="flex justify-between text-ink-soft">
          <dt>מחיר לפני מבצעים</dt>
          <dd className="tabular-nums">{ils.format(base)}</dd>
        </div>
        {hasSavings && (
          <div className="flex justify-between font-medium text-save">
            <dt>סך ההנחות</dt>
            <dd className="tabular-nums">−{ils.format(savings)}</dd>
          </div>
        )}
        <div className="flex justify-between border-t border-line pt-1.5 text-base font-bold text-ink">
          <dt>סה״כ לתשלום</dt>
          <dd className="tabular-nums">{ils.format(store.total)}</dd>
        </div>
      </dl>

      {/* Honest caveat — promotions have terms we cannot fully model.
          Shown only when a promotion actually applied, so a plain receipt is
          not cluttered with a disclaimer about something that did not happen. */}
      {promos.length > 0 && (
        <p className="mt-3 text-[0.6875rem] leading-relaxed text-mute">
          המחירים והמבצעים מבוססים על הקבצים שהרשתות מפרסמות. ייתכנו מבצעי מועדון או תנאים
          נוספים שלא מופיעים כאן, כדאי לוודא בקופה.
        </p>
      )}
    </section>
  )
}
