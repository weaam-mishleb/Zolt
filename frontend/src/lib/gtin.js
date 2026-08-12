// GTIN (barcode) validation and lookup normalisation.
//
// The scanner hands us whatever the camera decoded. Two things have to happen
// before that string is worth a network round-trip:
//
//   1. Verify the check digit. A partially-read barcode decodes into a
//      plausible-looking number surprisingly often, and every one of those
//      would otherwise become a request that comes back empty and a toast that
//      says "not found" — which reads to the shopper as "you don't stock this"
//      rather than "hold the phone steadier".
//   2. Reconcile UPC-A against GTIN-13. Measured on the live catalogue: 233
//      stocked products are stored as 13 digits with a leading zero, which is
//      how a 12-digit UPC-A is written as a GTIN. A scanner reports those as 12
//      digits, and `/products/search` matches on a PREFIX, so the 12-digit form
//      finds nothing at all for 113 of the 200 sampled. Trying both spellings
//      closes that gap.

/** Lengths that carry a mod-10 check digit: EAN-8, UPC-A, EAN-13, GTIN-14. */
const GTIN_LENGTHS = [8, 12, 13, 14]

/**
 * True when `code` is all digits, a GTIN length, and its check digit agrees.
 *
 * The weights run 3,1,3,1… leftwards starting from the digit next to the check
 * digit, which is the one definition that holds for all four lengths — writing
 * it left-to-right needs a different starting weight per length and is where
 * hand-rolled versions of this usually go wrong.
 */
export function isValidGtin(code) {
  if (typeof code !== 'string' || !/^\d+$/.test(code)) return false
  if (!GTIN_LENGTHS.includes(code.length)) return false

  const digits = [...code].map(Number)
  const check = digits.pop()
  let sum = 0
  for (let i = digits.length - 1, weight = 3; i >= 0; i--, weight = weight === 3 ? 1 : 3) {
    sum += digits[i] * weight
  }
  return (10 - (sum % 10)) % 10 === check
}

/**
 * The spellings of `code` worth looking up, most-likely first.
 *
 * A UPC-A and its zero-padded GTIN-13 are the same product; which one we hold
 * depends on the chain that supplied the row, so we ask for both rather than
 * guessing. Order matters — the caller stops at the first hit.
 */
export function gtinCandidates(code) {
  const seen = new Set()
  const out = []
  const push = (c) => {
    if (c && !seen.has(c)) {
      seen.add(c)
      out.push(c)
    }
  }

  push(code)
  if (code.length === 12) push(`0${code}`) // UPC-A written as GTIN-13
  if (code.length === 13 && code.startsWith('0')) push(code.slice(1)) // ...and back
  if (code.length === 14 && code.startsWith('0')) push(code.slice(1)) // GTIN-14 carton

  return out
}
