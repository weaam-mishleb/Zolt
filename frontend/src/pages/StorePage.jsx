import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, Check, Minus, Plus, Search, ShoppingBasket, X } from 'lucide-react'
import { basketAtStore, getStore, searchStoreProducts } from '../api'
import ChainLogo from '../components/ChainLogo.jsx'
import Price, { ils } from '../components/Price.jsx'
import MatchNote from '../components/MatchNote.jsx'
import ProductImage from '../components/ProductImage.jsx'
import { QuantityInput } from '../components/BasketSidebar.jsx'
import { BottomSheet } from '../components/MobileBasketBar.jsx'
import { useDebounce } from '../hooks/useDebounce'
import { chainName } from '../utils/chainName.js'
import { storeLabel } from '../utils/storeLabel.js'
import { announce } from '../lib/announce'
import { usePageTitle } from '../hooks/usePageTitle'
import { useOpenFamily } from '../hooks/useOpenFamily'
import { useFocusRescue } from '../hooks/useFocusRescue'

/**
 * One branch: search what it sells at its own prices, and see what the whole
 * basket costs there.
 *
 * The basket is the same one the home page compares, so anything added here is
 * still there for a city-wide comparison, and the other way round. It is priced
 * with the same matching and promotions as the comparison, so the two pages
 * never disagree about what a branch charges.
 */
export default function StorePage({ storeId, basket, isLg, navigate, onAdd, onInc, onDec, onSetQty, onRemove, onCompareCity }) {
  const [store, setStore] = useState(null)
  const [storeError, setStoreError] = useState(false)
  const [priced, setPriced] = useState(null)
  const [pricing, setPricing] = useState(false)
  const [priceError, setPriceError] = useState(false)
  const [sheetOpen, setSheetOpen] = useState(false)

  useEffect(() => {
    setStore(null)
    setStoreError(false)
    getStore(storeId)
      .then((s) => {
        setStore(s)
        announce(`${chainName(s.chain_id, s.chain_name)}, ${storeLabel(s)}`)
      })
      .catch(() => setStoreError(true))
  }, [storeId])

  usePageTitle(
    store ? `${chainName(store.chain_id, store.chain_name)}, ${storeLabel(store)}` : storeError ? 'הסניף לא נמצא' : null,
  )

  // Re-price whenever the basket changes, after the taps settle.
  const items = useMemo(
    () => basket.map((it) => ({ product_id: it.product.id, quantity: it.quantity })),
    [basket],
  )
  const settled = useDebounce(items, 350)
  useEffect(() => {
    if (!settled.length) {
      setPriced(null)
      return
    }
    let active = true
    setPricing(true)
    setPriceError(false)
    basketAtStore(storeId, settled)
      .then((r) => active && setPriced(r.stores?.[0] ?? { items: [], total: 0, missing_product_ids: settled.map((i) => i.product_id) }))
      .catch(() => active && setPriceError(true))
      .finally(() => active && setPricing(false))
    return () => {
      active = false
    }
  }, [storeId, settled])

  const basketQty = Object.fromEntries(basket.map((it) => [it.product.id, it.quantity]))
  const count = basket.reduce((n, it) => n + it.quantity, 0)

  if (storeError) {
    return (
      <div className="mx-auto w-full max-w-3xl flex-1 px-4 pt-10">
        <h1 className="text-[1.9rem] font-light leading-tight">הסניף לא נמצא</h1>
        <p role="alert" className="mt-2 text-alert">ייתכן שהוא נסגר או שהרשת כבר לא מפרסמת את המחירים שלו.</p>
        <button type="button" onClick={() => navigate('/chains')} className="mt-4 font-semibold text-ink underline">
          לכל הרשתות
        </button>
      </div>
    )
  }

  const basketPanel = (
    <StoreBasket
      store={store}
      basket={basket}
      priced={priced}
      pricing={pricing}
      priceError={priceError}
      onInc={onInc}
      onDec={onDec}
      onSetQty={onSetQty}
      onRemove={onRemove}
      onCompareCity={onCompareCity}
    />
  )

  return (
    <>
      <div
        className={`mx-auto grid w-full max-w-6xl flex-1 gap-x-8 gap-y-6 px-4 pt-6 lg:grid-cols-[minmax(0,1fr)_22rem] ${
          !isLg && basket.length ? 'pb-28' : 'pb-10'
        }`}
      >
        <section className="min-w-0">
          {store && (
            <a
              href={`/chains/${store.chain_id}`}
              onClick={(e) => {
                e.preventDefault()
                navigate(`/chains/${store.chain_id}`)
              }}
              className="inline-flex items-center gap-1.5 text-sm font-medium text-ink-soft hover:text-ink"
            >
              <ArrowRight size={16} aria-hidden="true" />
              סניף אחר של {chainName(store.chain_id, store.chain_name)}
            </a>
          )}

          <div className="mt-4 flex items-center gap-4">
            {store ? (
              <ChainLogo chainId={store.chain_id} name={store.chain_name} size={52} />
            ) : (
              <span className="h-[52px] w-[78px] animate-pulse rounded-xl bg-white" />
            )}
            <div className="min-w-0">
              <h1 className="break-words text-[1.9rem] font-light leading-tight tracking-[-0.01em] sm:text-[2.25rem]">
                {store ? chainName(store.chain_id, store.chain_name) : <span className="sr-only">טוען את הסניף…</span>}
              </h1>
              {store && (
                <p className="break-words text-[0.9375rem] text-ink-soft">
                  {storeLabel(store)}
                  {store.address ? `, ${store.address}` : ''}
                  {store.city && !storeLabel(store).includes(store.city) ? `, ${store.city}` : ''}
                </p>
              )}
            </div>
          </div>

          <StoreSearch storeId={storeId} basketQty={basketQty} onAdd={onAdd} />
        </section>

        {isLg && <div className="lg:sticky lg:top-20 lg:self-start">{basketPanel}</div>}
      </div>

      {!isLg && basket.length > 0 && (
        <div className="pb-safe fixed inset-x-0 bottom-0 z-40 border-t border-line bg-white/95 shadow-[0_-10px_30px_-18px_rgba(22,33,62,0.35)] backdrop-blur-md">
          <button
            type="button"
            onClick={() => setSheetOpen(true)}
            aria-haspopup="dialog"
            className="mx-auto flex w-full max-w-6xl items-center gap-3 px-4 py-2.5 text-right"
          >
            <span className="relative grid h-10 w-10 shrink-0 place-items-center rounded-full bg-wash text-ink">
              <ShoppingBasket size={20} aria-hidden="true" />
              <span className="num absolute -left-1 -top-1 grid h-5 min-w-5 place-items-center rounded-full bg-ink px-1 text-[0.6875rem] font-semibold text-white">
                {count}
              </span>
            </span>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold leading-tight">הסל בסניף הזה</span>
              <span className="block break-words text-[0.8125rem] text-ink-soft">
                {!priced?.missing_count
                  ? 'הקישו לפירוט'
                  : priced.missing_count === 1
                    ? 'מוצר אחד לא נמכר כאן'
                    : `${priced.missing_count} מוצרים לא נמכרים כאן`}
              </span>
            </span>
            <span className="shrink-0 rounded-[8px] bg-tag px-3 py-1.5 shadow-[0_2px_0_var(--color-tag-deep)]">
              {pricing || !priced ? (
                <span className="text-sm font-semibold">מחשב…</span>
              ) : (
                <Price value={priced.total} className="font-price text-[1.6rem] font-bold" agorotClassName="text-[0.45em] ms-[0.06em]" />
              )}
            </span>
          </button>
        </div>
      )}
      {!isLg && (
        <BottomSheet open={sheetOpen} onClose={() => setSheetOpen(false)} label="הסל בסניף הזה">
          {basketPanel}
        </BottomSheet>
      )}
    </>
  )
}

