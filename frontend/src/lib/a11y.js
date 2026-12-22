// The shopper's display settings (accessibility menu). Kept on this device and
// applied as marks on <html>, which index.css reads, so no component has to
// know about them.
const KEY = 'zolt.a11y'

export const TEXT_SIZES = [100, 115, 130, 150]
export const OPTIONS = ['contrast', 'links', 'font', 'spacing', 'still']
export const DEFAULTS = { size: 100, on: [] }

export function readSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY))
    return {
      size: TEXT_SIZES.includes(saved?.size) ? saved.size : 100,
      on: OPTIONS.filter((o) => saved?.on?.includes(o)),
    }
  } catch {
    return DEFAULTS
  }
}

export function applySettings({ size, on }) {
  const root = document.documentElement
  // Every size in the app is in rem, so this one number scales all of it.
  root.style.fontSize = size === 100 ? '' : `${size}%`
  root.dataset.a11y = on.join(' ')
}

export function saveSettings(settings) {
  localStorage.setItem(KEY, JSON.stringify(settings))
  applySettings(settings)
}

/** Scrolling that glides, unless the shopper asked for no motion here or in their system. */
export function scrollBehavior() {
  const still =
    document.documentElement.dataset.a11y?.includes('still') ||
    window.matchMedia('(prefers-reduced-motion: reduce)').matches
  return still ? 'auto' : 'smooth'
}
