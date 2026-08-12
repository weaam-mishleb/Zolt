import { useEffect, useState } from 'react'
import { Loader2, Lock, Mail, User, X } from 'lucide-react'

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

/** Google/Apple sign-in, disabled until the backend has a client ID to pin. */
function ProviderButton({ children, mark, dark = false }) {
  return (
    <button
      type="button"
      disabled
      // Explicitly disabled rather than hidden. The backend returns 501 while
      // GOOGLE_CLIENT_ID / APPLE_CLIENT_ID are unset, and a button that looks
      // live and then fails is worse than one that says it is not ready yet.
      title="עדיין לא זמין — נדרשת הגדרת מפתחות אצל הספק"
      className={`flex w-full items-center justify-center gap-2.5 rounded-2xl border py-3 text-sm font-semibold transition disabled:cursor-not-allowed disabled:opacity-45 ${
        dark
          ? 'border-slate-900 bg-slate-900 text-white'
          : 'border-slate-200 bg-white text-slate-700'
      }`}
    >
      {mark}
      {children}
    </button>
  )
}

function Field({ icon: Icon, ...props }) {
  return (
    <label className="relative block">
      <span className="pointer-events-none absolute inset-y-0 right-3.5 flex items-center text-slate-400">
        <Icon size={17} />
      </span>
      <input
        {...props}
        className="w-full rounded-2xl border border-slate-200 bg-white py-3 pr-11 pl-4 text-slate-700 outline-none transition placeholder:text-slate-400 focus:border-emerald-400 focus:ring-4 focus:ring-emerald-100"
      />
    </label>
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
 */
export default function AuthModal({ open, onClose, onSignIn, onSignUp }) {
  const [mode, setMode] = useState('signin')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const isSignUp = mode === 'signup'

  useEffect(() => {
    if (!open) return
    const onKey = (e) => e.key === 'Escape' && onClose()
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [open, onClose])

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

  async function submit(e) {
    e.preventDefault()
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
    <div className="fixed inset-0 z-[65] flex items-end justify-center sm:items-center">
      <button
        aria-label="סגירה"
        onClick={onClose}
        className="absolute inset-0 cursor-default bg-slate-900/60 backdrop-blur-sm"
      />

      <div
        role="dialog"
        aria-modal="true"
        aria-label={isSignUp ? 'הרשמה' : 'התחברות'}
        className="animate-in relative w-full max-w-sm overflow-hidden rounded-t-3xl bg-white pb-[env(safe-area-inset-bottom)] shadow-2xl sm:rounded-3xl"
      >
        <div className="flex justify-center pt-2.5 sm:hidden">
          <span className="h-1.5 w-10 rounded-full bg-slate-200" />
        </div>

        <button
          onClick={onClose}
          aria-label="סגירה"
          className="absolute left-3 top-3 rounded-xl p-2 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
        >
          <X size={19} />
        </button>

        <div className="px-6 pb-6 pt-5">
          <h2 className="text-xl font-black tracking-tight text-slate-800">
            {isSignUp ? 'יצירת חשבון' : 'התחברות'}
          </h2>
          <p className="mt-1 text-sm text-slate-500">
            {isSignUp ? 'כדי לשמור סלים ולחזור אליהם בכל מכשיר.' : 'שמחים שחזרתם.'}
          </p>

          <div className="mt-5 space-y-2.5">
            <ProviderButton mark={<GoogleMark />}>המשך עם Google</ProviderButton>
            <ProviderButton mark={<AppleMark />} dark>
              המשך עם Apple
            </ProviderButton>
          </div>

          <div className="my-5 flex items-center gap-3">
            <span className="h-px flex-1 bg-slate-200" />
            <span className="text-xs font-medium text-slate-400">או</span>
            <span className="h-px flex-1 bg-slate-200" />
          </div>

          <form onSubmit={submit} className="space-y-2.5">
            {isSignUp && (
              <Field
                icon={User}
                type="text"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                placeholder="שם (לא חובה)"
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
              placeholder="אימייל"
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
              placeholder="סיסמה"
              // Tells a password manager which one to offer and which to save.
              autoComplete={isSignUp ? 'new-password' : 'current-password'}
              dir="ltr"
            />

            {isSignUp && (
              <p className="px-1 text-xs text-slate-400">
                לפחות 8 תווים. אות בעברית נחשבת כשניים, עד 72.
              </p>
            )}

            {error && (
              <p role="alert" className="rounded-xl bg-rose-50 px-3 py-2 text-sm text-rose-600">
                {error}
              </p>
            )}

            <button
              type="submit"
              disabled={busy}
              className="flex w-full items-center justify-center gap-2 rounded-2xl bg-gradient-to-l from-emerald-600 to-teal-500 py-3.5 font-bold text-white shadow-lg shadow-emerald-600/25 transition hover:-translate-y-0.5 hover:shadow-emerald-600/40 disabled:translate-y-0 disabled:from-slate-300 disabled:to-slate-300 disabled:shadow-none"
            >
              {busy && <Loader2 size={17} className="animate-spin" />}
              {isSignUp ? 'הרשמה' : 'התחברות'}
            </button>
          </form>

          <p className="mt-4 text-center text-sm text-slate-500">
            {isSignUp ? 'כבר יש לכם חשבון?' : 'אין לכם חשבון עדיין?'}{' '}
            <button
              onClick={() => {
                setMode(isSignUp ? 'signin' : 'signup')
                setError('')
              }}
              className="font-bold text-emerald-600 transition hover:text-emerald-700"
            >
              {isSignUp ? 'התחברו' : 'הירשמו'}
            </button>
          </p>
        </div>
      </div>
    </div>
  )
}
