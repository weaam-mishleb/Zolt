import { lazy, Suspense, useCallback, useEffect, useState } from 'react'
import Header from './components/Header.jsx'
import SearchBar from './components/SearchBar.jsx'
import BasketSidebar from './components/BasketSidebar.jsx'
import ComparisonTable from './components/ComparisonTable.jsx'
import DiscoveryView from './components/DiscoveryView.jsx'
import CartBreakdown from './components/promotions/CartBreakdown.jsx'
import ToastStack, { useToasts } from './components/Toast.jsx'
import AuthModal from './components/AuthModal.jsx'
import { basketSummary, compareBasket, getCities, lookupBarcode, saveCart } from './api'
import { gtinCandidates, isValidGtin } from './lib/gtin'
import { useAuth } from './hooks/useAuth'

// The scanner pulls in ~1MB of decoder WASM. Nobody who never taps "scan"
// should pay for it, so the whole subtree loads on first open.
const BarcodeScannerModal = lazy(() => import('./components/BarcodeScannerModal.jsx'))

const STORAGE_KEY = 'zolt.basket'

export default function App() {
  const [basket, setBasket] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? []
    } catch {
      return []
    }
  })
  const [cities, setCities] = useState([])
  const [city, setCity] = useState('')

  const [comparison, setComparison] = useState(null)
  const [comparing, setComparing] = useState(false)
  const [compareError, setCompareError] = useState('')

  useEffect(() => {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(basket))
  }, [basket])

  useEffect(() => {
    getCities()
      .then(setCities)
      .catch(() => setCities([]))
  }, [])

  useEffect(() => {
    setComparison(null)
    setCompareError('')
    setSummary(null)
  }, [basket, city])

  // FR-3.6 — basket summary (estimated avg cost + per-chain coverage), fetched
  // together with the comparison and shown below the results table.
  // Best-effort: any failure simply hides the block.
  const [summary, setSummary] = useState(null)

  // The winning branch, or null when no branch carries the whole basket.
  // `?.` throughout: a comparison may arrive with no stores at all.
  const winnerStore =
    comparison?.stores?.find((s) => s.store_id === comparison.winner_store_id) ?? null

  function addProduct(product) {
    setBasket((prev) => {
      const existing = prev.find((it) => it.product.id === product.id)
      if (!existing && prev.length >= 50) {
        window.alert('הסל מוגבל ל-50 מוצרים שונים')
        return prev
      }
      if (existing) {
        return prev.map((it) =>
          it.product.id === product.id ? { ...it, quantity: it.quantity + 1 } : it,
        )
      }
      return [...prev, { product, quantity: 1 }]
    })
  }

  // ── Barcode scanning ────────────────────────────────────────────────────
  const [scannerOpen, setScannerOpen] = useState(false)
  // Products added since the sheet opened. The sheet covers the basket, so
  // without this the shopper is scanning into something they cannot see; the
  // toasts confirm each hit but say nothing about the running total.
  const [scannedCount, setScannedCount] = useState(0)
  const { toasts, push: pushToast, dismiss: dismissToast } = useToasts()

  const openScanner = useCallback(() => {
    setScannedCount(0)
    setScannerOpen(true)
  }, [])

  /**
   * Resolve one scan. Returns true when the sheet should close, false to keep
   * scanning — the scanner is already paused while this runs, so awaiting the
   * lookup here cannot be re-entered by the next camera frame.
   *
   * A hit keeps the sheet open: filling a trolley means scanning a run of
   * items, and reopening the camera between each one is the whole cost of the
   * feature. The scanner ignores a repeat of the same barcode for a moment
   * afterwards, so the item still sitting in front of the lens is not counted
   * twice.
   */
  // ── Accounts and saved carts ────────────────────────────────────────────
  const auth = useAuth()
  const [authOpen, setAuthOpen] = useState(false)
  const [savingCart, setSavingCart] = useState(false)
  // Bumped after a save so the profile dropdown refetches instead of showing
  // a list that is missing the cart just saved.
  const [cartsVersion, setCartsVersion] = useState(0)

  const handleSaveCart = useCallback(async () => {
    const name = window.prompt('איך לקרוא לסל?', 'קניות לשבת')
    if (name === null) return // cancelled
    const cartName = name.trim()
    if (!cartName) {
      pushToast('צריך שם לסל', { tone: 'error' })
      return
    }

    setSavingCart(true)
    try {
      const items = basket.map((it) => ({ product_id: it.product.id, quantity: it.quantity }))
      const saved = await saveCart(auth.token, cartName, items)
      setCartsVersion((v) => v + 1)
      pushToast('הסל נשמר', { tone: 'success', detail: `${saved.cart_name} · ${saved.item_count} מוצרים` })
    } catch (err) {
      pushToast(err.detail || 'שמירת הסל נכשלה', { tone: 'error' })
    } finally {
      setSavingCart(false)
    }
  }, [auth.token, basket, pushToast])

  /**
   * Replace the basket with a saved one.
   *
   * Replace, not merge: "load cart" means "give me that list", and quietly
   * folding it into whatever is already there produces a basket that is
   * neither. The confirm only appears when there is something to lose.
   */
  const handleLoadCart = useCallback(
    (items, detail) => {
      if (basket.length && !window.confirm('טעינת הסל תחליף את הסל הנוכחי. להמשיך?')) return

      setBasket(items.map((i) => ({ product: i.product, quantity: i.quantity })))

      // item_count counts what was SAVED; items is what still exists and is
      // stocked today. Saying so is better than letting a cart quietly come
      // back three products short.
      const dropped = (detail?.item_count ?? items.length) - items.length
      pushToast('הסל נטען', {
        tone: dropped > 0 ? 'error' : 'success',
        detail:
          dropped > 0
            ? `${items.length} מוצרים · ${dropped} כבר לא במלאי`
            : `${detail?.cart_name ?? ''} · ${items.length} מוצרים`,
      })
    },
    [basket.length, pushToast],
  )

  const handleScan = useCallback(
    async (code) => {
      // Check digit first, before any network. A partially-read barcode decodes
      // into a plausible number often enough that skipping this turns "hold the
      // phone steadier" into a confident "we don't stock that".
      if (!isValidGtin(code)) {
        pushToast('הברקוד לא נקרא במלואו', { tone: 'error', detail: 'נסו שוב, קרוב יותר' })
        return false
      }

      if (basket.length >= 50) {
        pushToast('הסל מלא', { tone: 'error', detail: 'הסל מוגבל ל-50 מוצרים שונים' })
        return true
      }

      try {
        const product = await lookupBarcode(code, gtinCandidates(code))
        if (!product) {
          pushToast('המוצר לא נמצא במאגר', { tone: 'error', detail: code })
          return false
        }
        addProduct(product)
        setScannedCount((n) => n + 1)
        pushToast('המוצר נוסף לסל', { tone: 'success', detail: product.name })
        return false
      } catch {
        pushToast('לא ניתן להתחבר לשרת', { tone: 'error' })
        return false
      }
    },
    [basket.length, pushToast],
  )

  const inc = (id) =>
    setBasket((prev) =>
      prev.map((it) => (it.product.id === id ? { ...it, quantity: it.quantity + 1 } : it)),
    )

  const dec = (id) =>
    setBasket((prev) =>
      prev.flatMap((it) =>
        it.product.id === id
          ? it.quantity > 1
            ? [{ ...it, quantity: it.quantity - 1 }]
            : []
          : [it],
      ),
    )

  const setQty = (id, qty) =>
    setBasket((prev) =>
      prev.map((it) => (it.product.id === id ? { ...it, quantity: qty } : it)),
    )

  const remove = (id) => setBasket((prev) => prev.filter((it) => it.product.id !== id))
  const clear = () => {
    if (window.confirm('לרוקן את כל הסל?')) setBasket([])
  }

  async function handleCompare() {
    if (!basket.length || !city) return
    setComparing(true)
    setCompareError('')
    setComparison(null)
    setSummary(null)
    try {
      const items = basket.map((it) => ({ product_id: it.product.id, quantity: it.quantity }))
      basketSummary(items).then(setSummary).catch(() => setSummary(null))
      setComparison(await compareBasket(city, items))
    } catch {
      setCompareError('ההשוואה נכשלה — ודאו שהשרת פעיל ונסו שוב.')
    } finally {
      setComparing(false)
    }
  }

  return (
    <div className="flex min-h-full flex-col bg-gradient-to-b from-slate-50 via-white to-emerald-50/40">
      <Header
        auth={auth}
        onSignInClick={() => setAuthOpen(true)}
        onLoadCart={handleLoadCart}
        cartsReloadKey={cartsVersion}
      />

      {/* Three explicitly-placed areas rather than two auto-flowed ones. The
          cart sits BETWEEN the search and the results in DOM order, so on a
          phone — one column, source order — it lands right under the search box
          instead of below every result card. Explicit row/column placement then
          puts it back in its own column on lg, spanning both rows, which is what
          lets it stay beside the results instead of pushing them down. */}
      <main className="mx-auto grid w-full max-w-6xl flex-1 gap-6 px-4 py-8 lg:grid-cols-3">
        {/* 1 — heading + search */}
        <section className="min-w-0 lg:col-span-2 lg:col-start-1 lg:row-start-1">
          <div className="mb-6">
            <h2 className="mb-1 text-2xl font-black tracking-tight text-slate-800 sm:text-3xl">
              כמה עולה הסל שלכם?
            </h2>
            <p className="text-slate-500">
              השוו מחירים בזמן אמת מכל רשתות השיווק בישראל ומצאו את הסל המשתלם ביותר.
            </p>
          </div>

          <SearchBar onAdd={addProduct} onScanClick={openScanner} />
        </section>

        {/* 2 — the cart. Wrapped rather than placed on <aside> directly so the
            component stays unaware of its parent's grid; the wrapper spans both
            rows, which is the room the sticky aside inside it needs to travel. */}
        <div className="lg:col-start-3 lg:row-span-2 lg:row-start-1">
          <BasketSidebar
            items={basket}
            cities={cities}
            city={city}
            onCityChange={setCity}
            onInc={inc}
            onDec={dec}
            onSetQty={setQty}
            onRemove={remove}
            onClear={clear}
            onCompare={handleCompare}
            comparing={comparing}
            onSaveCart={auth.user ? handleSaveCart : null}
            savingCart={savingCart}
          />
        </div>

        {/* 3 — results. min-w-0 lets the wide comparison table scroll inside this
            grid column instead of overflowing/clipping (grid items default to
            min-width:auto). */}
        <section className="min-w-0 lg:col-span-2 lg:col-start-1 lg:row-start-2">
          {comparing && (
            <div className="animate-in mt-8 rounded-3xl border border-slate-200 bg-white p-10 text-center text-slate-500 shadow-sm">
              משווים מחירים בין הסניפים… ⏳
            </div>
          )}

          {compareError && !comparing && (
            <div className="animate-in mt-8 rounded-3xl border border-rose-200 bg-rose-50 p-6 text-center text-rose-700 shadow-sm">
              {compareError}
            </div>
          )}

          {comparison && !comparing && <ComparisonTable result={comparison} />}

          {/* Itemised receipt for the winning branch — the table answers WHERE
              to shop, this answers WHY it is cheapest, line by line. Rendered
              only when a winner exists (no winner = no branch carried the whole
              basket, and a partial receipt would mislead). */}
          {comparison && !comparing && winnerStore && (
            <div className="mt-5">
              <CartBreakdown store={winnerStore} products={comparison.products} />
            </div>
          )}

          {/* FR-3.6 — basket summary below the results: estimated national
              average cost + how many basket items each chain carries */}
          {comparison && !comparing && summary?.estimated_total != null && (
            <div className="animate-in mt-5 rounded-3xl border border-slate-200/70 bg-white p-5 shadow-sm ring-1 ring-slate-900/5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div>
                  <p className="font-semibold text-slate-700">💡 עלות משוערת של הסל (ממוצע כלל הרשתות בארץ)</p>
                  <p className="mt-0.5 text-xs text-slate-400">
                    להשוואה מול המחיר שמצאנו לך בעיר — כך רואים כמה המנצח באמת משתלם
                  </p>
                </div>
                <div className="text-2xl font-black text-slate-800">₪{summary.estimated_total.toFixed(2)}</div>
              </div>
            </div>
          )}

          {/* ABOVE the shelves, deliberately. It is a call to action — pick a
              city — and underneath fifty product cards it is scrolled past and
              never seen. It also stays put while the shopper keeps browsing,
              rather than being pushed further down with every product added.
              Shown for the one state discovery cannot speak to: items in the
              basket, no city chosen. */}
          {!comparison && !comparing && !compareError && basket.length > 0 && !city && (
            <div className="relative mt-8 overflow-hidden rounded-3xl border border-slate-200/60 bg-white/70 p-12 text-center shadow-lg shadow-slate-900/5 backdrop-blur-xl">
              {/* A soft dot grid and a bloom behind the illustration. The dashed
                  border read as "form field with nothing in it"; this reads as a
                  deliberate resting state. */}
              <div
                aria-hidden="true"
                className="pointer-events-none absolute inset-0 opacity-[0.55]"
                style={{
                  backgroundImage: 'radial-gradient(circle at 1px 1px, rgb(148 163 184 / 0.28) 1px, transparent 0)',
                  backgroundSize: '22px 22px',
                  maskImage: 'radial-gradient(ellipse 70% 60% at 50% 45%, #000 40%, transparent 100%)',
                  WebkitMaskImage: 'radial-gradient(ellipse 70% 60% at 50% 45%, #000 40%, transparent 100%)',
                }}
              />
              <div
                aria-hidden="true"
                className="pointer-events-none absolute left-1/2 top-8 h-40 w-40 -translate-x-1/2 rounded-full bg-emerald-300/25 blur-3xl"
              />
              <div className="relative">
                {/* One state only now — the guard above renders this solely when
                    the basket has items and no city is chosen. The other two
                    branches this used to carry are answered by the shelves. */}
                <EmptyStateArt stage="city" />
                <h3 className="mt-6 text-lg font-black tracking-tight text-slate-800">כמעט שם</h3>
                <p className="mx-auto mt-1.5 max-w-sm text-sm leading-relaxed text-slate-500">
                  בחרו עיר בסל כדי שנדע אילו סניפים להשוות עבורכם.
                </p>
              </div>
            </div>
          )}

          {/* Discovery stays up for the WHOLE browsing session — it is only
              replaced once there is a comparison to show. It was previously gated
              on an empty basket, so adding the first product made the shelves
              vanish under the tap that added it, which is exactly when a shopper
              wants to keep picking. The prompt above it keeps its place while
              products are added. */}
          {!comparison && !comparing && !compareError && (
            <DiscoveryView onAdd={addProduct} />
          )}
        </section>
      </main>

      <footer className="mx-auto w-full max-w-6xl px-4 py-6 text-center text-xs text-slate-400">
        Zolt · השוואת מחירים
      </footer>

      {/* No Suspense fallback: the trigger already gives feedback, and a
          spinner flashing behind the sheet's own "starting the camera" state
          would be two loaders for one action. */}
      {scannerOpen && (
        <Suspense fallback={null}>
          <BarcodeScannerModal
            open
            onClose={() => setScannerOpen(false)}
            onDetect={handleScan}
            addedCount={scannedCount}
          />
        </Suspense>
      )}

      <AuthModal
        open={authOpen}
        onClose={() => setAuthOpen(false)}
        onSignIn={auth.signIn}
        onSignUp={auth.signUp}
        onProviderSignIn={auth.signInWithProvider}
      />

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
  )
}

