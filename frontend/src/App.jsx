import { lazy, Suspense, useCallback, useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { MapPin } from 'lucide-react'
import Header from './components/Header.jsx'
import SearchBar from './components/SearchBar.jsx'
import BasketSidebar from './components/BasketSidebar.jsx'
import ComparisonTable from './components/ComparisonTable.jsx'
import DiscoveryView from './components/DiscoveryView.jsx'
import ExampleBasket from './components/ExampleBasket.jsx'
import CartBreakdown from './components/promotions/CartBreakdown.jsx'
import ToastStack, { useToasts } from './components/Toast.jsx'
import AuthModal from './components/AuthModal.jsx'
import { useAsk } from './components/AskDialog.jsx'
import Substitutes from './components/Substitutes.jsx'
import ProductFamily from './components/ProductFamily.jsx'
import CompareLoading from './components/CompareLoading.jsx'
import ChainStrip from './components/ChainStrip.jsx'
import ChainsPage from './pages/ChainsPage.jsx'
import ChainPage from './pages/ChainPage.jsx'
import StorePage from './pages/StorePage.jsx'
import LegalPage, { LEGAL_PAGES } from './pages/LegalPage.jsx'
import { useRoute } from './hooks/useRoute.js'
import { chainName } from './utils/chainName.js'
import { BottomSheet, MobileBasketBar } from './components/MobileBasketBar.jsx'
import { useMediaQuery } from './hooks/useMediaQuery.js'
import { basketSummary, compareBasket, dataStatus, deleteAccount, getCities, lookupBarcode, saveCart } from './api'
import { gtinCandidates, isValidGtin } from './lib/gtin'
import { useAuth } from './hooks/useAuth'
import CookieBanner from './components/CookieBanner.jsx'
import { readConsent, saveConsent } from './lib/cookieConsent'
import { scrollBehavior } from './lib/a11y'
import { announce } from './lib/announce'
import { usePageTitle } from './hooks/usePageTitle'
import { useFocusRescue } from './hooks/useFocusRescue'
import { FamilyContext } from './hooks/useOpenFamily'
import { storeLabel } from './utils/storeLabel.js'
import { ils } from './components/Price.jsx'

// The scanner pulls in ~1MB of decoder WASM. Nobody who never taps "scan"
// should pay for it, so the whole subtree loads on first open.
const BarcodeScannerModal = lazy(() => import('./components/BarcodeScannerModal.jsx'))

const STORAGE_KEY = 'zolt.basket'

export default function App() {
  const [route, navigate] = useRoute()
  const [basket, setBasket] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(STORAGE_KEY)) ?? []
    } catch {
      return []
    }
  })

  // The other pages name themselves; the chain and branch pages once loaded.
  usePageTitle(route.name === 'home' ? 'Zolt · השוואת סלי קניות' : null)

  // A new page starts at its heading for the keyboard and the screen reader
  // too, not on a link that no longer exists.
  const shownRoute = useRef(route)
  useEffect(() => {
    if (shownRoute.current === route) return
    shownRoute.current = route
    const h1 = document.querySelector('#main h1')
    if (!h1) return
    h1.tabIndex = -1
    h1.focus({ preventScroll: true })
  }, [route])
  const [cities, setCities] = useState([])
  const [city, setCity] = useState('')

  // Phones get the basket as a bottom bar + sheet; from `lg` it is a column.
  const isLg = useMediaQuery('(min-width: 1024px)')
  const [sheetOpen, setSheetOpen] = useState(false)
  const resultsRef = useRef(null)

  const [comparison, setComparison] = useState(null)
  const dataClosed = useSyncExternalStore(dataStatus.subscribe, dataStatus.isClosed)
  const [comparing, setComparing] = useState(false)
  const [compareError, setCompareError] = useState('')
  const [exactOnly, setExactOnly] = useState(false)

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

  // Bumped by every comparison and by the logo, so an answer that arrives after
  // the shopper has moved on is dropped instead of reopening the results.
  const compareRun = useRef(0)
  const [homeKey, setHomeKey] = useState(0)

  // The logo means "start over". When already on "/", navigating there changes
  // nothing, so the results, city and search text have to be cleared by hand.
  // The basket stays: it survives a page reload too, and has its own clear button.
  function goHome() {
    compareRun.current += 1
    setComparing(false)
    setComparison(null)
    setCompareError('')
    setSummary(null)
    setCity('')
    setSheetOpen(false)
    setHomeKey((k) => k + 1)
    navigate('/')
  }

  // The winning branch, or null when no branch carries the whole basket.
  // `?.` throughout: a comparison may arrive with no stores at all.
  const winnerStore =
    comparison?.stores?.find((s) => s.store_id === comparison.winner_store_id) ?? null

  // The product whose flavors are open, from any shelf, search row or basket.
  const [familyOf, setFamilyOf] = useState(null)
  const closeFamily = useCallback(() => setFamilyOf(null), [])

  const { ask, dialog: askDialog } = useAsk()

  // The banner shows until it is answered, and again when asked for in the footer.
  const [consent, setConsent] = useState(readConsent)
  const [consentAgain, setConsentAgain] = useState(false)
  function chooseConsent(choice) {
    saveConsent(choice)
    setConsent(choice)
    setConsentAgain(false)
  }

  // The basket keeps the product, not the price beside it on the day it was added.
  // eslint-disable-next-line no-unused-vars
  function addProduct({ price, ...product }) {
    if (basket.length >= 50 && !basket.some((it) => it.product.id === product.id)) {
      pushToast('הסל מלא', { tone: 'error', detail: 'הסל מוגבל ל-50 מוצרים שונים' })
      return
    }
    setBasket((prev) => {
      const existing = prev.find((it) => it.product.id === product.id)
      if (!existing && prev.length >= 50) return prev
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
    const cartName = await ask({
      title: 'איך לקרוא לסל?',
      detail: 'הסל יחכה לכם בתפריט החשבון.',
      confirm: 'שמירה',
      input: { value: 'קניות לשבת', maxLength: 120 },
    })
    if (!cartName) return // cancelled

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
  }, [ask, auth.token, basket, pushToast])

  async function handleDeleteAccount() {
    const sure = await ask({
      title: 'למחוק את החשבון?',
      detail: 'החשבון וכל הסלים השמורים בו יימחקו, ולא יהיה אפשר לשחזר אותם.',
      confirm: 'מחיקת החשבון',
      danger: true,
    })
    if (!sure) return
    try {
      await deleteAccount(auth.token)
      auth.signOut()
      pushToast('החשבון נמחק', { tone: 'success' })
    } catch (err) {
      if (err.status === 401) {
        auth.signOut()
        pushToast('החשבון לא נמחק', { tone: 'error', detail: 'ההתחברות פגה. התחברו שוב ונסו עוד פעם.' })
      } else {
        pushToast('החשבון לא נמחק', { tone: 'error', detail: 'נסו שוב בעוד רגע.' })
      }
    }
  }

  /**
   * Replace the basket with a saved one.
   *
   * Replace, not merge: "load cart" means "give me that list", and quietly
   * folding it into whatever is already there produces a basket that is
   * neither. The confirm only appears when there is something to lose.
   */
  const handleLoadCart = useCallback(
    async (items, detail) => {
      if (
        basket.length &&
        !(await ask({
          title: 'להחליף את הסל הנוכחי?',
          detail: 'המוצרים שבסל עכשיו יוחלפו בסל השמור.',
          confirm: 'החלפה',
        }))
      )
        return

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
    [ask, basket.length, pushToast],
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
  const clear = async () => {
    const sure = await ask({
      title: 'לרוקן את הסל?',
      detail: 'כל המוצרים יוסרו מהסל.',
      confirm: 'ריקון הסל',
      danger: true,
    })
    if (sure) setBasket([])
  }

  // Swapping in a cheaper substitute keeps the line's quantity and compares
  // again straight away, so the shopper sees the new total without another tap.
  // The flag survives the basket-change effect that clears the old result.
  const [recompare, setRecompare] = useState(false)
  function swapProduct(oldId, product) {
    setBasket((prev) => {
      const old = prev.find((it) => it.product.id === oldId)
      const qty = old?.quantity ?? 1
      const rest = prev.filter((it) => it.product.id !== oldId && it.product.id !== product.id)
      const existing = prev.find((it) => it.product.id === product.id)
      const merged = { product, quantity: qty + (existing?.quantity ?? 0) }
      const at = prev.findIndex((it) => it.product.id === oldId)
      rest.splice(Math.max(0, Math.min(at, rest.length)), 0, merged)
      return rest
    })
    pushToast('המוצר הוחלף', { tone: 'success', detail: product.name })
    setRecompare(true)
  }
  useEffect(() => {
    if (!recompare) return
    setRecompare(false)
    handleCompare()
    // handleCompare reads the latest basket/city from this render.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recompare, basket])

  function compareExactOnly(on) {
    setExactOnly(on)
    setRecompare(true)
  }

  // The example is offered only while the basket is empty, so nothing is lost.
  function tryExample({ city: exampleCity, products }) {
    setBasket(products.map((product) => ({ product, quantity: 1 })))
    setCity(exampleCity)
    setRecompare(true)
    // The button is where the results open, usually below the top of the screen.
    requestAnimationFrame(() => resultsRef.current?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' }))
  }

  // From a branch page: compare the same basket across every branch in its city.
  function compareInCity(storeCity) {
    setCity(storeCity)
    navigate('/')
    setRecompare(true)
  }

  async function handleCompare() {
    if (!basket.length || !city) return
    const run = ++compareRun.current
    const current = () => run === compareRun.current
    setSheetOpen(false)
    // On a phone the results are below the shelves the shopper was browsing;
    // take them there rather than leave a spinner off-screen.
    if (!isLg) {
      requestAnimationFrame(() => resultsRef.current?.scrollIntoView({ behavior: scrollBehavior(), block: 'start' }))
    }
    setComparing(true)
    setCompareError('')
    setComparison(null)
    setSummary(null)
    try {
      const items = basket.map((it) => ({ product_id: it.product.id, quantity: it.quantity }))
      basketSummary(items)
        .then((s) => current() && setSummary(s))
        .catch(() => current() && setSummary(null))
      const result = await compareBasket(city, items, exactOnly)
      if (current()) {
        setComparison(result)
        const best = result.stores.find((s) => s.store_id === result.winner_store_id)
        announce(
          best
            ? `ההשוואה מוכנה. הסל הכי זול: ${chainName(best.chain_id, best.chain_name)}, ${storeLabel(best)}, ${ils.format(best.total)}`
            : 'ההשוואה מוכנה. אף סניף בעיר לא מוכר את כל הסל.',
        )
      }
    } catch (err) {
      if (current()) setCompareError(err.detail || 'ההשוואה נכשלה. נסו שוב בעוד רגע.')
    } finally {
      if (current()) setComparing(false)
    }
  }

  const basketCount = basket.reduce((n, it) => n + it.quantity, 0)
  const saidCount = useRef(basketCount)
  useEffect(() => {
    if (saidCount.current === basketCount) return
    saidCount.current = basketCount
    announce(basketCount === 0 ? 'הסל ריק' : basketCount === 1 ? 'פריט אחד בסל' : `${basketCount} פריטים בסל`)
  }, [basketCount])

  // Swapping a product replaces the results that held the button.
  useFocusRescue(resultsRef, comparing)
  const basketQty = Object.fromEntries(basket.map((it) => [it.product.id, it.quantity]))
  const compareItems = basket.map((it) => ({ product_id: it.product.id, quantity: it.quantity }))

  return (
    <FamilyContext.Provider value={setFamilyOf}>
    <div className="flex min-h-full flex-col">
      <a
        href="#main"
        onClick={(e) => {
          e.preventDefault() // the address bar holds the route
          document.getElementById('main').focus()
        }}
        className="sr-only focus:not-sr-only focus:fixed focus:right-4 focus:top-3 focus:z-[70] focus:rounded-[10px] focus:bg-ink focus:px-4 focus:py-2.5 focus:font-semibold focus:text-white"
      >
        דילוג לתוכן
      </a>

      {(!consent || consentAgain) && (
        <CookieBanner focus={consentAgain} onChoose={chooseConsent} navigate={navigate} />
      )}

      <Header
        navigate={navigate}
        onHome={goHome}
        route={route.name}
        auth={auth}
        onSignInClick={() => setAuthOpen(true)}
        onDeleteAccount={handleDeleteAccount}
        onLoadCart={handleLoadCart}
        ask={ask}
        cartsReloadKey={cartsVersion}
      />

      <main id="main" tabIndex={-1} className="flex flex-1 flex-col outline-none">
      {dataClosed && route.name !== 'legal' && (
        <div className="mx-auto w-full max-w-6xl px-4 pt-6">
          <div role="alert" className="rounded-[var(--radius-card)] border border-alert/30 bg-alert-soft p-4 text-alert">
            <p className="font-semibold">המחירים לא זמינים כרגע</p>
            <p className="mt-1 text-sm">החיפוש וההשוואה יחזרו לעבוד כשהנתונים יהיו זמינים. הסל שלכם נשמר בדפדפן הזה.</p>
          </div>
        </div>
      )}
      {/* Three explicitly-placed areas. The cart sits BETWEEN the search and the
          results in DOM order; from lg it moves into its own column spanning
          both rows, which is what lets it stay beside the results. Below lg it
          is not in the grid at all: it lives in the bottom bar and sheet. */}
      {route.name === 'chains' && <ChainsPage navigate={navigate} />}
      {route.name === 'chain' && <ChainPage chainId={route.chainId} navigate={navigate} />}
      {route.name === 'store' && (
        <StorePage
          storeId={route.storeId}
          basket={basket}
          isLg={isLg}
          navigate={navigate}
          onAdd={addProduct}
          onInc={inc}
          onDec={dec}
          onSetQty={setQty}
          onRemove={remove}
          onCompareCity={compareInCity}
        />
      )}

      {route.name === 'legal' && <LegalPage page={route.page} />}

      {route.name === 'home' && (
      <div
        className={`mx-auto grid w-full max-w-6xl flex-1 gap-x-8 gap-y-6 px-4 pt-8 lg:grid-cols-[minmax(0,1fr)_22rem] ${
          !isLg && basket.length ? 'pb-28' : 'pb-10'
        }`}
      >
        <section className="min-w-0 lg:col-start-1 lg:row-start-1">
          <h1 className="text-[2.5rem] font-light leading-[1.1] tracking-[-0.02em] sm:text-[3.5rem]">
            כמה עולה הסל שלכם?
          </h1>
          <p className="mb-5 mt-3 max-w-[46ch] text-[0.9375rem] leading-relaxed text-ink-soft">
            מוסיפים מוצרים, בוחרים עיר, ורואים באיזה סניף הסל הכי זול ובכמה.
          </p>

          <SearchBar key={homeKey} onAdd={addProduct} onScanClick={openScanner} />
          {!comparison && !comparing && <ChainStrip navigate={navigate} />}
        </section>

        {isLg && (
          <div className="lg:col-start-2 lg:row-span-2 lg:row-start-1">
            <BasketSidebar
            key={homeKey}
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
        )}

        <section ref={resultsRef} tabIndex={-1} aria-label="תוצאות ומוצרים" className="min-w-0 scroll-mt-20 lg:col-start-1 lg:row-start-2">
          {comparing && (
            <CompareLoading city={city} />
          )}

          {compareError && !comparing && (
            <div role="alert" className="mt-8 rounded-[var(--radius-card)] border border-alert/30 bg-alert-soft p-5 text-center text-alert">
              {compareError}
            </div>
          )}

          {comparison && !comparing && (
            <ComparisonTable
              result={comparison}
              // With a product missing from the average, the two are not comparable.
              nationalAverage={summary && summary.priced_count === summary.item_count ? summary.estimated_total : null}
              exactOnly={exactOnly}
              onExactOnly={compareExactOnly}
              extras={
                <Substitutes
                  city={comparison.city}
                  storeId={winnerStore?.store_id ?? null}
                  storeName={winnerStore ? chainName(winnerStore.chain_id, winnerStore.chain_name) : null}
                  items={compareItems}
                  products={basket.map((it) => it.product)}
                  onSwap={swapProduct}
                />
              }
            >
              {/* Itemised receipt for the winning branch: the ranking answers
                  WHERE to shop, this answers WHY it is cheapest. Only with a
                  winner; a partial receipt would mislead. */}
              {winnerStore && <CartBreakdown store={winnerStore} products={comparison.products} />}
            </ComparisonTable>
          )}

          {/* Above the shelves, deliberately: it is the one thing standing
              between the shopper and a result, and below fifty product cards
              it would never be seen. */}
          {isLg && !comparison && !comparing && !compareError && basket.length > 0 && !city && (
            <div className="mt-6 flex items-start gap-3 rounded-[var(--radius-card)] border border-line bg-white p-4">
              <MapPin size={20} className="mt-0.5 shrink-0 text-ink" aria-hidden="true" />
              <div className="min-w-0 flex-1">
                <p className="font-semibold">באיזו עיר אתם קונים?</p>
                <p className="mt-0.5 text-sm text-ink-soft">בחרו עיר בסל, ונשווה את כל הסניפים בה.</p>
              </div>
              <button
                type="button"
                onClick={() => document.getElementById('city-input-aside')?.focus()}
                className="shrink-0 self-center rounded-[8px] bg-ink px-3 py-2 text-sm font-semibold text-white transition-colors hover:bg-ink-soft"
              >
                בחירת עיר
              </button>
            </div>
          )}

          {/* Discovery stays up for the whole browsing session and is replaced
              only once there is a comparison to show, so adding a product never
              makes the shelves vanish under the tap that added it. */}
          {!comparison && !comparing && !compareError && basket.length === 0 && (
            <ExampleBasket onTry={tryExample} />
          )}
          {!comparison && !comparing && !compareError && (
            <DiscoveryView onAdd={addProduct} basketQty={basketQty} />
          )}
        </section>
      </div>
      )}
      </main>

      <footer
        className={`mx-auto w-full max-w-6xl px-4 py-6 text-xs text-mute ${
          !isLg && basket.length && (route.name === 'home' || route.name === 'store') ? 'mb-20' : ''
        }`}
      >
        המחירים מגיעים מהקבצים שרשתות השיווק מפרסמות לפי חוק המזון, ומתעדכנים כל לילה.
        <span className="mt-1 block">Zolt הוא שירות עצמאי, ואינו קשור לרשתות השיווק או פועל מטעמן.</span>
        <nav aria-label="מידע משפטי" className="-mx-2 mt-2 flex flex-wrap">
          {Object.entries(LEGAL_PAGES).map(([page, { title }]) => (
            <a
              key={page}
              href={`/${page}`}
              onClick={(e) => {
                e.preventDefault()
                navigate(`/${page}`)
              }}
              aria-current={route.page === page ? 'page' : undefined}
              className="px-2 py-1.5 font-medium text-ink-soft underline underline-offset-2 transition-colors hover:text-ink"
            >
              {title}
            </a>
          ))}
          <button
            type="button"
            onClick={() => setConsentAgain(true)}
            className="px-2 py-1.5 font-medium text-ink-soft underline underline-offset-2 transition-colors hover:text-ink"
          >
            הגדרות עוגיות
          </button>
        </nav>
      </footer>

      {route.name === 'home' && !isLg && basket.length > 0 && (
        <MobileBasketBar
          count={basketCount}
          city={city}
          ready={Boolean(city)}
          comparing={comparing}
          onOpen={() => setSheetOpen(true)}
          onCompare={handleCompare}
        />
      )}
      {route.name === 'home' && !isLg && (
        <BottomSheet open={sheetOpen} onClose={() => setSheetOpen(false)} label="הסל שלי">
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
            variant="sheet"
          />
        </BottomSheet>
      )}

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

      {familyOf && (
        <ProductFamily
          product={familyOf}
          city={city}
          onAdd={addProduct}
          basketQty={basketQty}
          onClose={closeFamily}
        />
      )}

      <AuthModal
        open={authOpen}
        onClose={() => setAuthOpen(false)}
        onSignIn={auth.signIn}
        onSignUp={auth.signUp}
        onProviderSignIn={auth.signInWithProvider}
        cookiesAllowed={consent === 'all'}
        onAllowCookies={() => chooseConsent('all')}
      />

      {askDialog}

      {/* What lib/announce.js speaks through. */}
      <div id="announcer" data-live role="status" className="sr-only" />

      <ToastStack toasts={toasts} onDismiss={dismissToast} />
    </div>
    </FamilyContext.Provider>
  )
}
