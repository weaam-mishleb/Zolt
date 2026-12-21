/**
 * Price — a shekel amount set the way a shelf tag sets it: whole shekels large,
 * agorot small and raised. On a tag the eye reads the shekels first, and that is
 * the number a shopper compares.
 *
 * Always wrapped in an LTR run. Inside RTL text "₪75.80" would otherwise have
 * its sign and digits reordered by the bidi algorithm.
 */
export const ils = new Intl.NumberFormat('he-IL', {
  style: 'currency',
  currency: 'ILS',
  maximumFractionDigits: 2,
})

export function splitPrice(value) {
  const n = Math.round(Number(value || 0) * 100)
  const sign = n < 0 ? '-' : ''
  const abs = Math.abs(n)
  return { sign, shekels: Math.floor(abs / 100), agorot: String(abs % 100).padStart(2, '0') }
}

export default function Price({ value, className = '', agorotClassName = 'text-[0.5em]', srLabel }) {
  const { sign, shekels, agorot } = splitPrice(value)
  return (
    <span dir="ltr" className={`num inline-flex items-start leading-none ${className}`}>
      <span className="sr-only">{srLabel ? `${srLabel} ` : ''}{ils.format(value)}</span>
      <span aria-hidden="true" className="me-[0.14em] text-[0.5em] leading-[1.35]">₪</span>
      <span aria-hidden="true">{sign}{shekels.toLocaleString('he-IL')}</span>
      <span aria-hidden="true" className={`ms-[0.04em] leading-[1.15] ${agorotClassName}`}>
        .{agorot}
      </span>
    </span>
  )
}