/**
 * EmptyStateArt — three states of the same scene, so the panel reads as
 * progress rather than as three unrelated placeholders.
 *
 * Inline SVG rather than an emoji: an emoji renders differently on every
 * platform and cannot be tinted to the brand. currentColor + the surrounding
 * text colour keeps it consistent.
 */
function EmptyStateArt({ stage }) {
  const tone =
    stage === 'ready' ? 'text-emerald-500' : stage === 'city' ? 'text-amber-500' : 'text-slate-400'
  return (
    <div className="relative mx-auto grid h-24 w-24 place-items-center">
      <div className="absolute inset-0 rounded-3xl bg-gradient-to-br from-white to-slate-50 shadow-sm ring-1 ring-slate-900/5" />
      <svg
        viewBox="0 0 48 48"
        fill="none"
        aria-hidden="true"
        className={`relative h-12 w-12 transition-colors duration-500 ${tone}`}
      >
        {/* the basket, in every state */}
        <path
          d="M7 15h34l-3.4 19a4 4 0 0 1-3.94 3.3H14.34A4 4 0 0 1 10.4 34L7 15Z"
          stroke="currentColor"
          strokeWidth="2.2"
          strokeLinejoin="round"
        />
        <path d="M17 15V11a7 7 0 0 1 14 0v4" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
        {stage === 'search' && (
          <circle cx="24" cy="26" r="5" stroke="currentColor" strokeWidth="2.2" opacity=".45" />
        )}
        {stage === 'city' && (
          <path
            d="M24 21c-2.8 0-5 2.2-5 5 0 3.6 5 8 5 8s5-4.4 5-8c0-2.8-2.2-5-5-5Zm0 6.6a1.6 1.6 0 1 1 0-3.2 1.6 1.6 0 0 1 0 3.2Z"
            fill="currentColor"
          />
        )}
        {stage === 'ready' && (
          <path
            d="m18 26.5 4.2 4.2L31 22"
            stroke="currentColor"
            strokeWidth="2.6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        )}
      </svg>
    </div>
  )
}