function sizeLabel(p) {
  const q = p.quantity != null ? parseFloat(p.quantity) : null
  const qty = q && q > 0 ? (Number.isInteger(q) ? String(q) : q.toFixed(1)) : ''
  return [qty, p.unit_qty || ''].filter(Boolean).join(' ').trim() || null
}

/** Search limited to what this branch sells, each result with its shelf price. */
function StoreSearch({ storeId, basketQty, onAdd }) {
  const openFamily = useOpenFamily()
  const [query, setQuery] = useState('')
  const [results, setResults] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(false)
  const term = useDebounce(query, 300).trim()

  useEffect(() => {
    if (term.length < 2) {
      setResults(null)
      return
    }
    let active = true
    setLoading(true)
    setError(false)
    searchStoreProducts(storeId, term, 20)
      .then((r) => {
        if (!active) return
        setResults(r)
        announce(r.length === 0 ? 'הסניף לא מוכר מוצר בשם הזה' : r.length === 1 ? 'נמצא מוצר אחד' : `נמצאו ${r.length} מוצרים`)
      })
      .catch(() => active && setError(true))
      .finally(() => active && setLoading(false))
    return () => {
      active = false
    }
  }, [storeId, term])

  return (
    <div className="mt-6">
      <div className="relative">
        <Search size={20} aria-hidden="true" className="pointer-events-none absolute inset-y-0 right-4 my-auto text-mute" />
        <input
          type="search"
          name="store-search"
          autoComplete="off"
          autoCorrect="off"
          spellCheck={false}
          data-1p-ignore
          data-lpignore="true"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="מה מחפשים בסניף?"
          aria-label="חיפוש מוצר בסניף"
          enterKeyHint="search"
          className="w-full rounded-[var(--radius-card)] border-2 border-ink bg-white py-3.5 pr-12 pl-4 text-lg outline-none transition placeholder:text-mute focus:shadow-[0_0_0_4px_rgba(22,33,62,0.12)]"
        />
        {loading && <span className="absolute inset-y-0 left-4 flex items-center text-sm text-mute">מחפש…</span>}
      </div>

      {!results && !error && (
        <p className="mt-4 text-sm text-ink-soft">כל מוצר שמופיע כאן נמכר בסניף, במחיר שלו בסניף.</p>
      )}
      {error && <p role="alert" className="mt-4 text-sm text-alert">החיפוש נכשל. נסו שוב.</p>}
      {results && results.length === 0 && <p className="mt-4 text-ink-soft">הסניף לא מוכר מוצר בשם הזה.</p>}

      {results && results.length > 0 && (
        <ul className="mt-4 overflow-hidden rounded-[var(--radius-card)] border border-line bg-white">
          {results.map((p) => {
            const inBasket = basketQty[p.id]
            return (
              <li key={p.id} className="flex flex-wrap items-center gap-3 border-b border-line px-3 py-2.5 last:border-b-0 sm:px-4">
                <button
                  type="button"
                  onClick={() => openFamily(p)}
                  aria-haspopup="dialog"
                  className="group flex min-w-[10rem] flex-1 items-center gap-3 rounded-[8px] text-right"
                >
                <ProductImage
                  barcode={p.barcode}
                  name={p.name}
                  manufacturer={p.manufacturer}
                  unitOfMeasure={p.unit_of_measure}
                  isWeighted={p.is_weighted}
                  size="sm"
                  className="ring-1 ring-line"
                />
                <span className="min-w-0 flex-1">
                  <span className="block break-words font-medium leading-snug group-hover:underline">{p.name}</span>
                  <span className="flex flex-wrap gap-x-2.5 text-xs text-mute">
                    {p.manufacturer && <span>{p.manufacturer}</span>}
                    {sizeLabel(p) && <span className="num">{sizeLabel(p)}</span>}
                    {p.is_weighted ? <span>לק״ג</span> : null}
                    <span className="font-medium text-ink underline underline-offset-2">מוצרים דומים</span>
                  </span>
                </span>
                </button>
                <Price value={p.price} className="font-price ms-auto shrink-0 text-[1.35rem] font-bold" agorotClassName="text-[0.5em] ms-[0.05em]" />
                <button
                  type="button"
                  onClick={() => onAdd(p)}
                  aria-label={inBasket ? `בסל ${inBasket}, הוספת עוד ${p.name}` : `הוספה לסל: ${p.name}`}
                  className={`flex shrink-0 items-center gap-1 rounded-[8px] border px-2.5 py-1.5 text-xs font-semibold transition-colors ${
                    inBasket ? 'border-ink bg-ink text-white hover:bg-ink-soft' : 'border-ink text-ink hover:bg-ink hover:text-white'
                  }`}
                >
                  {inBasket ? <Check size={13} aria-hidden="true" /> : <Plus size={13} aria-hidden="true" />}
                  {inBasket ? `בסל ${inBasket}` : 'הוספה'}
                </button>
              </li>
            )
          })}
        </ul>
      )}
    </div>
  )
}

