import { useEffect, useRef, useState } from 'react'
import { Loader2, Lock, Mail, User, X } from 'lucide-react'
import {
  APPLE_CLIENT_ID,
  GOOGLE_CLIENT_ID,
  isAppleCancellation,
  isApplePopupBlocked,
  preloadApple,
  renderGoogleButton,
  signInWithApple,
} from '../lib/oauthProviders'
import { useModalFocus } from '../hooks/useModalFocus'

// Google and Apple ship exact brand marks with usage rules, and lucide has no
// licensed copy of either. These are the official glyph paths, inlined so the
// buttons look like the ones people already recognise — a generic circle would
// read as a phishing page rather than a sign-in.
function GoogleMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-[18px] w-[18px]" aria-hidden="true">
      <path fill="#4285F4" d="M23.5 12.27c0-.79-.07-1.54-.2-2.27H12v4.51h6.47a5.53 5.53 0 0 1-2.4 3.63v3h3.87c2.26-2.09 3.56-5.17 3.56-8.87Z" />
      <path fill="#34A853" d="M12 24c3.24 0 5.96-1.08 7.94-2.91l-3.87-3c-1.08.72-2.45 1.15-4.07 1.15-3.13 0-5.78-2.11-6.73-4.96H1.29v3.09A12 12 0 0 0 12 24Z" />
      <path fill="#FBBC05" d="M5.27 14.28a7.2 7.2 0 0 1 0-4.56V6.63H1.29a12 12 0 0 0 0 10.74l3.98-3.09Z" />
      <path fill="#EA4335" d="M12 4.75c1.77 0 3.35.61 4.6 1.8l3.43-3.43C17.96 1.19 15.24 0 12 0A12 12 0 0 0 1.29 6.63l3.98 3.09C6.22 6.86 8.87 4.75 12 4.75Z" />
    </svg>
  )
}

function AppleMark() {
  return (
    <svg viewBox="0 0 24 24" className="h-[19px] w-[19px]" fill="currentColor" aria-hidden="true">
      <path d="M17.05 12.66c-.03-2.62 2.14-3.88 2.24-3.94-1.22-1.79-3.12-2.03-3.8-2.06-1.61-.16-3.15.95-3.97.95-.82 0-2.08-.93-3.42-.9-1.76.03-3.38 1.02-4.29 2.6-1.83 3.17-.47 7.86 1.31 10.43.87 1.26 1.91 2.67 3.28 2.62 1.32-.05 1.81-.85 3.4-.85 1.59 0 2.03.85 3.42.82 1.41-.02 2.31-1.28 3.17-2.55.99-1.46 1.4-2.88 1.43-2.95-.03-.01-2.74-1.05-2.77-4.17ZM14.47 4.5c.72-.88 1.21-2.1 1.08-3.32-1.04.04-2.3.69-3.05 1.57-.67.77-1.26 2.01-1.1 3.2 1.16.09 2.35-.59 3.07-1.45Z" />
    </svg>
  )
}

/**
 * A provider button.
 *
 * `missing` is the unconfigured state: shown, greyed, with a reason. Hiding it
 * would be tidier but leaves no clue why an advertised sign-in method is
 * missing — and the backend answers 501 for the same reason, so the two halves
 * agree.
 */
function ProviderButton({ children, mark, dark = false, missing = false, onClick }) {
  return (
    <button
      type="button"
      disabled={missing}
      onClick={onClick}
      className={`flex w-full items-center justify-center gap-2.5 rounded-full border py-3 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
        dark
          ? 'border-black bg-black text-white' // Apple allows its button in black or white only
          : 'border-line bg-white text-ink hover:enabled:bg-wash'
      }`}
    >
      {mark}
      {children}
      {missing && <span className="font-normal">(עדיין לא זמין)</span>}
    </button>
  )
}

/**
 * Google's own button, rendered by their SDK into this slot.
 *
 * We do not get to style it — the ID-token flow is only reachable through
 * `renderButton`. The fallback below keeps the layout honest when the script
 * is blocked (an ad blocker, an offline dev machine) instead of leaving a
 * silent empty gap where a sign-in button was promised.
 */
function GoogleButton({ onCredential, onError }) {
  const slotRef = useRef(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    if (!GOOGLE_CLIENT_ID || !slotRef.current) return
    let active = true
    renderGoogleButton(slotRef.current, (credential) => {
      if (active) onCredential(credential)
    }).catch(() => active && setFailed(true))
    return () => {
      active = false
    }
    // Mount-only: re-running would append a second button into the slot.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  if (!GOOGLE_CLIENT_ID || failed) {
    return (
      <ProviderButton mark={<GoogleMark />} missing>
        המשך עם Google
      </ProviderButton>
    )
  }
  // min-h reserves the row so the sheet does not jump when the SDK paints.
  return <div ref={slotRef} className="flex min-h-[44px] justify-center [color-scheme:light]" />
}

