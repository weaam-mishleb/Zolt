/**
 * The cities that contain what was typed, best match first: the name starts
 * with it, then a later word does, then anywhere. "ח" should offer חדרה and
 * חיפה before אום אל-פחם. Within each group the given order is kept.
 */
export function matchCities(cities, typed) {
  const term = typed.trim()
  if (!term) return cities
  const rank = (c) => (c.startsWith(term) ? 0 : c.split(/[\s\-(]+/).some((w) => w.startsWith(term)) ? 1 : 2)
  return cities.filter((c) => c.includes(term)).sort((a, b) => rank(a) - rank(b))
}
