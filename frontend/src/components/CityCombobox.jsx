import { useEffect, useId, useRef, useState } from 'react'
import { MapPin, X } from 'lucide-react'
import { matchCities } from '../utils/matchCities.js'

/**
 * Searchable city selector: type to filter, click or use ↑/↓/Enter to pick.
 */
export default function CityCombobox({ cities, value, onChange, placeholder = 'באיזו עיר אתם קונים?', inputId }) {
  const [query, setQuery] = useState(value || '')
  const [open, setOpen] = useState(false)
  const [highlight, setHighlight] = useState(0)
  const boxRef = useRef(null)
  const listRef = useRef(null)
  const inputRef = useRef(null)
  const listId = useId()

  useEffect(() => setQuery(value || ''), [value])

  useEffect(() => {
    const onDoc = (e) => boxRef.current && !boxRef.current.contains(e.target) && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [])

  const term = query.trim()
  const filtered = matchCities(cities, term).slice(0, 60)

  const select = (c) => {
    onChange(c)
    setQuery(c)
    setOpen(false)
  }

  const pick = (c) => {
    // On a phone the keyboard would stay up, covering the compare button.
    // Before select(): leaving the field commits a city typed out in full.
    if (window.matchMedia('(pointer: coarse)').matches) inputRef.current.blur()
    select(c)
  }

  // A city typed out in full counts as chosen, without a trip to the list.
  // Leaving the field (or pressing Enter) with "אריאל" in it used to keep the
  // compare button disabled until the shopper also clicked the suggestion.
  const exact = cities.find((c) => c === term)
  const commitExact = () => {
    if (exact && exact !== value) select(exact)
  }

  const showList = open && filtered.length > 0

  // The keyboard moves through a list that is longer than its box.
  useEffect(() => {
    if (showList) listRef.current.children[highlight]?.scrollIntoView({ block: 'nearest' })
  }, [showList, highlight])

  const onKeyDown = (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      if (!open) {
        setOpen(true)
        return
      }
      setHighlight((h) => {
        const next = e.key === 'ArrowDown' ? h + 1 : h - 1
        return Math.max(0, Math.min(next, filtered.length - 1))
      })
    } else if (e.key === 'Enter' && (exact || (open && filtered[highlight]))) {
      e.preventDefault()
      select(exact || filtered[highlight])
    } else if (e.key === 'Escape' && open) {
      e.stopPropagation() // closes the list, not the sheet it is in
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
        ref={inputRef}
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
        onBlur={() => {
          commitExact()
          setOpen(false)
        }}
        aria-label="עיר להשוואה"
        placeholder={placeholder}
        role="combobox"
        aria-autocomplete="list"
        aria-expanded={showList}
        aria-controls={showList ? listId : undefined}
        aria-activedescendant={showList ? `${listId}-${highlight}` : undefined}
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

      {showList && (
        <ul
          ref={listRef}
          id={listId}
          role="listbox"
          aria-label="ערים"
          // Pressing an option must not take focus out of the field.
          onMouseDown={(e) => e.preventDefault()}
          className="absolute z-30 mt-1.5 max-h-64 w-full overflow-auto rounded-[10px] border border-line bg-white p-1 shadow-[0_18px_40px_-18px_rgba(22,33,62,0.35)]"
        >
          {filtered.map((c, i) => (
            <li
              key={c}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === highlight}
              onMouseEnter={() => setHighlight(i)}
              onClick={() => pick(c)}
              className={`cursor-pointer rounded-[8px] px-3 py-2 text-right text-sm transition-colors ${
                i === highlight ? 'bg-ink text-white' : 'text-ink'
              }`}
            >
              {c}
            </li>
          ))}
        </ul>
      )}
      <p
        role="status"
        className={
          open && term && filtered.length === 0
            ? 'absolute z-30 mt-1.5 w-full rounded-[10px] border border-line bg-white px-3 py-3 text-center text-sm text-mute shadow-[0_18px_40px_-18px_rgba(22,33,62,0.35)]'
            : 'sr-only'
        }
      >
        {open && term && filtered.length === 0 ? `אין סניפים בעיר בשם "${term}"` : ''}
      </p>
    </div>
  )
}
