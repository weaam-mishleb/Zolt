/**
 * Say something to a screen reader without showing or moving anything, for
 * changes a sighted shopper simply sees: a product landing in the basket, a
 * comparison finishing. App renders the element it writes to.
 */
export function announce(text) {
  const el = document.getElementById('announcer')
  if (!el) return
  el.textContent = '' // the same sentence twice must still be read twice
  setTimeout(() => (el.textContent = text), 80)
}
