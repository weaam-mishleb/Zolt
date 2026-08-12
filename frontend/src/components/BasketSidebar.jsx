import { useEffect, useState } from 'react'
import { BookmarkPlus } from 'lucide-react'
import CityCombobox from './CityCombobox.jsx'
import ProductImage from './ProductImage.jsx'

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
}) {
  const count = items.reduce((sum, it) => sum + it.quantity, 0)

  return (
    <aside className="lg:sticky lg:top-24 lg:self-start">
      <div className="rounded-3xl border border-white/70 bg-white/80 p-6 shadow-lg shadow-slate-900/[0.06] ring-1 ring-slate-900/5 backdrop-blur-xl">
        <div className="mb-4 flex items-center justify-between">
          <h2 className="flex items-center gap-2 text-lg font-bold text-slate-800">
            <span>🛒</span> הסל שלי
          </h2>
          <span className="rounded-full bg-emerald-100 px-3 py-1 text-sm font-semibold text-emerald-700">
            {count} פריטים
          </span>
        </div>

        <label className="mb-1.5 block text-sm font-medium text-slate-600">עיר להשוואה</label>
        <CityCombobox cities={cities} value={city} onChange={onCityChange} />

        <div className="my-4 h-px bg-slate-100" />

        {items.length === 0 ? (
          <div className="py-8 text-center">
            <div className="text-3xl opacity-60">🧺</div>
            <p className="mt-2 text-sm text-slate-400">הסל ריק — חפשו מוצרים והוסיפו אותם</p>
          </div>
        ) : (
          <ul className="mb-3 space-y-2">
            {items.map(({ product, quantity }) => (
              <li
                key={product.id}
                className="group flex items-center gap-2 rounded-2xl bg-slate-50/70 p-2 ring-1 ring-slate-200/50 transition hover:bg-white hover:shadow-sm hover:ring-slate-200"
              >
                <button
                  onClick={() => onRemove(product.id)}
                  title="הסר"
                  className="shrink-0 rounded-lg px-2 py-1 text-slate-300 transition hover:bg-rose-50 hover:text-rose-600"
                >
                  ✕
                </button>
                <ProductImage
                  barcode={product.barcode}
                  name={product.name}
                  manufacturer={product.manufacturer}
                  unitOfMeasure={product.unit_of_measure}
                  isWeighted={product.is_weighted}
                  size="sm"
                  className="ring-1 ring-slate-200/70"
                />
                <span className="min-w-0 flex-1 truncate text-sm text-slate-700">{product.name}</span>
                <div className="flex shrink-0 items-center gap-1 rounded-full bg-white p-0.5 ring-1 ring-slate-200">
                  <button
                    onClick={() => onDec(product.id)}
                    className="grid h-7 w-7 place-items-center rounded-full text-slate-600 transition hover:bg-slate-100"
                  >
                    −
                  </button>
                  <QuantityInput value={quantity} onChange={(n) => onSetQty(product.id, n)} />
                  <button
                    onClick={() => onInc(product.id)}
                    className="grid h-7 w-7 place-items-center rounded-full text-emerald-600 transition hover:bg-emerald-50"
                  >
                    +
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}

        {/* Only for signed-in shoppers: App passes no handler otherwise, so
            there is no button promising to save something that would need an
            account first. */}
        {items.length > 0 && onSaveCart && (
          <button
            onClick={onSaveCart}
            disabled={savingCart}
            className="mb-2.5 flex w-full items-center justify-center gap-2 rounded-2xl border border-emerald-200 bg-emerald-50/70 py-2.5 text-sm font-bold text-emerald-700 transition hover:border-emerald-300 hover:bg-emerald-50 disabled:opacity-50"
          >
            <BookmarkPlus size={16} />
            {savingCart ? 'שומר…' : 'שמור סל קניות'}
          </button>
        )}

        {items.length > 0 && (
          <button
            onClick={onClear}
            className="mb-3 w-full text-xs text-slate-400 transition hover:text-rose-500"
          >
            נקה סל
          </button>
        )}

        <button
          onClick={onCompare}
          disabled={!items.length || !city || comparing}
          className="w-full rounded-2xl bg-gradient-to-l from-emerald-600 to-teal-500 py-3.5 font-bold text-white shadow-lg shadow-emerald-600/25 transition hover:-translate-y-0.5 hover:shadow-emerald-600/40 disabled:translate-y-0 disabled:cursor-not-allowed disabled:from-slate-300 disabled:to-slate-300 disabled:shadow-none"
        >
          {comparing ? 'משווה…' : 'השוו מחירים'}
        </button>

        {!city && items.length > 0 && (
          <p className="mt-2 text-center text-xs text-slate-400">בחרו עיר כדי להשוות</p>
        )}
      </div>
    </aside>
  )
}

/**
 * Editable quantity field: type freely (positive integers only), may be empty
 * while typing, and falls back to 1 on blur / invalid input. Stays in sync with
 * the +/- buttons via the `value` prop.
 */
function QuantityInput({ value, onChange }) {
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
      aria-label="כמות"
      className="w-9 rounded-md bg-transparent text-center text-sm font-bold text-slate-800 outline-none transition focus:bg-slate-100"
    />
  )
}
