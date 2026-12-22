import { useEffect } from 'react'

/** The tab's name. Pass null while the page does not know it yet. */
export function usePageTitle(title) {
  useEffect(() => {
    if (title) document.title = title.includes('Zolt') ? title : `${title} · Zolt`
  }, [title])
}