/** The basket, line by line at this branch's prices, with the total on a tag. */
function StoreBasket({ store, basket, priced, pricing, priceError, onInc, onDec, onSetQty, onRemove, onCompareCity }) {
  const lineFor = Object.fromEntries((priced?.items ?? []).map((i) => [i.product_id, i]))
  const missing = new Set(priced?.missing_product_ids ?? [])
  const titleRef = useRef(null)
  useFocusRescue(titleRef, basket.length)
  const savings = (priced?.items ?? []).reduce(
    (s, i) => s + (i.original_line_total != null && i.line_total != null ? i.original_line_total - i.line_total : 0),
    0,
  )

  return (
    <div className="rounded-[var(--radius-card)] border border-line bg-white p-5">
      <div className="mb-3 flex items-baseline justify-between">
        <h2 ref={titleRef} tabIndex={-1} className="text-lg font-bold">הסל בסניף הזה</h2>
        <span className="num text-sm text-mute">{basket.length ? `${basket.length} מוצרים` : 'ריק'}</span>
      </div>

      {basket.length === 0 ? (
        <div className="flex flex-col items-center rounded-[10px] border border-dashed border-line px-4 py-7 text-center">
          <ShoppingBasket size={28} strokeWidth={1.6} className="text-mute" aria-hidden="true" />
          <p className="mt-2 text-sm text-ink-soft">חפשו מוצר בסניף והוסיפו אותו, והמחיר שלו כאן יופיע בסל.</p>
        </div>
      ) : (
        <>
          <ul className="divide-y divide-line border-y border-line">
            {basket.map(({ product, quantity }) => {
              const line = lineFor[product.id]
              const absent = missing.has(product.id)
              return (
                <li key={product.id} className="py-2.5">
                  <div className="flex items-start gap-2">
                    <span className={`min-w-0 flex-1 break-words text-sm leading-snug ${absent ? 'text-mute' : ''}`}>
                      {product.name}
                      <MatchNote item={line} className="mt-0.5" />
                    </span>
                    <span className="shrink-0 text-left text-sm">
                      {absent ? (
                        <span className="text-xs font-semibold text-alert">לא נמכר כאן</span>
                      ) : line?.line_total != null ? (
                        <>
                          <span className="num font-semibold">{ils.format(line.line_total)}</span>
                          {line.original_line_total != null && line.original_line_total > line.line_total && (
                            <span className="num block text-xs text-mute line-through">
                              <span className="sr-only">מחיר מקורי </span>
                              {ils.format(line.original_line_total)}
                            </span>
                          )}
                        </>
                      ) : (
                        <span className="inline-block h-4 w-12 animate-pulse rounded bg-wash" />
                      )}
                    </span>
                  </div>
                  <div className="mt-1.5 flex items-center gap-2">
                    <div className="flex items-center rounded-full border border-line bg-white">
                      <button
                        type="button"
                        onClick={() => onDec(product.id)}
                        aria-label={quantity > 1 ? `פחות ${product.name}` : `הסרת ${product.name}`}
                        className="grid h-7 w-7 place-items-center rounded-full text-ink-soft hover:bg-wash"
                      >
                        <Minus size={13} aria-hidden="true" />
                      </button>
                      <QuantityInput name={product.name} value={quantity} onChange={(n) => onSetQty(product.id, n)} />
                      <button
                        type="button"
                        onClick={() => onInc(product.id)}
                        aria-label={`עוד ${product.name}`}
                        className="grid h-7 w-7 place-items-center rounded-full text-ink hover:bg-wash"
                      >
                        <Plus size={13} aria-hidden="true" />
                      </button>
                    </div>
                    {line?.unit_price != null && quantity > 1 && (
                      <span className="num text-xs text-mute">{ils.format(line.unit_price)} ליחידה</span>
                    )}
                    <button
                      type="button"
                      onClick={() => onRemove(product.id)}
                      aria-label={`הסרת ${product.name}`}
                      className="ms-auto grid h-7 w-7 place-items-center rounded-full text-mute hover:bg-alert-soft hover:text-alert"
                    >
                      <X size={14} aria-hidden="true" />
                    </button>
                  </div>
                </li>
              )
            })}
          </ul>

          <div className="mt-4 rounded-[var(--radius-tag)] bg-tag px-4 pb-3 pt-2.5 shadow-[0_2px_0_var(--color-tag-deep)]">
            <div className="flex items-end justify-between gap-3">
              <span className="pb-1.5 text-sm font-semibold">
                {missing.size ? 'סה״כ למה שנמכר כאן' : 'סה״כ בסניף'}
              </span>
              {priceError ? (
                <span className="pb-1.5 text-sm font-semibold text-alert">החישוב נכשל</span>
              ) : pricing || !priced ? (
                <span className="pb-1.5 text-sm font-semibold">מחשב…</span>
              ) : (
                <Price value={priced.total} srLabel="סך הכל" className="font-price text-[2.6rem] font-bold" agorotClassName="text-[0.42em] ms-[0.08em]" />
              )}
            </div>
            {savings > 0.005 && !pricing && (
              <p className="text-[0.8125rem] font-semibold text-save">כולל {ils.format(savings)} הנחת מבצעים</p>
            )}
          </div>

          {missing.size > 0 && !pricing && (
            <p className="mt-2 text-[0.8125rem] text-alert">
              {missing.size === 1 ? 'מוצר אחד בסל לא נמכר בסניף הזה.' : `${missing.size} מוצרים בסל לא נמכרים בסניף הזה.`}
            </p>
          )}

          {store?.city && (
            <button
              type="button"
              onClick={() => onCompareCity(store.city)}
              className="mt-4 w-full rounded-[10px] border border-ink py-3 font-semibold text-ink transition-colors hover:bg-ink hover:text-white"
            >
              השוואה לכל הסניפים ב{store.city}
            </button>
          )}
        </>
      )}
    </div>
  )
}
