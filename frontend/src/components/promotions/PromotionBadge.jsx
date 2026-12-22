/**
 * Visual language for promotions.
 *
 * Every deal is drawn as a small yellow shelf tag, because that is what a sale
 * looks like in an Israeli aisle and what the shopper already scans for. The
 * deal TYPE is carried by the label itself ("1+1", "3 ב-₪12", "20% הנחה"),
 * which says it more precisely than a colour code a shopper has to learn.
 */

const TAG = 'bg-tag text-ink shadow-[inset_0_-1px_0_var(--color-tag-deep)]'

const KINDS = {
  NTH_FREE: { label: 'מבצע כמותי', className: TAG },
  NTH_PCT: { label: 'הנחה על היחידה הבאה', className: TAG },
  BUNDLE_PRICE: { label: 'מחיר מארז', className: TAG },
  PCT_OFF: { label: 'הנחה באחוזים', className: TAG },
  AMOUNT_OFF: { label: 'הנחה בסכום', className: TAG },
  FIXED_PRICE: { label: 'מחיר מבצע', className: TAG },
  UNKNOWN: { label: 'מבצע', className: TAG },
}

/** Short human text for a promo — falls back to the feed description. */
export function promoLabel(promo) {
  if (!promo) return ''
  switch (promo.reward_kind) {
    case 'NTH_FREE':
      return promo.min_qty >= 2 ? `${promo.min_qty - 1}+1` : 'מתנה'
    case 'NTH_PCT': {
      const pct = Math.round(Number(promo.discount_rate) * 100)
      return promo.min_qty === 2 ? `השני ב-${pct}% הנחה` : `יחידה ${promo.min_qty} ב-${pct}% הנחה`
    }
    case 'BUNDLE_PRICE':
      return `${promo.min_qty} ב-₪${Number(promo.discounted_price).toFixed(2)}`
    case 'PCT_OFF':
      return `${Math.round(Number(promo.discount_rate) * 100)}% הנחה${
        promo.min_qty >= 2 ? ` בקניית ${promo.min_qty}` : ''
      }`
    case 'AMOUNT_OFF':
      return promo.min_basket_amount
        ? `₪${promo.discount_amount} הנחה מעל ₪${promo.min_basket_amount}`
        : `₪${promo.discount_amount} הנחה`
    case 'FIXED_PRICE':
      return `ב-₪${Number(promo.discounted_price).toFixed(2)}`
    default:
      return promo.description || 'מבצע'
  }
}

// `showIcon` is accepted for callers written against the earlier emoji badges;
// the tag shape now does that job.
// eslint-disable-next-line no-unused-vars
export default function PromotionBadge({ promo, size = 'sm', showIcon = true }) {
  if (!promo) return null
  const kind = KINDS[promo.reward_kind] || KINDS.UNKNOWN
  const sizing = size === 'xs' ? 'px-1.5 py-0.5 text-[0.625rem]' : 'px-2 py-0.5 text-xs'

  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1 rounded-[var(--radius-tag)] font-semibold ${kind.className} ${sizing}`}
      /* The description is the raw feed text — surface it on hover as the
         source of truth, but never rely on it for the price itself. */
      title={promo.description || kind.label}
    >
      <span>{promoLabel(promo)}</span>
      <span className="sr-only">({kind.label})</span>
    </span>
  )
}

export { KINDS as PROMOTION_KINDS }