function Field({ icon: Icon, label, ...props }) {
  return (
    <label className="block">
      <span className="mb-1 block px-1 text-sm font-medium text-ink-soft">{label}</span>
      <span className="relative block">
        <span className="pointer-events-none absolute inset-y-0 right-3.5 flex items-center text-mute">
          <Icon size={17} aria-hidden="true" />
        </span>
        <input
          {...props}
          className="w-full rounded-[12px] border border-line bg-white py-3 pr-11 pl-4 text-ink outline-none transition focus:border-ink focus:ring-4 focus:ring-ink/10"
        />
      </span>
    </label>
  )
}

/** Opens beside the form, so reading it does not lose what was typed. */
function LegalLink({ href, children }) {
  return (
    <a href={href} target="_blank" rel="noopener" className="font-medium text-ink underline underline-offset-2">
      {children}
    </a>
  )
}

/**
 * Sign in / sign up.
 *
 * @param {object}   props
 * @param {boolean}  props.open
 * @param {Function} props.onClose
 * @param {Function} props.onSignIn `(email, password) => Promise`
 * @param {Function} props.onSignUp `(email, password, displayName) => Promise`
 * @param {Function} props.onProviderSignIn `(provider, idToken) => Promise`
 * @param {boolean}  props.cookiesAllowed Google's button sets a cookie, so it loads only when true
 * @param {Function} props.onAllowCookies
 */
