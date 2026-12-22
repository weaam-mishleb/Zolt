// What the shopper answered about cookies. 'all' or 'necessary'; null until
// they answer, which counts as "no".
//
// The one thing this decides is Google's sign-in script: it is the only part of
// the site that sets a cookie (`g_state`). Anything new that sets one has to be
// gated on 'all' too, and listed on the privacy page.
const KEY = 'zolt.cookies'

export function readConsent() {
  const saved = localStorage.getItem(KEY)
  return saved === 'all' || saved === 'necessary' ? saved : null
}

export function saveConsent(choice) {
  localStorage.setItem(KEY, choice)
  if (choice === 'necessary') document.cookie = 'g_state=; path=/; max-age=0'
}
