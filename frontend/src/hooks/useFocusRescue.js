import { useEffect, useRef } from 'react'

/**
 * When a change removes the very button that was pressed (a deleted basket
 * line, a list replaced by the next step), the browser drops the keyboard back
 * to the top of the page. This puts it on `ref` instead, and only then.
 *
 * @param {object} ref needs tabIndex={-1}
 * @param {*}      dep what changed
 */
export function useFocusRescue(ref, dep) {
  const seen = useRef(dep)
  useEffect(() => {
    if (seen.current === dep) return
    seen.current = dep
    if (document.activeElement === document.body) ref.current?.focus({ preventScroll: true })
  }, [ref, dep])
}
