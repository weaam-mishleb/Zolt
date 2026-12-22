import { useCallback, useRef, useState } from 'react'
import { Check, X, AlertTriangle } from 'lucide-react'

// Minimal toast stack. The project has no notification primitive and no state
// library, so this follows the house style: a hook that owns an array and a
// component that renders it, wired together with plain props in App.

// Long enough to read. An error says what to do next, so it stays longer.
const DEFAULT_MS = { success: 5000, error: 10000 }

/**
 * Toast queue.
 *
 * `push` returns nothing useful on purpose — callers fire and forget. Timers
 * are tracked so unmount can clear them; an unmounted setState here would fire
 * on every scan-then-close, which is the noisiest possible dev warning.
 */
export function useToasts() {
  const [toasts, setToasts] = useState([])
  const timers = useRef(new Map())
  const nextId = useRef(0)

  const dismiss = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
    const timer = timers.current.get(id)
    if (timer) {
      clearTimeout(timer)
      timers.current.delete(id)
    }
  }, [])

  const push = useCallback(
    (message, { tone = 'success', detail = null, duration = DEFAULT_MS[tone] } = {}) => {
      const id = nextId.current++
      setToasts((prev) => {
        // Three is where a stack stops reading as feedback and starts reading
        // as a problem. Scanning six items fast should not bury the screen.
        const next = [...prev, { id, message, detail, tone }]
        return next.slice(-3)
      })
      timers.current.set(
        id,
        setTimeout(() => dismiss(id), duration),
      )
    },
    [dismiss],
  )

  return { toasts, push, dismiss }
}

const TONES = {
  success: {
    icon: Check,
    // Ink, like the primary button, so success reads as the same voice as the
    // action that caused it.
    wrap: 'border-line bg-white',
    badge: 'bg-ink text-white',
    detail: 'text-ink-soft',
  },
  error: {
    icon: AlertTriangle,
    wrap: 'border-alert/30 bg-white',
    badge: 'bg-alert text-white',
    detail: 'text-alert',
  },
}

/**
 * Fixed toast stack. Bottom-centre on phones (thumb-reachable, clear of the
 * scanner's close button), top-centre from `sm` up where the basket sidebar
 * owns the bottom-left corner.
 */
export default function ToastStack({ toasts, onDismiss }) {
  return (
    <div
      // Always on the page, even empty: a screen reader only reads out changes
      // to a region it already knew about.
      data-live
      // pointer-events-none on the container, auto on each toast: the stack sits
      // over the scanner viewfinder and must not swallow taps aimed at it.
      className="pointer-events-none fixed inset-x-0 bottom-[calc(5.5rem+env(safe-area-inset-bottom))] z-[70] flex flex-col items-center gap-2 px-4 sm:bottom-auto sm:top-6"
      role="status"
      aria-live="polite"
    >
      {toasts.map((t) => {
        const tone = TONES[t.tone] ?? TONES.success
        const Icon = tone.icon
        return (
          <div
            key={t.id}
            className={`animate-in pointer-events-auto flex w-full max-w-sm items-center gap-3 rounded-[12px] border px-3 py-2.5 shadow-[0_18px_40px_-18px_rgba(22,33,62,0.4)] ${tone.wrap}`}
          >
            <span
              className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-full ${tone.badge}`}
            >
              <Icon size={17} strokeWidth={3} />
            </span>
            <span className="min-w-0 flex-1">
              <span className="block break-words text-sm font-semibold text-ink">
                {t.message}
              </span>
              {t.detail && (
                <span className={`block break-words text-xs ${tone.detail}`}>{t.detail}</span>
              )}
            </span>
            <button
              onClick={() => onDismiss(t.id)}
              aria-label="סגירת ההודעה"
              className="shrink-0 rounded-full p-1 text-mute transition hover:bg-wash hover:text-ink"
            >
              <X size={15} strokeWidth={2.5} />
            </button>
          </div>
        )
      })}
    </div>
  )
}
