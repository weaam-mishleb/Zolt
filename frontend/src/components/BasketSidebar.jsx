import { useEffect, useRef, useState } from 'react'
import { BookmarkPlus, Minus, Plus, ShoppingBasket, X } from 'lucide-react'
import CityCombobox from './CityCombobox.jsx'
import ProductImage from './ProductImage.jsx'
import { useOpenFamily } from '../hooks/useOpenFamily'
import { useFocusRescue } from '../hooks/useFocusRescue'

/**
 * The basket: city, items, and the one button that matters.
 *
 * The button always names the next step instead of sitting greyed out: with an
 * empty basket it says to add products, with no city it takes the shopper to
 * the city field, and once both are there it says where it will compare.
 *
 * `variant="sheet"` renders it bare, for the mobile bottom sheet that supplies
 * its own surface.
 */
export default function BasketSidebar({
  items,
  cities,
  city,
  onCityChange,
  onInc,
  onDec,
  onSetQty,
  onRemove,
  onClear,
  onCompare,
  comparing,
  onSaveCart,
  savingCart = false,
  variant = 'aside',
}) {
  const count = items.reduce((sum, it) => sum + it.quantity, 0)
  const cityInputId = `city-input-${variant}`
  const sheet = variant === 'sheet'
  const openFamily = useOpenFamily()
  const titleRef = useRef(null)
  useFocusRescue(titleRef, items.length)

  let cta = { label: `השוואת מחירים ב${city}`, onClick: onCompare }
  if (comparing) cta = { label: 'משווה מחירים…', busy: true }
  else if (!items.length) cta = { label: 'הוסיפו מוצרים כדי להשוות', disabled: true }
  else if (!city)
    cta = {
      label: 'בחרו עיר להשוואה',
      onClick: () => document.getElementById(cityInputId)?.focus(),
      disabled: false,
    }

  const body = (
    <>
      <div className="mb-4 flex items-baseline justify-between">
        <h2 ref={titleRef} tabIndex={-1} className="text-lg font-bold">הסל שלי</h2>
        <span className="num text-sm text-mute">
          {count === 0 ? 'ריק' : count === 1 ? 'פריט אחד' : `${count} פריטים`}
        </span>
      </div>

      <label htmlFor={cityInputId} className="mb-1.5 block text-sm font-medium text-ink-soft">
        עיר
      </label>
      <CityCombobox cities={cities} value={city} onChange={onCityChange} inputId={cityInputId} />

      {items.length === 0 ? (
        <div className="mt-4 flex flex-col items-center rounded-[10px] border border-dashed border-line px-4 py-7 text-center">
          <ShoppingBasket size={28} strokeWidth={1.6} className="text-mute" aria-hidden="true" />
          <p className="mt-2 text-sm text-ink-soft">חפשו מוצר או סרקו ברקוד, והוא יופיע כאן.</p>
        </div>
      ) : (
        <ul className={`mt-4 divide-y divide-line border-y border-line px-0.5 ${sheet ? '' : 'max-h-[46vh] overflow-y-auto'}`}>
          {items.map(({ product, quantity }) => (
            <li key={product.id} className="flex flex-wrap items-center gap-2.5 py-2">
              <button
                type="button"
                onClick={() => openFamily(product)}
                aria-haspopup="dialog"
                aria-label={`${product.name}, טעמים ומוצרים דומים`}
                className="group flex min-w-[9rem] flex-1 items-center gap-2.5 rounded-[8px] text-right"
              >
                <ProductImage
                  barcode={product.barcode}
                  name={product.name}
                  manufacturer={product.manufacturer}
                  unitOfMeasure={product.unit_of_measure}
                  isWeighted={product.is_weighted}
                  size="sm"
                  className="ring-1 ring-line"
                />
                <span className="min-w-0 flex-1 break-words text-sm leading-snug text-ink group-hover:underline">{product.name}</span>
              </button>
              <div className="ms-auto flex shrink-0 items-center rounded-full border border-line bg-white">
                <button
                  type="button"
                  onClick={() => onDec(product.id)}
                  aria-label={quantity > 1 ? `פחות ${product.name}` : `הסרת ${product.name}`}
                  className="grid h-8 w-8 place-items-center rounded-full text-ink-soft transition-colors hover:bg-wash"
                >
                  <Minus size={14} aria-hidden="true" />
                </button>
                <QuantityInput name={product.name} value={quantity} onChange={(n) => onSetQty(product.id, n)} />
                <button
                  type="button"
                  onClick={() => onInc(product.id)}
                  aria-label={`עוד ${product.name}`}
                  className="grid h-8 w-8 place-items-center rounded-full text-ink transition-colors hover:bg-wash"
                >
                  <Plus size={14} aria-hidden="true" />
                </button>
              </div>
              <button
                type="button"
                onClick={() => onRemove(product.id)}
                aria-label={`הסרת ${product.name}`}
                className="grid h-8 w-8 shrink-0 place-items-center rounded-full text-mute transition-colors hover:bg-alert-soft hover:text-alert"
              >
                <X size={15} aria-hidden="true" />
              </button>
            </li>
          ))}
        </ul>
      )}

      <button
        type="button"
        onClick={cta.onClick}
        disabled={cta.disabled}
        aria-disabled={cta.busy} // `disabled` would drop the keyboard from the button just pressed
        className="mt-4 w-full rounded-[10px] bg-ink py-3.5 font-semibold text-white transition-colors hover:bg-ink-soft disabled:cursor-not-allowed disabled:bg-wash disabled:text-mute aria-disabled:cursor-not-allowed aria-disabled:bg-wash aria-disabled:text-mute"
      >
        {cta.label}
      </button>

      {items.length > 0 && (
        <div className="mt-2 flex items-center justify-between text-sm">
          {/* Only for signed-in shoppers: App passes no handler otherwise, so
              there is no button promising to save something that would need an
              account first. */}
          {onSaveCart ? (
            <button
              type="button"
              onClick={savingCart ? undefined : onSaveCart}
              aria-disabled={savingCart}
              className="flex items-center gap-1.5 rounded-[8px] px-2 py-1.5 font-medium text-ink transition-colors hover:bg-wash aria-disabled:opacity-50"
            >
              <BookmarkPlus size={16} aria-hidden="true" />
              {savingCart ? 'שומר…' : 'שמירת הסל'}
            </button>
          ) : (
            <span />
          )}
          <button
            type="button"
            onClick={onClear}
            className="rounded-[8px] px-2 py-1.5 text-mute transition-colors hover:bg-alert-soft hover:text-alert"
          >
            ריקון הסל
          </button>
        </div>
      )}
    </>
  )

  if (sheet) return body

  return (
    <aside className="lg:sticky lg:top-20 lg:self-start">
      <div className="rounded-[var(--radius-card)] border border-line bg-white p-5">{body}</div>
    </aside>
  )
}

/**
 * Editable quantity field: type freely (positive integers only), may be empty
 * while typing, and falls back to 1 on blur / invalid input. Stays in sync with
 * the +/- buttons via the `value` prop.
 */
export function QuantityInput({ name, value, onChange }) {
  const [text, setText] = useState(String(value))

  useEffect(() => {
    setText(String(value))
  }, [value])

  function handleChange(e) {
    const v = e.target.value
    if (v === '' || /^\d+$/.test(v)) {
      setText(v)
      const n = parseInt(v, 10)
      if (Number.isInteger(n) && n >= 1) onChange(n)
    }
  }

  function handleBlur() {
    const n = parseInt(text, 10)
    const safe = Number.isInteger(n) && n >= 1 ? n : 1
    setText(String(safe))
    onChange(safe)
  }

  return (
    <input
      type="text"
      inputMode="numeric"
      value={text}
      onChange={handleChange}
      onBlur={handleBlur}
      onFocus={(e) => e.target.select()}
      aria-label={`כמות, ${name}`}
      className="num w-8 rounded-md bg-transparent text-center text-sm font-semibold text-ink outline-none transition focus:bg-wash"
    />
  )
}
