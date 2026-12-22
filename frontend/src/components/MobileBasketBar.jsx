import { useEffect, useRef, useState } from 'react'
import { ShoppingBasket, X } from 'lucide-react'
import { useModalFocus } from '../hooks/useModalFocus'

/**
 * Phones only: the basket as a bar pinned to the bottom of the screen.
 *
 * On a phone the basket used to sit inline under the search box, so every
 * product added pushed the shelves further down the page. Here it stays out of
 * the way and always in reach: the count, the city, and the next step, with the
 * full basket a tap away in a sheet.
 */
export function MobileBasketBar({ count, city, ready, comparing, onOpen, onCompare }) {
  // The badge bumps when the count changes, so a tap on "add" further up the
  // page visibly lands somewhere.
  const [bumpKey, setBumpKey] = useState(0)
  const prev = useRef(count)
  useEffect(() => {
    if (count !== prev.current) setBumpKey((k) => k + 1)
    prev.current = count
  }, [count])

  return (
    <div className="pb-safe fixed inset-x-0 bottom-0 z-40 border-t border-line bg-white/95 shadow-[0_-10px_30px_-18px_rgba(22,33,62,0.35)] backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center gap-3 px-4 py-2.5">
        <button
          type="button"
          onClick={onOpen}
          aria-haspopup="dialog"
          className="flex min-w-0 flex-1 items-center gap-3 rounded-[10px] py-1 text-right"
        >
          <span className="relative grid h-10 w-10 shrink-0 place-items-center rounded-full bg-wash text-ink">
            <ShoppingBasket size={20} aria-hidden="true" />
            <span
              key={bumpKey}
              className="bump num absolute -left-1 -top-1 grid h-5 min-w-5 place-items-center rounded-full bg-ink px-1 text-[0.6875rem] font-semibold text-white"
            >
              {count}
            </span>
          </span>
          <span className="min-w-0">
            <span className="block text-sm font-semibold leading-tight">הסל שלי</span>
            <span className={`block truncate text-[0.8125rem] ${city ? 'text-ink-soft' : 'text-alert'}`}>
              {city || 'עוד לא נבחרה עיר'}
            </span>
          </span>
        </button>
        <button
          type="button"
          onClick={comparing ? undefined : ready ? onCompare : onOpen}
          aria-disabled={comparing} // not `disabled`, which would drop the keyboard
          className="shrink-0 rounded-[10px] bg-ink px-5 py-3 text-sm font-semibold text-white transition-colors hover:bg-ink-soft aria-disabled:cursor-not-allowed aria-disabled:bg-wash aria-disabled:text-mute"
        >
          {comparing ? 'משווה…' : ready ? 'השוואה' : 'בחירת עיר'}
        </button>
      </div>
    </div>
  )
}

/** A modal sheet that rises from the bottom edge. Escape and the backdrop close it. */
export function BottomSheet({ open, onClose, label, children }) {
  const windowRef = useRef(null)
  const panelRef = useRef(null)
  useModalFocus(windowRef, panelRef, open)

  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    const { overflow } = document.body.style
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = overflow
    }
  }, [open, onClose])

  if (!open) return null

  return (
    <div ref={windowRef} className="fixed inset-0 z-50" role="dialog" aria-modal="true" aria-label={label}>
      <button
        type="button"
        aria-label="סגירה"
        tabIndex={-1} // the X inside does the same
        onClick={onClose}
        className="absolute inset-0 h-full w-full cursor-default bg-ink/40"
      />
      <div
        ref={panelRef}
        tabIndex={-1}
        className="sheet-up pb-safe absolute inset-x-0 bottom-0 max-h-[88vh] overflow-y-auto rounded-t-[18px] bg-white px-5 pt-3 outline-none"
      >
        <div className="mb-2 flex items-center justify-between">
          <span aria-hidden="true" className="mx-auto h-1 w-10 rounded-full bg-line" />
        </div>
        <button
          type="button"
          onClick={onClose}
          aria-label="סגירת הסל"
          className="absolute left-3 top-3 grid h-9 w-9 place-items-center rounded-full text-mute transition-colors hover:bg-wash hover:text-ink"
        >
          <X size={18} aria-hidden="true" />
        </button>
        <div className="pb-5 pt-5">{children}</div>
      </div>
    </div>
  )
}
