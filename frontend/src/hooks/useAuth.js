import { useCallback, useEffect, useState } from 'react'
import { getMe, loginUser, oauthLogin, registerUser } from '../api'

// localStorage, not the sessionStorage the admin page uses. The admin signs in
// to do one job and closing the tab ending that session is a feature; a shopper
// saves "קניות לשבת" in order to find it next week, and being logged out
// between visits would defeat the feature it exists to serve.
//
// The tradeoff is that any XSS on the page can read the token. That is already
// true of the admin's sessionStorage, and the alternative — an httpOnly cookie —
// needs same-site cookies between a Vercel frontend and a Render API, i.e. CORS
// credentials and CSRF protection. Worth doing, too big to smuggle in here.
const TOKEN_KEY = 'zolt.auth.token'

/**
 * Shopper session: the token, who it belongs to, and how to get or drop one.
 *
 * `user` is null both while unauthenticated and during the initial /auth/me,
 * so `loading` is what callers must gate on before rendering "sign in".
 */
export function useAuth() {
  const [token, setToken] = useState(() => localStorage.getItem(TOKEN_KEY) || '')
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(Boolean(token))

  const signOut = useCallback(() => {
    localStorage.removeItem(TOKEN_KEY)
    setToken('')
    setUser(null)
  }, [])

  // Resolve the stored token to a user on mount, and whenever it changes.
  useEffect(() => {
    if (!token) {
      setUser(null)
      setLoading(false)
      return
    }
    let active = true
    setLoading(true)
    getMe(token)
      .then((u) => active && setUser(u))
      .catch((err) => {
        if (!active) return
        // 401/403 means the token expired or was signed with a secret the
        // server no longer uses. Anything else is the network or a cold
        // Render instance, and dropping a good token over that would sign
        // people out every time the API takes a moment to wake up.
        if (err.status === 401 || err.status === 403) signOut()
      })
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [token, signOut])

  const accept = useCallback((res) => {
    localStorage.setItem(TOKEN_KEY, res.access_token)
    setToken(res.access_token)
    return res
  }, [])

  const signIn = useCallback(
    (email, password) => loginUser(email, password).then(accept),
    [accept],
  )

  const signUp = useCallback(
    (email, password, displayName) => registerUser(email, password, displayName).then(accept),
    [accept],
  )

  const signInWithProvider = useCallback(
    (provider, idToken, displayName) =>
      oauthLogin(provider, idToken, displayName).then(accept),
    [accept],
  )

  return { token, user, loading, signIn, signUp, signInWithProvider, signOut }
}
