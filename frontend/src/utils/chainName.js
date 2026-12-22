// The name a shopper uses for a chain. The feeds carry the registered company
// name ("רמי לוי שיווק השקמה", "נתיב החסד- סופר חסד בע"מ"), which is fine on a
// receipt and noisy in a list of logos.
const BY_ID = {
  '7290058140886': 'רמי לוי',
  '7290058160839': 'נתיב החסד',
  '7290644700005': 'פז יילו',
  '7290803800003': 'יוחננוף',
  '7290639000004': 'סטופ מרקט',
}

export function chainName(chainId, name) {
  if (BY_ID[chainId]) return BY_ID[chainId]
  return (name || '').replace(/\s*בע["״]מ\s*$/u, '').trim()
}
