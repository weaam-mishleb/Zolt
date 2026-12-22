import { Store } from 'lucide-react'
import AccessibilityMenu from './AccessibilityMenu.jsx'
import ProfileMenu from './ProfileMenu.jsx'

export default function Header({ navigate, onHome, route, auth, onSignInClick, onDeleteAccount, onLoadCart, ask, cartsReloadKey }) {
  const go = (to) => (e) => {
    if (!navigate) return
    e.preventDefault()
    navigate(to)
  }
  return (
    <header className="sticky top-0 z-30 border-b border-line bg-page/90 backdrop-blur-md">
      {/* Wraps when the text is enlarged on a phone. */}
      <div className="relative mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-x-4 px-4 py-2">
        <a
          href="/"
          onClick={(e) => {
            e.preventDefault()
            onHome()
          }}
          className="flex items-baseline gap-3"
          aria-label="Zolt, לדף הבית"
        >
          <span className="font-display text-[2.5rem] font-bold leading-none tracking-tight text-ink">Zolt</span>
          <span className="hidden text-[0.8125rem] text-mute sm:inline">כל רשתות השיווק, סניף מול סניף</span>
        </a>
        {/* The three chain pills are gone. They were hardcoded when the
            database held exactly those three; naming any subset now understates
            the coverage and goes stale the moment a chain is added. */}
        <div className="flex items-center gap-2 sm:gap-3">
          <a
            href="/chains"
            onClick={go('/chains')}
            aria-current={route === 'chains' || route === 'chain' || route === 'store' ? 'page' : undefined}
            className="flex items-center gap-1.5 rounded-full px-3 py-2 text-sm font-semibold text-ink transition-colors hover:bg-wash aria-[current=page]:bg-wash"
          >
            <Store size={17} aria-hidden="true" />
            רשתות
          </a>
          <AccessibilityMenu navigate={navigate} />
          {/* Hidden entirely while the stored token is being resolved, rather
              than showing "התחברות" and swapping it for an avatar a moment
              later — a sign-in button that appears for a returning user and
              then vanishes reads as having been logged out. */}
          {auth && !auth.loading && (
            <ProfileMenu
              user={auth.user}
              token={auth.token}
              onSignInClick={onSignInClick}
              onSignOut={auth.signOut}
              onDeleteAccount={onDeleteAccount}
              onLoadCart={onLoadCart}
              ask={ask}
              reloadKey={cartsReloadKey}
            />
          )}
        </div>
      </div>
    </header>
  )
}
