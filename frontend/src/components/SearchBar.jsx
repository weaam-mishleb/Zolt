import { useEffect, useRef, useState } from 'react'
import { Plus, ScanBarcode, Search } from 'lucide-react'
import { searchProducts } from '../api'
import Price from './Price.jsx'
import ProductImage from './ProductImage.jsx'
import { useOpenFamily } from '../hooks/useOpenFamily'
import { useDebounce } from '../hooks/useDebounce'
import { announce } from '../lib/announce'

// "55 גרם" / "1 ק"ג" — package size from the feed, so generic butcher-counter
// names ("בשר אדום טרי") become distinguishable in the dropdown.
function sizeLabel(p) {
  const q = p.quantity != null ? parseFloat(p.quantity) : null
  const qty = q && q > 0 ? (Number.isInteger(q) ? String(q) : q.toFixed(1)) : ''
  return [qty, p.unit_qty || ''].filter(Boolean).join(' ').trim() || null
}

// The flavors window opens over the list, which should still be there after it.
const inWindow = (el) => el?.closest?.('[role="dialog"]')

const NONE = 'לא נמצא מוצר בשם הזה'

export default function SearchBar({ onAdd, onScanClick }) {
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null) // null = nothing searched yet
  const [open, setOpen] = useState(false)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const openFamily = useOpenFamily()
  const debounced = useDebounce(query, 300)
  const boxRef = useRef(null)
  const inputRef = useRef(null)

  useEffect(() => {
    const term = debounced.trim()
    if (term.length < 2) {
      setResults(null)
      setError(null)
      return
    }
    let active = true
    setLoading(true)
    setError(null)
    searchProducts(term, 8)
      .then((data) => {
        if (!active) return
        setResults(data)
        setOpen(true)
        announce(
          data.length === 0 ? NONE : data.length === 1 ? 'נמצא מוצר אחד' : `נמצאו ${data.length} מוצרים, ברשימה מתחת לשדה`,
        )
      })
      .catch((err) => {
        if (!active) return
        const message = err.detail || 'לא ניתן להתחבר לשרת'
        setError(message)
        announce(message)
        setResults([])
        setOpen(true)
      })
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [debounced])

  useEffect(() => {
    const onDocClick = (e) =>
      boxRef.current && !boxRef.current.contains(e.target) && !inWindow(e.target) && setOpen(false)
    document.addEventListener('mousedown', onDocClick)
    return () => document.removeEventListener('mousedown', onDocClick)
  }, [])

  function handleAdd(product, byKeyboard) {
    onAdd(product)
    setQuery('')
    setResults(null)
    setOpen(false)
    // The list goes away with the button that was pressed. Keyboard only: on a
    // phone this would pop the on-screen keyboard back up after every tap.
    if (byKeyboard) inputRef.current.focus()
  }

  return (
    <div
      ref={boxRef}
      className="relative"
      onBlur={(e) => {
        const to = e.relatedTarget
        // Safari does not focus a pressed button but the nearest thing around it
        // that takes focus: <main>. Closing then would take the button away
        // before the click reaches it.
        if (!to || to.contains(boxRef.current) || boxRef.current.contains(to) || inWindow(to)) return
        setOpen(false)
      }}
      onKeyDown={(e) => {
        if (e.key !== 'Escape' || !open) return
        inputRef.current.focus()
        setOpen(false)
      }}
    >
      <div className="relative">
        <Search
          size={20}
          aria-hidden="true"
          className="pointer-events-none absolute inset-y-0 right-4 my-auto text-mute"
        />
        <input
          ref={inputRef}
          type="search"
          name="product-search"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          data-1p-ignore
          data-lpignore="true"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          onFocus={() => (results || error) && setOpen(true)}
          placeholder="חלב, במבה, קפה…"
          aria-label="חיפוש מוצר"
          enterKeyHint="search"
          className="w-full rounded-[var(--radius-card)] border-2 border-ink bg-white py-3.5 pr-12 pl-20 text-lg text-ink outline-none transition placeholder:text-mute focus:shadow-[0_0_0_4px_rgba(22,33,62,0.12)] focus-visible:outline-none"
        />
        {loading && (
          <span className="absolute inset-y-0 left-16 flex items-center text-sm text-mute">
            מחפש…
          </span>
        )}

        {/* Inside the search field rather than floating over the page: scanning
            and typing are the same job — naming a product — so they belong in
            the same control. A FAB would also collide with the sticky basket
            summary that already owns the bottom-left corner on mobile. */}
        {onScanClick && (
          <button
            type="button"
            onClick={onScanClick}
            aria-label="סריקת ברקוד"
            title="סריקת ברקוד"
            className="absolute inset-y-2 left-2 flex aspect-square items-center justify-center rounded-[10px] bg-ink text-white transition-colors hover:bg-ink-soft"
          >
            <ScanBarcode size={21} strokeWidth={2.2} />
          </button>
        )}
      </div>

      {open && (results || error) && (
        <ul className="absolute z-20 mt-2 max-h-[26rem] w-full overflow-auto rounded-[var(--radius-card)] border border-line bg-white p-1.5 shadow-[0_18px_40px_-18px_rgba(22,33,62,0.35)]">
          {error && <li className="px-3 py-3 text-center text-sm text-alert">{error}</li>}
          {!error && results.length === 0 && <li className="px-3 py-3 text-center text-sm text-ink-soft">{NONE}</li>}
          {results?.map((p) => (
            <li key={p.id} className="flex items-center gap-2 rounded-[10px] pl-2.5 transition-colors hover:bg-wash">
              <button
                type="button"
                onClick={() => openFamily(p)}
                aria-haspopup="dialog"
                className="group flex min-w-0 flex-1 items-center gap-3 rounded-[10px] px-2.5 py-2 text-right"
              >
                {/* Same tile the basket and the comparison use, so a product keeps
                    one identity from search to result. It is placeholder-first by
                    design: Open Food Facts has a usable image for 7% of our real
                    GTINs (measured, scripts/off_coverage.py), so the generated
                    monogram is the normal case rather than a fallback. */}
                <ProductImage
                  barcode={p.barcode}
                  name={p.name}
                  manufacturer={p.manufacturer}
                  unitOfMeasure={p.unit_of_measure}
                  isWeighted={p.is_weighted}
                  size="sm"
                  className="ring-1 ring-line"
                />
                <span className="min-w-0 flex-1">
                  <span className="block break-words font-medium text-ink group-hover:underline">{p.name}</span>
                  <span className="flex flex-wrap items-center gap-x-2.5 text-xs text-mute">
                    {p.price != null && (
                      <span className="flex items-center gap-1 text-ink-soft">
                        מ־
                        <Price value={p.price} className="text-[0.9375rem] font-bold text-ink" agorotClassName="text-[0.65em]" />
                      </span>
                    )}
                    {p.manufacturer && <span>{p.manufacturer}</span>}
                    {sizeLabel(p) && <span className="num">{sizeLabel(p)}</span>}
                    {p.is_weighted ? <span>נמכר במשקל</span> : null}
                    {p.availability > 0 && <span className="num">ב-{p.availability} סניפים</span>}
                    <span className="font-medium text-ink underline underline-offset-2">מוצרים דומים</span>
                  </span>
                </span>
              </button>
              <button
                type="button"
                onClick={(e) => handleAdd(p, e.detail === 0)}
                aria-label={`הוספה לסל: ${p.name}`}
                className="flex shrink-0 items-center gap-1 rounded-[8px] border border-ink px-3 py-2 text-xs font-semibold text-ink transition-colors hover:bg-ink hover:text-white"
              >
                <Plus size={13} aria-hidden="true" />
                הוספה
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}
