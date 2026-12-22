import { useCallback, useEffect, useState } from 'react'

/**
 * The few pages the app has, read from the address bar so each one can be
 * bookmarked and shared ("my branch" especially), and Back works.
 *
 *   /                 home: search, basket, compare across a city
 *   /chains           every chain
 *   /chains/:chainId  one chain: pick a city, then a branch
 *   /store/:storeId   one branch: search what it sells, price the basket there
 *   /privacy, /terms, /accessibility
 */
export function parseRoute(pathname) {
  const path = pathname.replace(/\/+$/, '') || '/'
  let m
  if (path === '/chains') return { name: 'chains' }
  if ((m = path.match(/^\/chains\/([^/]+)$/))) return { name: 'chain', chainId: decodeURIComponent(m[1]) }
  if ((m = path.match(/^\/store\/(\d+)$/))) return { name: 'store', storeId: Number(m[1]) }
  if ((m = path.match(/^\/(privacy|terms|accessibility)$/))) return { name: 'legal', page: m[1] }
  return { name: 'home' }
}

export function useRoute() {
  const [route, setRoute] = useState(() => parseRoute(window.location.pathname))

  useEffect(() => {
    const onPop = () => setRoute(parseRoute(window.location.pathname))
    window.addEventListener('popstate', onPop)
    return () => window.removeEventListener('popstate', onPop)
  }, [])

  const navigate = useCallback((to) => {
    if (to !== window.location.pathname) window.history.pushState(null, '', to)
    setRoute(parseRoute(to))
    window.scrollTo({ top: 0 })
  }, [])

  return [route, navigate]
}
