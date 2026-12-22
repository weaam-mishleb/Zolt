import { useEffect, useRef } from 'react'

/**
 * Asks once about cookies, and again from the footer. The two answers look the
 * same on purpose: refusing must be as easy as agreeing.
 *
 * @param {object}   props
 * @param {boolean}  props.focus     take the keyboard, when it was asked for
 * @param {Function} props.onChoose  `('all' | 'necessary') => void`
 * @param {Function} props.navigate
 */
export default function CookieBanner({ focus, onChoose, navigate }) {
  const ref = useRef(null)
  useEffect(() => {
    if (focus) ref.current.focus()
  }, [focus])

  const button =
    'flex-1 whitespace-nowrap rounded-[10px] bg-ink px-5 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-ink-soft'
  return (
    // Under the basket sheet and the sign-in window, over the mobile basket bar.
    <section
      ref={ref}
      tabIndex={-1}
      aria-label="עוגיות"
      className="fixed inset-x-0 bottom-0 z-[45] max-h-[70dvh] overflow-y-auto border-t border-line bg-white pb-[env(safe-area-inset-bottom)] shadow-[0_-10px_30px_-18px_rgba(22,33,62,0.35)] outline-none"
    >
      <div className="mx-auto flex max-w-6xl flex-col gap-3 px-4 py-4 md:flex-row md:items-center md:gap-8">
        <p className="min-w-0 flex-1 text-sm leading-relaxed text-ink-soft">
          <b className="font-semibold text-ink">עוגיות ב־Zolt.</b> האתר שומר בדפדפן רק מה שנחוץ לו: הסל, הכניסה לחשבון
          וההגדרות שלכם. כפתור הכניסה של Google מוסיף עוגייה של Google, רק אם תאשרו. אין עוגיות פרסום או מעקב.{' '}
          <a
            href="/privacy"
            onClick={(e) => {
              e.preventDefault()
              navigate('/privacy')
            }}
            className="font-medium text-ink underline underline-offset-2"
          >
            מדיניות הפרטיות
          </a>
        </p>
        <div className="flex shrink-0 gap-2.5">
          <button type="button" onClick={() => onChoose('all')} className={button}>
            אישור הכול
          </button>
          <button type="button" onClick={() => onChoose('necessary')} className={button}>
            רק הכרחי
          </button>
        </div>
      </div>
    </section>
  )
}
