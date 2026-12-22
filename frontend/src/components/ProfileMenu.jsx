import { useCallback, useEffect, useRef, useState } from 'react'
import { LogOut, ShoppingBasket, Trash2, User, UserCircle2, UserX } from 'lucide-react'
import { deleteCart, listCarts, loadCart } from '../api'
import { useFocusRescue } from '../hooks/useFocusRescue'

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
 * @param {Function} props.onDeleteAccount asks first, then deletes
 * @param {Function} props.onLoadCart `(items) => void` — items are [{product, quantity}]
 * @param {number}   props.reloadKey  bump to refetch after saving a cart elsewhere
 */
export default function ProfileMenu({
  user,
  token,
  onSignInClick,
  onSignOut,
  onDeleteAccount,
  onLoadCart,
  ask,
  reloadKey = 0,
}) {
  const [open, setOpen] = useState(false)
  const [carts, setCarts] = useState(null) // null = not fetched yet
  const [error, setError] = useState('')
  const [busyId, setBusyId] = useState(null)
  const boxRef = useRef(null)
  const buttonRef = useRef(null)
  const titleRef = useRef(null)
  useFocusRescue(titleRef, carts?.length)

  useEffect(() => {
    // A question about one of these carts is asked in a window outside this
    // menu; answering it should not close the menu.
    const onDoc = (e) =>
      boxRef.current && !boxRef.current.contains(e.target) && !e.target.closest('dialog') && setOpen(false)
    const onKey = (e) => {
      if (e.key !== 'Escape') return
      if (boxRef.current?.contains(document.activeElement)) buttonRef.current.focus()
      setOpen(false)
    }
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
      buttonRef.current?.focus()
      setOpen(false)
    } catch {
      setError('טעינת הסל נכשלה')
    } finally {
      setBusyId(null)
    }
  }

  async function handleDelete(cart) {
    const sure = await ask({
      title: `למחוק את "${cart.cart_name}"?`,
      detail: 'הסל השמור יימחק ולא יהיה אפשר לשחזר אותו.',
      confirm: 'מחיקה',
      danger: true,
    })
    if (!sure) return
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
        aria-label="התחברות"
        className="flex items-center gap-2 rounded-full border border-line bg-white px-3 py-2 text-sm font-medium text-ink transition-colors hover:border-ink"
      >
        <UserCircle2 size={18} className="text-ink-soft" aria-hidden="true" />
        <span className="hidden sm:inline">התחברות</span>
      </button>
    )
  }

  return (
    <div ref={boxRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        onClick={() => setOpen((o) => !o)}
        aria-expanded={open}
        aria-controls={open ? 'account-panel' : undefined}
        aria-label="החשבון שלי"
        className="grid h-10 w-10 place-items-center rounded-full bg-ink font-semibold text-white transition-colors hover:bg-ink-soft"
      >
        {initials(user)}
      </button>

      {open && (
        <div
          id="account-panel"
          // Anchored to the left edge: the header is RTL, so the avatar sits at
          // the visual left and a right-anchored panel would run off-screen.
          className="animate-in absolute left-0 z-40 mt-2 w-80 overflow-hidden rounded-[12px] border border-line/70 bg-white shadow-2xl ring-1 ring-ink/5"
        >
          <div className="flex items-center gap-3 border-b border-line px-4 py-3.5">
            <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-line text-ink-soft">
              <User size={17} />
            </span>
            <span className="min-w-0">
              {user.display_name && (
                <span className="block truncate font-bold text-ink">
                  {user.display_name}
                </span>
              )}
              <span className="block truncate text-xs text-mute" dir="ltr">
                {user.email}
              </span>
            </span>
          </div>

          <div className="max-h-80 overflow-auto px-2 py-2">
            <h2 ref={titleRef} tabIndex={-1} className="px-2 pb-1.5 pt-1 text-xs font-bold text-mute">
              הסלים השמורים שלי
            </h2>

            {error && <p role="alert" className="px-2 py-2 text-sm text-alert">{error}</p>}

            {carts === null && !error && (
              <p className="px-2 py-3 text-sm text-mute">טוען…</p>
            )}

            {carts?.length === 0 && (
              <p className="px-2 py-3 text-sm leading-relaxed text-mute">
                עדיין אין סלים שמורים. מלאו סל ולחצו «שמירת הסל».
              </p>
            )}

            <ul>
            {carts?.map((cart) => (
              <li
                key={cart.id}
                className="group flex items-center gap-2 rounded-xl px-2 py-2 transition hover:bg-wash"
              >
                <span className="grid h-9 w-9 shrink-0 place-items-center rounded-xl bg-wash text-ink">
                  <ShoppingBasket size={17} />
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block break-words text-sm font-semibold text-ink">
                    {cart.cart_name}
                  </span>
                  <span className="block break-words text-xs text-mute">
                    {cart.item_count} מוצרים · {relativeTime(cart.updated_at)}
                  </span>
                </span>
                <button
                  type="button"
                  onClick={() => busyId !== cart.id && handleLoad(cart)}
                  aria-disabled={busyId === cart.id}
                  aria-label={`טען סל: ${cart.cart_name}`}
                  className="shrink-0 rounded-lg bg-ink px-2.5 py-1.5 text-xs font-semibold text-white transition hover:bg-ink-soft aria-disabled:opacity-50"
                >
                  טען סל
                </button>
                <button
                  type="button"
                  onClick={() => busyId !== cart.id && handleDelete(cart)}
                  aria-disabled={busyId === cart.id}
                  aria-label={`מחיקת ${cart.cart_name}`}
                  className="shrink-0 rounded-lg p-1.5 text-mute transition hover:bg-alert-soft hover:text-alert aria-disabled:opacity-50"
                >
                  <Trash2 size={15} />
                </button>
              </li>
            ))}
            </ul>
          </div>

          <button
            onClick={() => {
              setOpen(false)
              onSignOut()
            }}
            className="flex w-full items-center gap-2 border-t border-line px-4 py-3 text-sm font-semibold text-ink-soft transition hover:bg-wash hover:text-alert"
          >
            <LogOut size={16} />
            התנתקות
          </button>
          <button
            onClick={() => {
              setOpen(false)
              onDeleteAccount()
            }}
            className="flex w-full items-center gap-2 border-t border-line px-4 py-3 text-sm text-mute transition hover:bg-alert-soft hover:text-alert"
          >
            <UserX size={16} aria-hidden="true" />
            מחיקת החשבון
          </button>
        </div>
      )}
    </div>
  )
}
