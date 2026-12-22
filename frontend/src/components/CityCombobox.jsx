import { useEffect, useRef, useState } from 'react'
import { MapPin, X } from 'lucide-react'

/**
 * Searchable city selector: type to filter, click or use ↑/↓/Enter to pick.
 */
export default function CityCombobox({ cities, value, onChange, placeholder = 'באיזו עיר אתם קונים?', inputId }) {
  const [query, setQuery] = useState(value || '')
  const [open, setOpen] = useState(false)
  const [highlight, setHighlight] = useState(0)
  const boxRef = useRef(null)

  useEffect(() => setQuery(value || ''), [value])

  useEffect(() => {
    const onDoc = (e) => boxRef.current && !boxRef.current.contains(e.target) && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const term = query.trim()
  const filtered = (term ? cities.filter((c) => c.includes(term)) : cities).slice(0, 60)

  const select = (c) => {
    onChange(c)
    setQuery(c)
    setOpen(false)
  }

  // A city typed out in full counts as chosen, without a trip to the list.
  // Leaving the field (or pressing Enter) with "אריאל" in it used to keep the
  // compare button disabled until the shopper also clicked the suggestion.
  const exact = cities.find((c) => c === term)
  const commitExact = () => {
    if (exact && exact !== value) select(exact)
  }

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      setOpen(true)
      e.preventDefault()
      setHighlight((h) => {
        const next = e.key === 'ArrowDown' ? h + 1 : h - 1
        return Math.max(0, Math.min(next, filtered.length - 1))
      })
    } else if (e.key === 'Enter' && (exact || (open && filtered[highlight]))) {
      e.preventDefault()
      select(exact || filtered[highlight])
    } else if (e.key === 'Escape') {
      setOpen(false)
    }
  }

  return (
    <div ref={boxRef} className="relative">
      <MapPin
        size={17}
        aria-hidden="true"
        className="pointer-events-none absolute inset-y-0 right-3 my-auto text-mute"
      />
      <input
        name="city-search"
        autoCorrect="off"
        spellCheck={false}
        data-1p-ignore
        data-lpignore="true"
        value={query}
        onChange={(e) => {
          setQuery(e.target.value)
          setOpen(true)
          setHighlight(0)
          if (e.target.value === '') onChange('')
        }}
        id={inputId}
        onFocus={() => setOpen(true)}
        onKeyDown={onKeyDown}
        onBlur={commitExact}
        aria-label="עיר להשוואה"
        placeholder={placeholder}
        role="combobox"
        aria-expanded={open}
        autoComplete="off"
        className="w-full rounded-[10px] border border-line bg-white py-2.5 pr-9 pl-9 text-ink outline-none transition placeholder:text-mute focus:border-ink focus:shadow-[0_0_0_3px_rgba(22,33,62,0.1)] focus-visible:outline-none"
      />
      {value && (
        <button
          type="button"
          onClick={() => {
            onChange('')
            setQuery('')
            setOpen(false)
          }}
          aria-label="ניקוי העיר"
          className="absolute inset-y-0 left-2 my-auto flex h-7 w-7 items-center justify-center rounded-full text-mute transition-colors hover:bg-wash hover:text-ink"
        >
          <X size={15} aria-hidden="true" />
        </button>
      )}

      {open && (filtered.length > 0 || term) && (
        <ul className="absolute z-30 mt-1.5 max-h-64 w-full overflow-auto rounded-[10px] border border-line bg-white p-1 shadow-[0_18px_40px_-18px_rgba(22,33,62,0.35)]">
          {filtered.map((c, i) => (
            <li key={c}>
              <button
                type="button"
                onMouseEnter={() => setHighlight(i)}
                onClick={() => select(c)}
                className={`flex w-full items-center rounded-[8px] px-3 py-2 text-right text-sm transition-colors ${
                  i === highlight ? 'bg-ink text-white' : 'text-ink hover:bg-wash'
                }`}
              >
                {c}
              </button>
            </li>
          ))}
          {term && filtered.length === 0 && (
            <li className="px-3 py-3 text-center text-sm text-mute">אין סניפים בעיר בשם "{term}"</li>
          )}
        </ul>
      )}
    </div>
  )
}
