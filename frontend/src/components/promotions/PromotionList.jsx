import { useState } from 'react'
import { ChevronDown } from 'lucide-react'
import { promoLabel } from './PromotionBadge.jsx'

const RESTRICTIONS = {
  club: 'לחברי מועדון',
  coupon: 'עם קופון',
  conditional: 'בתנאים',
}

/**
 * Every other promotion on this product at this branch.
 *
 * The line already shows the offer that set its price and the nearest one the
 * shopper could unlock. This is the rest, including club and coupon offers that
 * the price ignores on purpose, so each one names its condition.
 */
export default function PromotionList({ item, align = 'center' }) {
  const [open, setOpen] = useState(false)
  const shown = new Set(
    [item?.applied_promotion, item?.available_promotion, item?.alternative_promotion]
      .filter(Boolean)
      .map((p) => p.id),
  )
  const rest = (item?.promotions ?? []).filter((p) => !p.applied && !shown.has(p.id))
  if (!rest.length) return null

  const label = rest.length === 1 ? 'עוד מבצע אחד' : `עוד ${rest.length} מבצעים`
  return (
    <div className={`flex w-full flex-col gap-1.5 ${align === 'end' ? 'items-end' : 'items-center'}`}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="inline-flex items-center gap-0.5 rounded-[var(--radius-tag)] px-1.5 py-1 text-[0.6875rem] font-semibold text-ink-soft underline decoration-line underline-offset-2 hover:text-ink"
      >
        {label}
        <ChevronDown
          size={12}
          aria-hidden="true"
          className={`transition-transform ${open ? 'rotate-180' : ''}`}
        />
      </button>
      {open && (
        <ul className="w-full space-y-1.5 whitespace-normal text-right">
          {rest.map((p) => {
            const main = promoLabel(p)
            const conditions = [
              RESTRICTIONS[p.restriction],
              p.min_basket_amount > 0 && `בקנייה מעל ₪${Number(p.min_basket_amount)}`,
            ].filter(Boolean)
            return (
              <li key={p.id} className="border-r-2 border-tag-deep pr-2 text-[0.6875rem] leading-snug">
                <span className="block font-semibold text-ink">{main}</span>
                {conditions.length > 0 && (
                  <span className="block font-medium text-ink-soft">{conditions.join(', ')}</span>
                )}
                {p.description && p.description !== main && (
                  <span className="block font-normal text-mute">{p.description}</span>
                )}
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}
