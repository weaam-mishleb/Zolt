import { useCallback, useEffect, useRef, useState } from 'react'
import { LogOut, ShoppingBasket, Trash2, User, UserCircle2 } from 'lucide-react'
import { deleteCart, listCarts, loadCart } from '../api'

function initials(user) {
  const source = user?.display_name?.trim() || user?.email || ''
  return source.slice(0, 1).toUpperCase() || '?'
}

/** "לפני 3 ימים" — saved carts are revisited over weeks, so relative beats a date. */
function relativeTime(iso) {
  if (!iso) return ''
  // MySQL TIMESTAMPs come back naive ("2026-08-12T21:26:28") and are UTC, but
  // `new Date` reads a string with no zone as LOCAL time. In Israel that is the
  // UTC offset out, so a cart saved seconds ago rendered as "לפני 3 ש׳".
  // Append the Z ourselves unless the value already carries a zone.
  const hasZone = /[Zz]|[+-]\d{2}:?\d{2}$/.test(iso)
  const then = new Date(hasZone ? iso : `${iso}Z`)
  if (Number.isNaN(then.getTime())) return ''
  const mins = Math.round((Date.now() - then.getTime()) / 60000)
  if (mins < 1) return 'עכשיו'
  if (mins < 60) return `לפני ${mins} דק׳`
  const hours = Math.round(mins / 60)
  if (hours < 24) return `לפני ${hours} ש׳`
  const days = Math.round(hours / 24)
  if (days < 30) return `לפני ${days} ימים`
  return then.toLocaleDateString('he-IL')
}

/**
 * Header avatar → dropdown with the account and its saved carts.
 *
 * @param {object}   props
 * @param {object|null} props.user    null ⇒ render the sign-in button instead
 * @param {string}   props.token
 * @param {Function} props.onSignInClick
 * @param {Function} props.onSignOut
 * @param {Function} props.onLoadCart `(items) => void` — items are [{product, quantity}]
 * @param {number}   props.reloadKey  bump to refetch after saving a cart elsewhere
 */
export default function ProfileMenu({
  user,
  token,
  onSignInClick,
  onSignOut,
  onLoadCart,
  reloadKey = 0,
}) {
  const [open, setOpen] = useState(false)
  const [carts, setCarts] = useState(null) // null = not fetched yet
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)
  const boxRef = useRef(null)

  useEffect(() => {
    const onDoc = (e) => boxRef.current && !boxRef.current.contains(e.target) && setOpen(false)
    const onKey = (e) => e.key === 'Escape' && setOpen(false)
    document.addEventListener('mousedown', onDoc)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDoc)
      document.removeEventListener('keydown', onKey)
    }
  }, [])

  const refresh = useCallback(() => {
    if (!token) return
    listCarts(token)
      .then((rows) => {
        setCarts(rows)
        setError('')
      })
      .catch(() => setError('לא ניתן לטעון את הסלים השמורים'))
  }, [token])

  // Fetch when the menu opens, and again whenever a cart is saved elsewhere in
  // the app — otherwise the list still shows yesterday's carts.
  useEffect(() => {
    if (open) refresh()
  }, [open, reloadKey, refresh])

  async function handleLoad(cart) {
    setBusyId(cart.id)
    try {
      const detail = await loadCart(token, cart.id)
      onLoadCart(detail.items, detail)
      setOpen(false)
    } catch {
      setError('טעינת הסל נכשלה')
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete(cart) {
    if (!window.confirm(`למחוק את "${cart.cart_name}"?`)) return
    setBusyId(cart.id)
    try {
      await deleteCart(token, cart.id)
      setCarts((prev) => prev.filter((c) => c.id !== cart.id))
    } catch {
      setError('מחיקת הסל נכשלה')
    } finally {
      setBusyId(null)
    }
  }

  if (!user) {
    return (
      <button
        onClick={onSignInClick}
        className="flex items-center gap-2 rounded-2xl border border-slate-200 bg-white px-3.5 py-2 text-sm font-semibold text-slate-700 shadow-sm transition hover:border-emerald-300 hover:text-emerald-700"
      >
        <UserCircle2 size={18} className="text-slate-400" />
        <span className="hidden sm:inline">התחברות</span>
      </button>
    )
  }

  return (
    <div ref={boxRef} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-label="החשבון שלי"
        className="grid h-10 w-10 place-items-center rounded-2xl bg-gradient-to-br from-emerald-500 to-teal-600 font-bold text-white shadow-lg shadow-emerald-600/25 transition hover:-translate-y-0.5"
      >
        {initials(user)}
      </button>

      {open && (
        <div
          role="menu"
          // Anchored to the left edge: the header is RTL, so the avatar sits at
          // the visual left and a right-anchored panel would run off-screen.
          className="animate-in absolute left-0 z-40 mt-2 w-80 overflow-hidden rounded-2xl border border-slate-200/70 bg-white shadow-2xl ring-1 ring-slate-900/5"
        >
          <div className="flex items-center gap-3 border-b border-slate-100 px-4 py-3.5">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-slate-100 text-slate-500">
              <User size={17} />
            </span>
            <span className="min-w-0">
              {user.display_name && (
                <span className="block truncate font-bold text-slate-800">
                  {user.display_name}
                </span>
              )}
              <span className="block truncate text-xs text-slate-400" dir="ltr">
                {user.email}
              </span>
            </span>
          </div>

          <div className="max-h-80 overflow-auto px-2 py-2">
            <p className="px-2 pb-1.5 pt-1 text-xs font-bold text-slate-400">הסלים השמורים שלי</p>

            {error && <p className="px-2 py-2 text-sm text-rose-600">{error}</p>}

            {carts === null && !error && (
              <p className="px-2 py-3 text-sm text-slate-400">טוען…</p>
            )}

            {carts?.length === 0 && (
              <p className="px-2 py-3 text-sm leading-relaxed text-slate-400">
                עדיין אין סלים שמורים. מלאו סל ולחצו «שמור סל קניות».
              </p>
            )}

            {carts?.map((cart) => (
              <div
                key={cart.id}
                className="group flex items-center gap-2 rounded-xl px-2 py-2 transition hover:bg-slate-50"
              >
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-emerald-50 text-emerald-600">
                  <ShoppingBasket size={17} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold text-slate-800">
                    {cart.cart_name}
                  </span>
                  <span className="block truncate text-xs text-slate-400">
                    {cart.item_count} מוצרים · {relativeTime(cart.updated_at)}
                  </span>
                </span>
                <button
                  onClick={() => handleLoad(cart)}
                  disabled={busyId === cart.id}
                  className="shrink-0 rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-bold text-white transition hover:bg-emerald-700 disabled:opacity-50"
                >
                  טען סל
                </button>
                <button
                  onClick={() => handleDelete(cart)}
                  disabled={busyId === cart.id}
                  aria-label={`מחיקת ${cart.cart_name}`}
                  className="shrink-0 rounded-lg p-1.5 text-slate-300 transition hover:bg-rose-50 hover:text-rose-500 disabled:opacity-50"
                >
                  <Trash2 size={15} />
                </button>
              </div>
            ))}
          </div>

          <button
            onClick={() => {
              setOpen(false)
              onSignOut()
            }}
            className="flex w-full items-center gap-2 border-t border-slate-100 px-4 py-3 text-sm font-semibold text-slate-500 transition hover:bg-slate-50 hover:text-rose-600"
          >
            <LogOut size={16} />
            התנתקות
          </button>
        </div>
      )}
    </div>
  )
}
