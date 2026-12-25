// Thin API client for the Zolt backend.
const BASE = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

// Whether the database is closed (its monthly quota ran out). Trying again does
// not help then, so the page says so instead of showing empty placeholders.
// It stays set until the page is reloaded.
let dataClosed = false
const closedListeners = new Set()

function reportClosed() {
  if (dataClosed) return
  dataClosed = true
  closedListeners.forEach((notify) => notify())
}

export const dataStatus = {
  subscribe(notify) {
    closedListeners.add(notify)
    return () => closedListeners.delete(notify)
  },
  isClosed: () => dataClosed,
}

async function http(path, options) {
  const res = await fetch(`${BASE}${path}`, {
    // `...options` FIRST, then headers. The other order looks equivalent and is
    // not: options carries its own `headers` key, so spreading it last replaced
    // this object wholesale and dropped Content-Type. Every authenticated call
    // was affected, and none of them showed it — the admin routes send either
    // no body or no custom headers, so the first request with both (saving a
    // cart) was the one that arrived as a string and came back 422.
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options?.headers || {}) },
  })
  if (!res.ok) {
    const err = new Error(`HTTP ${res.status}`)
    err.status = res.status
    // The auth and cart endpoints answer with a Hebrew `detail` written for
    // the shopper ("כתובת האימייל כבר רשומה"). Carry it so a form can show
    // that instead of inventing its own guess at what went wrong. Pydantic
    // sends `detail` as a list of field errors, so pull the first message.
    const body = await res.json().catch(() => null)
    err.detail = (Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail) ?? null
    err.closed = body?.code === 'database_closed'
    if (err.closed) reportClosed()
    throw err
  }
  // 204 No Content has no body, and res.json() on one throws.
  return res.status === 204 ? null : res.json()
}

const auth = (token, options = {}) => ({
  ...options,
  headers: { Authorization: `Bearer ${token}`, ...(options.headers || {}) },
})

// ── Public ───────────────────────────────────────────────
export function searchProducts(q, limit = 8) {
  const params = new URLSearchParams({ q, limit: String(limit) })
  return http(`/products/search?${params.toString()}`)
}

/**
 * Resolve a scanned barcode to a product, or null.
 *
 * Reuses `/products/search`, which already routes an all-digit query through
 * the UNIQUE(barcode) index and — importantly — only returns products stocked
 * by at least one branch. A dedicated endpoint would have to re-derive both.
 *
 * Two wrinkles it has to paper over, both measured on the live catalogue:
 *
 *   · The search matches on a PREFIX, so a scan can in principle return a
 *     longer internal code that happens to start with the same digits. Rare
 *     (1 of 400 sampled 8-digit codes) but free to rule out, so an exact
 *     barcode match is preferred over the first row when both are present.
 *   · UPC-A and its zero-padded GTIN-13 are the same product stored two ways;
 *     `gtinCandidates` yields both spellings and we take the first that hits.
 */
export async function lookupBarcode(code, candidates) {
  for (const candidate of candidates) {
    let results
    try {
      results = await searchProducts(candidate, 5)
    } catch (err) {
      if (err.status === 422) continue // below the endpoint's min length
      throw err
    }
    if (!results?.length) continue
    return results.find((p) => p.barcode === candidate) ?? results[0]
  }
  return null
}

// The API runs on Render's free plan, which puts the instance to sleep after
// 15 idle minutes; the first request then waits 30–60 s for it to boot, and
// while it does Render's edge can answer 502/503/504 — or the fetch fails
// outright, which a browser reports as a CORS error because the edge reply
// carries no CORS headers. The page loads cities and the home-page shelves
// exactly once, so one such failure used to leave both empty until a manual
// reload. These reads are idempotent, so retry them through the wake-up.
const WAKE_DELAYS_MS = [2000, 4000, 8000, 15000, 15000, 15000, 15000, 15000]

async function httpWakeful(path) {
  for (let attempt = 0; ; attempt++) {
    try {
      return await http(path)
    } catch (err) {
      // No status = network-level failure (sleeping instance); 502–504 = edge
      // still waiting on it. Anything else is a real answer — don't mask it.
      const waking = !err.closed && (err.status === undefined || [502, 503, 504].includes(err.status))
      if (!waking || attempt >= WAKE_DELAYS_MS.length) throw err
      await new Promise((r) => setTimeout(r, WAKE_DELAYS_MS[attempt]))
    }
  }
}

export function getDiscovery(perCategory = 12) {
  return httpWakeful(`/discovery?per_category=${perCategory}`)
}

export function getCategory(slug, limit = 50) {
  return httpWakeful(`/discovery/${encodeURIComponent(slug)}?limit=${limit}`)
}

// Ten everyday products and what they cost in the cheapest and dearest branch.
export function getExample() {
  return httpWakeful('/discovery/example')
}

