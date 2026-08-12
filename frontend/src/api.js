// Thin API client for the Zolt backend.
const BASE = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000'

async function http(path, options) {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...(options?.headers || {}) },
    ...options,
  })
  if (!res.ok) {
    const err = new Error(`HTTP ${res.status}`)
    err.status = res.status
    throw err
  }
  return res.json()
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

export function getDiscovery(perCategory = 12) {
  return http(`/discovery?per_category=${perCategory}`)
}

export function getCategory(slug, limit = 50) {
  return http(`/discovery/${encodeURIComponent(slug)}?limit=${limit}`)
}

export function getCities() {
  return http('/stores/cities')
}

export function compareBasket(city, items) {
  return http('/basket/compare', { method: 'POST', body: JSON.stringify({ city, items }) })
}

export function basketSummary(items) {
  return http('/basket/summary', { method: 'POST', body: JSON.stringify({ items }) })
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