export default function AuthModal({
  open,
  onClose,
  onSignIn,
  onSignUp,
  onProviderSignIn,
  cookiesAllowed,
  onAllowCookies,
}) {
  const [mode, setMode] = useState('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const isSignUp = mode === 'signup'

  const windowRef = useRef(null)
  const panelRef = useRef(null)
  useModalFocus(windowRef, panelRef, open)

  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

  useEffect(() => {
    if (open) preloadApple()
  }, [open])

  // Clear the password (and any error) when the sheet closes, so reopening
  // never shows the previous attempt still sitting in the field.
  useEffect(() => {
    if (!open) {
      setPassword('')
      setError('')
      setBusy(false)
    }
  }, [open])

  if (!open) return null

  /** Exchange a provider ID token for our own session. */
  async function handleProvider(provider, idToken, providerName = null) {
    setBusy(true)
    setError('')
    try {
      await onProviderSignIn(provider, idToken, providerName)
      onClose()
    } catch (err) {
      // 501 is the backend saying the provider is unconfigured on ITS side —
      // possible when the frontend has a client id and the API does not, and
      // the generic message would send someone hunting for a wrong password.
      setError(
        err.status === 501
          ? `התחברות עם ${provider} עדיין לא מופעלת בשרת`
          : err.detail || 'ההתחברות נכשלה. נסו שוב.',
      )
      setBusy(false)
    }
  }

  async function handleApple() {
    setError('')
    try {
      const { idToken, displayName } = await signInWithApple()
      await handleProvider('apple', idToken, displayName)
    } catch (err) {
      // Closing the popup is a decision, not a failure.
      if (isAppleCancellation(err)) return
      setError(
        isApplePopupBlocked(err)
          ? 'הדפדפן חסם את החלון של Apple. אשרו חלונות קופצים לאתר ונסו שוב.'
          : 'ההתחברות עם Apple נכשלה. נסו שוב.',
      )
    }
  }

  async function submit(e) {
    e.preventDefault()
    if (busy) return
    setBusy(true)
    setError('')
    try {
      if (isSignUp) await onSignUp(email, password, displayName)
      else await onSignIn(email, password)
      onClose()
    } catch (err) {
      // The API writes these for the shopper — "אימייל או סיסמה שגויים",
      // "כתובת האימייל כבר רשומה". Prefer them over anything invented here.
      setError(err.detail || 'משהו השתבש. נסו שוב.')
      setBusy(false)
    }
  }

  return (
    <div ref={windowRef} className="fixed inset-0 z-[65] flex items-end justify-center sm:items-center">
      <button
        aria-label="סגירה"
        tabIndex={-1} // the X inside does the same
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-ink/60 backdrop-blur-sm"
      />

      <div
        ref={panelRef}
        tabIndex={-1}
        role="dialog"
        aria-modal="true"
        aria-label={isSignUp ? 'הרשמה' : 'התחברות'}
        className="animate-in relative max-h-dvh w-full max-w-sm overflow-y-auto rounded-t-3xl bg-white pb-[env(safe-area-inset-bottom)] shadow-2xl outline-none sm:rounded-[18px]"
      >
        <div className="flex justify-center pt-2.5 sm:hidden">
          <span className="h-1.5 w-10 rounded-full bg-line" />
        </div>

        <button
          onClick={onClose}
          aria-label="סגירה"
          className="absolute left-3 top-3 rounded-xl p-2 text-mute transition hover:bg-line hover:text-ink-soft"
        >
          <X size={19} />
        </button>

        <div className="px-6 pb-6 pt-5">
          <h2 className="text-xl font-black tracking-tight text-ink">
            {isSignUp ? 'יצירת חשבון' : 'התחברות'}
          </h2>
          <p className="mt-1 text-sm text-ink-soft">
            {isSignUp ? 'כדי לשמור סלים ולחזור אליהם בכל מכשיר.' : 'שמחים שחזרתם.'}
          </p>

          <div className="mt-5 space-y-2.5">
            {cookiesAllowed || !GOOGLE_CLIENT_ID ? (
              <GoogleButton onCredential={(t) => handleProvider('google', t)} />
            ) : (
              <div>
                <ProviderButton mark={<GoogleMark />} onClick={onAllowCookies}>
                  אישור עוגיות של Google
                </ProviderButton>
                <p className="mt-1 text-center text-xs text-mute">נדרש כדי להיכנס עם Google</p>
              </div>
            )}
            <ProviderButton
              mark={<AppleMark />}
              dark
              missing={!APPLE_CLIENT_ID}
              onClick={() => !busy && handleApple()}
            >
              המשך עם Apple
            </ProviderButton>
          </div>

          <div className="my-5 flex items-center gap-3">
            <span className="h-px flex-1 bg-line" />
            <span className="text-xs font-medium text-mute">או</span>
            <span className="h-px flex-1 bg-line" />
          </div>

          <form onSubmit={submit} className="space-y-2.5">
            {isSignUp && (
              <Field
                icon={User}
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                label="שם (לא חובה)"
                autoComplete="name"
                maxLength={120}
              />
            )}
            <Field
              icon={Mail}
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              label="אימייל"
              autoComplete="email"
              dir="ltr"
            />
            <Field
              icon={Lock}
              type="password"
              required
              minLength={8}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              label="סיסמה"
              // Tells a password manager which one to offer and which to save.
              autoComplete={isSignUp ? 'new-password' : 'current-password'}
              dir="ltr"
              aria-describedby={isSignUp ? 'password-rule' : undefined}
            />

            {isSignUp && (
              <p id="password-rule" className="px-1 text-xs text-mute">
                לפחות 8 תווים. אות בעברית נחשבת כשניים, עד 72.
              </p>
            )}

            {error && (
              <p role="alert" className="rounded-xl bg-alert-soft px-3 py-2 text-sm text-alert">
                {error}
              </p>
            )}

            <button
              type="submit"
              aria-disabled={busy} // `disabled` would drop the keyboard while the server answers
              className="flex w-full items-center justify-center gap-2 rounded-[12px] bg-ink py-3.5 font-semibold text-white transition-colors hover:bg-ink-soft aria-disabled:opacity-60"
            >
              {busy && <Loader2 size={17} className="animate-spin" />}
              {isSignUp ? 'הרשמה' : 'התחברות'}
            </button>
          </form>

          <p className="mt-4 text-center text-sm text-ink-soft">
            {isSignUp ? 'כבר יש לכם חשבון?' : 'אין לכם חשבון עדיין?'}{' '}
            <button
              onClick={() => {
                setMode(isSignUp ? 'signin' : 'signup')
                setError('')
              }}
              className="font-semibold text-ink underline underline-offset-2 transition hover:text-ink-soft"
            >
              {isSignUp ? 'התחברו' : 'הירשמו'}
            </button>
          </p>

          {/* In both modes: continuing with Google or Apple opens an account too. */}
          <p className="mt-4 border-t border-line pt-4 text-xs leading-relaxed text-mute">
            הפרטים משמשים לכניסה לחשבון ולשמירת הסלים שלכם. אין חובה חוקית למסור אותם, אבל בלי
            אימייל אי אפשר לפתוח חשבון. מה נשמר ואיפה, ואיך מעיינים, מתקנים ומוחקים:{' '}
            <LegalLink href="/privacy">מדיניות הפרטיות</LegalLink>. פתיחת חשבון היא הסכמה למדיניות
            הזו ול<LegalLink href="/terms">תנאי השימוש</LegalLink>.
          </p>
        </div>
      </div>
    </div>
  )
}
