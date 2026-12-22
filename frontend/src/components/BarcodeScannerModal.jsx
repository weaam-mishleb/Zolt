import { useEffect, useRef } from 'react'
import { Barcode, CameraOff, Flashlight, Loader2, Lock, ShieldAlert, X } from 'lucide-react'
import { ScannerStatus, useBarcodeScanner } from '../hooks/useBarcodeScanner'
import { useModalFocus } from '../hooks/useModalFocus'

// Every dead end gets its own copy. "Something went wrong" would cover all four
// in a third of the code and leave the shopper with no idea whether to tap
// again, change a setting, or give up — the recovery is different every time.
const FALLBACKS = {
  [ScannerStatus.DENIED]: {
    icon: Lock,
    title: 'אין הרשאה למצלמה',
    body: 'כדי לסרוק, אשרו גישה למצלמה בהגדרות הדפדפן ונסו שוב.',
  },
  [ScannerStatus.NO_CAMERA]: {
    icon: CameraOff,
    title: 'לא נמצאה מצלמה',
    body: 'המכשיר הזה לא מדווח על מצלמה אחורית זמינה. נסו מהטלפון, או חפשו את המוצר בשם.',
  },
  [ScannerStatus.INSECURE]: {
    icon: ShieldAlert,
    title: 'החיבור אינו מאובטח',
    body: 'דפדפנים מאפשרים גישה למצלמה רק ב-HTTPS. פתחו את האתר בכתובת המאובטחת.',
  },
  [ScannerStatus.ERROR]: {
    icon: CameraOff,
    title: 'המצלמה לא נפתחה',
    body: 'ייתכן שאפליקציה אחרת משתמשת בה כרגע. סגרו אותה ונסו שוב.',
  },
}

/**
 * Full-screen scanner: a bottom sheet on phones, a centred card from `sm` up.
 *
 * @param {object}   props
 * @param {boolean}  props.open
 * @param {Function} props.onClose
 * @param {Function} props.onDetect  `(barcode) => Promise<boolean>` — resolve true
 *   to close the sheet, false to keep scanning. A successful add resolves
 *   false: the session stays open so a run of items can be scanned one after
 *   another. The scanner is already paused when this runs, so an awaited
 *   lookup cannot be re-entered by the next frame.
 * @param {number}   props.addedCount Items added since the sheet opened.
 */
