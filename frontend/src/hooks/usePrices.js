import { useEffect, useState } from 'react'
import { getPrices } from '../api'

const BATCH = 100 // the most the server answers in one request
const known = new Map() // product id → lowest price in the country, or null

/**
 * The lowest price in the country for each product, by id.
 *
 * Asked for after the products are on the screen, so nothing waits for it:
 * `undefined` is "still asking", `null` is "no price". A failed request shows
 * no prices and is asked again the next time the products appear.
 */
export function usePrices(products) {
  const ids = (products ?? []).map((p) => p.id)
  const key = ids.join(',')
  const [failed, setFailed] = useState(false)
  const [, refresh] = useState(0)

  useEffect(() => {
    const missing = [...new Set(key ? key.split(',').map(Number) : [])].filter((id) => !known.has(id))
    if (!missing.length) return
    let active = true
    setFailed(false)
    const batches = []
    for (let i = 0; i < missing.length; i += BATCH) batches.push(missing.slice(i, i + BATCH))
    Promise.all(
      batches.map((batch) =>
        getPrices(batch).then((found) => batch.forEach((id) => known.set(id, found[id] ?? null))),
      ),
    )
      .catch(() => active && setFailed(true))
      .finally(() => active && refresh((n) => n + 1))
    return () => {
      active = false
    }
  }, [key])

  return Object.fromEntries(ids.map((id) => [id, known.has(id) ? known.get(id) : failed ? null : undefined]))
}
