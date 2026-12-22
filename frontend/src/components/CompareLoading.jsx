import { useEffect, useState } from 'react'

/**
 * What the shopper sees while a comparison runs: the shape of the answer that
 * is coming (the tag, then the ranking), not an empty block.
 *
 * Usually this lasts a second or two. When the free API instance is waking up
 * it can take up to a minute, and with no word about it the page looks broken —
 * so after a few seconds it says so.
 */
export default function CompareLoading({ city }) {
  const [slow, setSlow] = useState(false)
  useEffect(() => {
    const t = setTimeout(() => setSlow(true), 5000)
    return () => clearTimeout(t)
  }, [])

  return (
    <div className="mt-8 space-y-4" role="status" aria-live="polite">
      <div className="overflow-hidden rounded-[var(--radius-tag)] bg-tag-soft">
        <p className="bg-ink px-4 py-1.5 text-[0.8125rem] font-semibold text-tag sm:px-5">
          משווים מחירים ב{city}…
        </p>
        <div className="flex items-end justify-between gap-6 px-4 pb-4 pt-4 sm:px-5">
          <div className="flex-1 space-y-2">
            <div className="h-5 w-32 animate-pulse rounded bg-tag/60" />
            <div className="h-3.5 w-48 max-w-full animate-pulse rounded bg-tag/40" />
          </div>
          <div className="h-14 w-28 animate-pulse rounded bg-tag/60" />
        </div>
      </div>

      <div className="divide-y divide-line overflow-hidden rounded-[var(--radius-card)] border border-line bg-white" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex items-center gap-3 px-4 py-3.5">
            <div className="h-7 w-7 shrink-0 animate-pulse rounded-full bg-wash" />
            <div className="h-8 w-12 shrink-0 animate-pulse rounded-lg bg-wash" />
            <div className="flex-1 space-y-2">
              <div className="h-3.5 w-24 animate-pulse rounded bg-wash" />
              <div className="h-1.5 w-full animate-pulse rounded-full bg-wash" />
            </div>
            <div className="h-5 w-14 shrink-0 animate-pulse rounded bg-wash" />
          </div>
        ))}
      </div>

      {slow && (
        <p className="text-center text-sm text-ink-soft">
          השרת מתעורר אחרי זמן בלי שימוש. בפעם הראשונה זה לוקח עד דקה, ואחר כך זה מהיר.
        </p>
      )}
    </div>
  )
}
