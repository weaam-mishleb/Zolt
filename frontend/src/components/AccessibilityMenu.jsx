import { useEffect, useRef, useState } from 'react'
import { Check, Minus, Plus, RotateCcw } from 'lucide-react'
import { DEFAULTS, readSettings, saveSettings, TEXT_SIZES } from '../lib/a11y'

const LABELS = {
  contrast: 'ניגודיות גבוהה',
  links: 'הדגשת קישורים',
  font: 'גופן קריא',
  spacing: 'ריווח טקסט',
  still: 'עצירת תנועה',
}

/**
 * Display settings, always in reach in the header. Not a modal: the page stays
 * visible beside it, so each change shows at once.
 */
export default function AccessibilityMenu({ navigate }) {
  const [open, setOpen] = useState(false)
  const [settings, setSettings] = useState(readSettings)
  const boxRef = useRef(null)
  const buttonRef = useRef(null)

  useEffect(() => {
    if (!open) return
    const onDoc = (e) => !boxRef.current.contains(e.target) && setOpen(false)
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      setOpen(false)
      buttonRef.current.focus()
    }
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [open])

  function change(next) {
    setSettings(next)
    saveSettings(next)
  }
  const toggle = (option) =>
    change({
      ...settings,
      on: settings.on.includes(option)
        ? settings.on.filter((o) => o !== option)
        : [...settings.on, option],
    })
  const step = TEXT_SIZES.indexOf(settings.size)
  const resize = (by) => change({ ...settings, size: TEXT_SIZES[step + by] })

  const round =
    'grid h-9 w-9 place-items-center rounded-full border border-line text-ink transition-colors hover:border-ink disabled:cursor-not-allowed disabled:opacity-40'
  return (
    <div ref={boxRef}>
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls="a11y-menu"
        aria-label="תפריט נגישות"
        title="תפריט נגישות"
        className="grid h-10 w-10 place-items-center rounded-full border border-white bg-black text-white transition-colors hover:bg-neutral-800 aria-expanded:ring-2 aria-expanded:ring-ink aria-expanded:ring-offset-2"
      >
        <svg width="32" height="32" viewBox="0 0 32 32" fill="currentColor" aria-hidden="true">
          <circle cx="16" cy="5" r="3.4" />
          <path d="M5 9Q16 11 27 9C29 8.6 29.8 11.5 27.5 12L20 13.5Q18.6 13.8 18.8 15.5L19.2 19L22.2 28C23 30.5 19.5 31.5 18.6 29.2L16 21.8L13.4 29.2C12.5 31.5 9 30.5 9.8 28L12.8 19L13.2 15.5Q13.4 13.8 12 13.5L4.5 12C2.2 11.5 3 8.6 5 9Z" />
        </svg>
      </button>

      {open && (
        <section
          id="a11y-menu"
          aria-label="תפריט נגישות"
          className="animate-in absolute left-4 top-full z-40 mt-1 max-h-[calc(100dvh-15rem)] w-[min(20rem,calc(100vw-2rem))] overflow-y-auto rounded-[12px] border border-line bg-white p-4 shadow-2xl"
        >
          <h2 className="font-bold">נגישות</h2>

          <div className="mt-3 flex items-center justify-between gap-3">
            <span className="text-sm font-medium">גודל טקסט</span>
            <span className="flex items-center gap-2">
              <button type="button" aria-label="הקטנת הטקסט" disabled={step === 0} onClick={() => resize(-1)} className={round}>
                <Minus size={16} aria-hidden="true" />
              </button>
              <span role="status" className="num min-w-[3.2rem] text-center text-sm font-semibold" dir="ltr">
                {settings.size}%
              </span>
              <button
                type="button"
                aria-label="הגדלת הטקסט"
                disabled={step === TEXT_SIZES.length - 1}
                onClick={() => resize(1)}
                className={round}
              >
                <Plus size={16} aria-hidden="true" />
              </button>
            </span>
          </div>

          <div className="mt-3 space-y-1.5">
            {Object.entries(LABELS).map(([option, label]) => {
              const on = settings.on.includes(option)
              return (
                <button
                  key={option}
                  type="button"
                  aria-pressed={on}
                  onClick={() => toggle(option)}
                  className={`flex w-full items-center justify-between rounded-[10px] border px-3 py-2.5 text-sm font-medium transition-colors ${
                    on ? 'border-ink bg-ink text-white' : 'border-line hover:border-ink'
                  }`}
                >
                  {label}
                  {on && <Check size={16} strokeWidth={3} aria-hidden="true" />}
                </button>
              )
            })}
          </div>

          <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3 text-sm">
            <button
              type="button"
              onClick={() => change(DEFAULTS)}
              className="flex items-center gap-1.5 rounded py-1 font-medium text-ink-soft hover:text-ink"
            >
              <RotateCcw size={15} aria-hidden="true" />
              איפוס ההגדרות
            </button>
            <a
              href="/accessibility"
              onClick={(e) => {
                e.preventDefault()
                setOpen(false)
                navigate('/accessibility')
              }}
              className="py-1 font-medium underline underline-offset-2"
            >
              הצהרת נגישות
            </a>
          </div>
        </section>
      )}
    </div>
  )
}
