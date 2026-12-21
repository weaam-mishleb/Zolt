/**
 * A branch's name as a shopper would say it.
 *
 * Chains publish internal names: "סופר ספיר אריאל ב** ת.", "אריאל א' - סופר
 * ספיר* ת.", "וולט מרקט | פלורנטין". Two branches of one chain in a city then
 * read like a duplicate. This drops what the chain row already says (its own
 * name), the internal markers (asterisks, a trailing "ת." or "ס.מ"), stray
 * separators, and marks a lone branch letter with a geresh: "אריאל ב'".
 */
export function storeLabel(s) {
  const raw = (s.store_name || '').trim()
  let name = raw

  const chain = (s.chain_name || '').trim()
  if (chain) {
    // The full chain name, then its first two words ("סופר ספיר" of a longer
    // legal name) — whichever the branch name repeats.
    const firstTwo = chain.split(/\s+/).slice(0, 2).join(' ')
    for (const c of [chain, firstTwo]) {
      if (c.length > 2) name = name.split(c).join(' ')
    }
  }

  name = name
    .replace(/\*/g, ' ')
    .replace(/_/g, '"') // "י_ם" is how one feed writes י"ם
    .replace(/\s+(ת|ס\.?\s?מ)\.?\s*$/u, '') // internal store-type suffix
    .replace(/\s{2,}/g, ' ')
    .replace(/^[\s\-–|,.]+|[\s\-–|,]+$/gu, '')
    .replace(/(\s)([א-ת])$/u, "$1$2'") // "אריאל ב" → "אריאל ב'"
    .trim()

  return name || s.city || raw || `סניף ${s.store_id}`
}
