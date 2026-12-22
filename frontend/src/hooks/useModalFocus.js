import { useEffect } from 'react'

/**
 * Keep the keyboard inside an open window: move focus into it, make the page
 * behind it unreachable, and give focus back when it closes.
 *
 * Not a native `<dialog>`, as AskDialog is: a password manager draws its own
 * menu on the page, and the browser's top layer would cover it.
 *
 * Anything marked `data-live` (messages, announcements) stays reachable.
 *
 * @param {object}  windowRef the window's outermost element
 * @param {object}  panelRef  what receives focus; needs tabIndex={-1}
 * @param {boolean} open
 */
export function useModalFocus(windowRef, panelRef, open) {
  useEffect(() => {
    if (!open) return
    const before = document.activeElement
    // The window may sit deep in the page, so everything beside each of its
    // ancestors is behind it too.
    const behind = []
    for (let el = windowRef.current; el.id !== 'root'; el = el.parentElement) {
      for (const other of el.parentElement.children) {
        if (other !== el && !other.inert && !other.matches('[data-live]')) behind.push(other)
      }
    }
    behind.forEach((el) => (el.inert = true))
    panelRef.current.focus()
    return () => {
      behind.forEach((el) => (el.inert = false))
      // In Safari this can be all of <main>, which would scroll to its top.
      if (before?.isConnected) before.focus({ preventScroll: true })
    }
  }, [windowRef, panelRef, open])
}
