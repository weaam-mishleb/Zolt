import { useEffect } from 'react'

/**
 * Keep the keyboard inside an open window: move focus into it, make the page
 * behind it unreachable, and give focus back when it closes.
 *
 * Not a native `<dialog>`, as AskDialog is: a password manager draws its own
 * menu on the page, and the browser's top layer would cover it.
 *
 * @param {object}  windowRef the window's outermost element
 * @param {object}  panelRef  what receives focus; needs tabIndex={-1}
 * @param {boolean} open
 */
export function useModalFocus(windowRef, panelRef, open) {
  useEffect(() => {
    if (!open) return
    const before = document.activeElement
    const el = windowRef.current
    const behind = [...el.parentElement.children].filter((c) => c !== el && !c.inert)
    behind.forEach((c) => (c.inert = true))
    panelRef.current.focus()
    return () => {
      behind.forEach((c) => (c.inert = false))
      if (before?.isConnected) before.focus()
    }
  }, [windowRef, panelRef, open])
}