/** { product id: lowest price in the country }, for up to 100 products. */
export function getPrices(ids) {
  return httpWakeful(`/products/prices?ids=${ids.join(',')}`)
}

// A product's other flavors and sizes, and similar products. With a city, each
// carries its cheapest price there.
export function getFamily(productId, city) {
  return httpWakeful(`/products/${productId}/family${city ? `?city=${encodeURIComponent(city)}` : ''}`)
}

export function getCities() {
  return httpWakeful('/stores/cities')
}

// `exactOnly`: only the very same barcode counts as the product.
export function compareBasket(city, items, exactOnly = false) {
  return http('/basket/compare', {
    method: 'POST',
    body: JSON.stringify({ city, items, exact_only: exactOnly }),
  })
}

// For each basket line, an equivalent product that is clearly cheaper per unit
// in this city (POST /basket/substitutes). Best-effort: callers treat any
// failure, including an API that does not have the route yet, as "none".
// With `storeId` the backend prices both products at that branch and only offers
// what it sells, so a swap never costs the basket its cheapest complete store.
export function getSubstitutes(city, items, storeId = null) {
  const body = storeId ? { city, items, store_id: storeId } : { city, items }
  return http('/basket/substitutes', { method: 'POST', body: JSON.stringify(body) })
}

export function basketSummary(items) {
  return http('/basket/summary', { method: 'POST', body: JSON.stringify({ items }) })
}

// ── Shopper accounts (JWT) ───────────────────────────────
// Mounted at /auth and /carts, not /api/*: every route in this backend sits at
// its bare name and BASE carries no prefix.
export function registerUser(email, password, displayName) {
  return http('/auth/register', {
    method: 'POST',
    body: JSON.stringify({ email, password, display_name: displayName || null }),
  })
}

export function loginUser(email, password) {
  return http('/auth/login', { method: 'POST', body: JSON.stringify({ email, password }) })
}

/**
 * Exchange a Google/Apple ID token for ours. 501 until the provider is configured.
 *
 * `displayName` is only ever set for Apple, which reveals the name once, on the
 * first authorisation and outside the signed token. The server uses it when
 * creating the account and ignores it otherwise.
 */
export function oauthLogin(provider, idToken, displayName = null) {
  return http(`/auth/oauth/${provider}`, {
    method: 'POST',
    body: JSON.stringify({ id_token: idToken, display_name: displayName }),
  })
}

export function getMe(token) {
  return http('/auth/me', auth(token))
}

/** Permanent: removes the account and its saved carts. */
export function deleteAccount(token) {
  return http('/auth/me', auth(token, { method: 'DELETE' }))
}

// ── Saved carts (JWT) ────────────────────────────────────
export function listCarts(token) {
  return http('/carts', auth(token))
}

export function saveCart(token, cartName, items) {
  return http(
    '/carts',
    auth(token, { method: 'POST', body: JSON.stringify({ cart_name: cartName, items }) }),
  )
}

/** Returns the cart with its products hydrated, ready to drop into the basket. */
export function loadCart(token, cartId) {
  return http(`/carts/${cartId}`, auth(token))
}

export function deleteCart(token, cartId) {
  return http(`/carts/${cartId}`, auth(token, { method: 'DELETE' }))
}

// ── Admin (JWT) ──────────────────────────────────────────
export function adminLogin(username, password) {
  return http('/admin/login', { method: 'POST', body: JSON.stringify({ username, password }) })
}

export function getSchedulerStatus(token) {
  return http('/admin/scheduler', auth(token))
}

export function runEtl(token, full = false) {
  return http(`/admin/etl/run?full=${full}`, auth(token, { method: 'POST' }))
}

export function getEtlStatus(token) {
  return http('/admin/etl/status', auth(token))
}

export function getEtlJobs(token, limit = 5) {
  return http(`/admin/etl/jobs?limit=${limit}`, auth(token))
}

// ── Browse by chain ──────────────────────────────────────
export function getChains() {
  return httpWakeful('/stores/chains')
}

export function getChainBranches(chainId) {
  return httpWakeful(`/stores/chains/${encodeURIComponent(chainId)}/branches`)
}

export function getStore(storeId) {
  return httpWakeful(`/stores/${storeId}`)
}

/** What one branch sells, with its prices. */
export function searchStoreProducts(storeId, q, limit = 12) {
  const params = new URLSearchParams({ q, limit: String(limit) })
  return http(`/stores/${storeId}/products?${params.toString()}`)
}

/** The basket priced at one branch: same matching and promotions as compare. */
export function basketAtStore(storeId, items, exactOnly = false) {
  return http('/basket/store', {
    method: 'POST',
    body: JSON.stringify({ store_id: storeId, items, exact_only: exactOnly }),
  })
}
