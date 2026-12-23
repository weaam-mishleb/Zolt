// Loading and driving the Google / Apple sign-in SDKs.
//
// Both client IDs are PUBLIC values — they identify the app, they do not
// authorise anything, and they are embedded in the page by design. What keeps
// them safe is the backend pinning the `aud` claim to the same id (see
// services/oauth.py); a client id on its own mints nothing.
//
// Each provider is enabled purely by its VITE_ var being set. Unset ⇒ the
// button is not offered, which matches the backend answering 501 when its own
// half is unconfigured.
export const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID ?? ''
export const APPLE_CLIENT_ID = import.meta.env.VITE_APPLE_CLIENT_ID ?? ''

const GOOGLE_SRC = 'https://accounts.google.com/gsi/client'
const APPLE_SRC =
  'https://appleid.cdn-apple.com/appleauth/static/jsapi/appleid/1/en_US/appleid.auth.js'

// One promise per URL: the modal mounts and unmounts every time it opens, and
// appending the script again on each open would re-register the SDK.
const loaded = new Map()

function loadScript(src) {
  if (loaded.has(src)) return loaded.get(src)
  const promise = new Promise((resolve, reject) => {
    const el = document.createElement('script')
    el.src = src
    el.async = true
    el.onload = resolve
    el.onerror = () => {
      // Let a later attempt retry rather than caching the failure forever —
      // this fires on a flaky connection as readily as on a blocked domain.
      loaded.delete(src)
      reject(new Error(`failed to load ${src}`))
    }
    document.head.appendChild(el)
  })
  loaded.set(src, promise)
  return promise
}

/**
 * Render Google's own Sign-In button into `container`.
 *
 * Google's button, not ours, and not by choice: the ID-token flow is only
 * exposed through `renderButton` (or the g_id_signin element). A hand-styled
 * button can trigger the OAuth *code* flow, which is a different exchange
 * needing a client secret server-side — not what the backend verifies. So the
 * options below tune Google's button to sit beside ours instead of replacing
 * it: full width, pill shape, matching height.
 *
 * @param {HTMLElement} container
 * @param {Function} onCredential called with the ID token JWT
 */
export async function renderGoogleButton(container, onCredential) {
  if (!GOOGLE_CLIENT_ID) throw new Error('no google client id')
  await loadScript(GOOGLE_SRC)

  window.google.accounts.id.initialize({
    client_id: GOOGLE_CLIENT_ID,
    callback: (response) => response?.credential && onCredential(response.credential),
    // One Tap is a separate, page-level prompt. It would appear over the modal
    // the shopper already opened to sign in, which is one prompt too many.
    cancel_on_tap_outside: true,
  })

  window.google.accounts.id.renderButton(container, {
    theme: 'outline',
    size: 'large',
    shape: 'pill',
    text: 'continue_with',
    logo_alignment: 'center',
    locale: 'he',
    // px, not a CSS length — renderButton rejects '100%'. The modal body is a
    // fixed 320px inside its padding, so this matches without measuring.
    width: 320,
  })
}

/**
 * Fetch Apple's SDK ahead of the click.
 *
 * Safari only lets a popup open straight from a tap. Fetching the script after
 * the tap spends that permission on the download, and the popup is blocked.
 */
export function preloadApple() {
  if (APPLE_CLIENT_ID) loadScript(APPLE_SRC).catch(() => {}) // the click tries again
}

/**
 * Open Apple's popup and resolve with the ID token.
 *
 * Apple, unlike Google, is happy to be driven from our own button.
 *
 * Note `redirectURI`: it is required even in popup mode and must EXACTLY match
 * a Return URL registered on the Services ID, which has to include a path. The
 * popup answers this page directly, so nothing is ever served there. Apple also
 * rejects localhost outright, so this cannot be exercised in local dev — it
 * needs a deployed https origin.
 */
export async function signInWithApple() {
  if (!APPLE_CLIENT_ID) throw new Error('no apple client id')
  await loadScript(APPLE_SRC)

  window.AppleID.auth.init({
    clientId: APPLE_CLIENT_ID,
    scope: 'name email',
    redirectURI: `${window.location.origin}/auth/apple`,
    usePopup: true,
  })

  const res = await window.AppleID.auth.signIn()
  const idToken = res?.authorization?.id_token
  if (!idToken) throw new Error('apple returned no id_token')

  // Apple sends the name ONCE — on the very first authorisation, in `res.user`
  // and never inside the ID token. Every later sign-in omits it, and Apple
  // offers no way to ask again, so dropping it here would leave every Apple
  // account permanently nameless. Captured and passed along, where the backend
  // uses it only when creating the account.
  const name = res?.user?.name
  const displayName = [name?.firstName, name?.lastName].filter(Boolean).join(' ').trim()

  return { idToken, displayName: displayName || null }
}

/** True when the shopper closed Apple's popup, or opened a second one — not an error worth reporting. */
export function isAppleCancellation(err) {
  return ['popup_closed_by_user', 'user_cancelled_authorize', 'user_trigger_new_signin_flow'].includes(
    err?.error,
  )
}

export function isApplePopupBlocked(err) {
  return err?.error === 'popup_blocked_by_browser'
}