export default function BarcodeScannerModal({ open, onClose, onDetect, addedCount = 0 }) {
  const { videoRef, status, resume, torchOn, torchAvailable, toggleTorch } = useBarcodeScanner({
    active: open,
    onDetect: async (code) => {
      const consumed = await onDetect(code)
      if (consumed) onClose()
      else resume()
    },
  })

  const windowRef = useRef(null)
  const panelRef = useRef(null)
  useModalFocus(windowRef, panelRef, open)

  // Escape closes, and the page behind must not scroll while the sheet is up —
  // on iOS a scrolling body under a fixed overlay drags the overlay with it.
  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    const prevOverflow = document.body.style.overflow
    document.body.style.overflow = 'hidden'
    return () => {
      document.removeEventListener('keydown', onKey)
      document.body.style.overflow = prevOverflow
    }
  }, [open, onClose])

  if (!open) return null

  const fallback = FALLBACKS[status]
  const live = status === ScannerStatus.SCANNING || status === ScannerStatus.PAUSED

  return (
    <div ref={windowRef} className="fixed inset-0 z-[60] flex items-end justify-center sm:items-center">
      <button
        aria-label="סגירת הסורק"
        tabIndex={-1} // the X inside does the same
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-ink/70 backdrop-blur-sm"
      />

      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label="סריקת ברקוד"
        className="animate-in relative flex w-full max-w-md flex-col overflow-hidden outline-none rounded-t-3xl bg-white pb-[env(safe-area-inset-bottom)] shadow-2xl sm:rounded-[18px]"
      >
        {/* Grab handle. Purely affordance — the sheet is not draggable, but its
            absence is the first thing that makes a bottom sheet feel like a web
            page rather than an app. */}
        <div className="flex justify-center pt-2.5 sm:hidden">
          <span className="h-1.5 w-10 rounded-full bg-line" />
        </div>

        <header className="flex items-center justify-between px-5 pb-3 pt-3">
          <h2 className="flex items-center gap-2 text-lg font-bold text-ink">
            <Barcode size={20} className="text-ink" />
            סריקת ברקוד
            {addedCount > 0 && (
              <span
                // `key` on the count restarts the entrance animation on every
                // increment, so the badge visibly ticks instead of silently
                // changing a digit while the shopper is looking at the shelf.
                key={addedCount}
                className="animate-in rounded-full bg-ink px-2.5 py-0.5 text-sm font-semibold text-white"
              >
                {addedCount} בסל
              </span>
            )}
          </h2>
          <div className="flex items-center gap-1">
            {torchAvailable && live && (
              <button
                onClick={toggleTorch}
                aria-pressed={torchOn}
                aria-label="פנס"
                className={`rounded-xl p-2 transition ${
                  torchOn
                    ? 'bg-tag text-ink'
                    : 'text-mute hover:bg-line hover:text-ink-soft'
                }`}
              >
                <Flashlight size={18} />
              </button>
            )}
            <button
              onClick={onClose}
              aria-label="סגירה"
              className="rounded-xl p-2 text-mute transition hover:bg-line hover:text-ink-soft"
            >
              <X size={20} />
            </button>
          </div>
        </header>

        <div className="relative mx-4 mb-4 aspect-[4/3] overflow-hidden rounded-[12px] bg-ink">
          {/* The element stays mounted across every status so the ref is
              attached before the stream arrives — assigning srcObject to a node
              that React has not rendered yet is a silent black rectangle. */}
          <video
            ref={videoRef}
            playsInline
            muted
            autoPlay
            className={`h-full w-full object-cover transition-opacity duration-300 ${
              live ? 'opacity-100' : 'opacity-0'
            }`}
          />

          {live && <Viewfinder paused={status === ScannerStatus.PAUSED} />}

          {status === ScannerStatus.STARTING && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-white">
              <Loader2 size={26} className="animate-spin" />
              <p className="text-sm">מפעיל את המצלמה…</p>
            </div>
          )}

          {fallback && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 px-8 text-center">
              <span className="flex h-12 w-12 items-center justify-center rounded-[12px] bg-white/10 text-white">
                <fallback.icon size={24} />
              </span>
              <p className="font-semibold text-white">{fallback.title}</p>
              <p className="text-sm leading-relaxed text-white">{fallback.body}</p>
            </div>
          )}
        </div>

        {/* The sheet no longer closes itself on a hit, so it has to say that
            scanning continues — and offer the way out, since the shopper is
            now the one who decides when the run is over. */}
        <div className="px-6 pb-5 text-center">
          <p role="status" className="text-sm text-mute">
            {status === ScannerStatus.PAUSED
              ? 'רגע…'
              : live
                ? addedCount > 0
                  ? 'סרקו את המוצר הבא'
                  : 'כוונו את הברקוד למסגרת'
                : 'לא ניתן לסרוק כרגע'}
          </p>
          {addedCount > 0 && (
            <button
              onClick={onClose}
              className="mt-3 w-full rounded-[12px] bg-ink py-3 font-semibold text-white transition-colors hover:bg-ink-soft disabled:opacity-60"
            >
              סיימתי
            </button>
          )}
        </div>
      </div>
    </div>
  )
}

/**
 * Viewfinder: a dimmed surround with a clear window, four corner brackets and a
 * sweeping line.
 *
 * The dim is four positioned panels rather than one big `box-shadow: 0 0 0
 * 100vmax` spread — the shadow trick paints outside the rounded container on
 * Safari and bleeds over the sheet's corners.
 */
function Viewfinder({ paused }) {
  const corner = 'absolute h-7 w-7 border-white/90'
  return (
    <div className="pointer-events-none absolute inset-0">
      <div className="absolute inset-x-0 top-0 h-[22%] bg-ink/55" />
      <div className="absolute inset-x-0 bottom-0 h-[22%] bg-ink/55" />
      <div className="absolute inset-y-[22%] left-0 w-[8%] bg-ink/55" />
      <div className="absolute inset-y-[22%] right-0 w-[8%] bg-ink/55" />

      <div
        className={`absolute inset-x-[8%] inset-y-[22%] rounded-xl ring-2 transition-colors duration-200 ${
          paused ? 'ring-tag' : 'ring-white/25'
        }`}
      >
        <span className={`${corner} left-0 top-0 rounded-tl-xl border-l-[3px] border-t-[3px]`} />
        <span className={`${corner} right-0 top-0 rounded-tr-xl border-r-[3px] border-t-[3px]`} />
        <span className={`${corner} bottom-0 left-0 rounded-bl-xl border-b-[3px] border-l-[3px]`} />
        <span className={`${corner} bottom-0 right-0 rounded-br-xl border-b-[3px] border-r-[3px]`} />

        {/* Hidden while paused: a line still sweeping after a successful read
            says "still looking", which is the opposite of what just happened. */}
        {!paused && (
          <span className="scan-sweep absolute inset-x-3 top-0 h-0.5 rounded-full bg-tag shadow-[0_0_12px_2px_rgba(255,214,10,0.7)]" />
        )}
      </div>
    </div>
  )
}
