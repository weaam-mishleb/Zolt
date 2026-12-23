import { useEffect, useState } from 'react'
import { getExample } from '../api'
import Price, { ils } from './Price.jsx'
import ProductImage from './ProductImage.jsx'
import { chainName } from '../utils/chainName.js'
import { storeLabel } from '../utils/storeLabel.js'

/**
 * What the site does, before the shopper has done anything: ten everyday
 * products, and what the same ten cost in the cheapest branch and in the
 * dearest one. One tap puts them in the basket and shows the full comparison.
 *
 * The numbers come from the comparison itself. With too little data the
 * server sends nothing and the section is not there.
 */
export default function ExampleBasket({ onTry }) {
  const [example, setExample] = useState(undefined)
  useEffect(() => {
    let active = true
    getExample()
      .then((found) => active && setExample(found))
      .catch(() => active && setExample(null))
    return () => {
      active = false
    }
  }, [])

  if (example === undefined) {
    return <div className="mt-2 h-[21rem] animate-pulse rounded-[var(--radius-card)] bg-wash sm:h-[18.5rem]" aria-hidden="true" />
  }
  if (!example) return null

  const { city, products, branches, cheapest, dearest_total: dearest } = example
  const gap = dearest - cheapest.total

  return (
    <section aria-labelledby="example-basket" className="mt-2 rounded-[var(--radius-card)] border border-line bg-white p-4 sm:p-5">
      <h2 id="example-basket" className="text-lg font-semibold leading-snug">
        אותם {products.length} מוצרים, הפרש של <span className="num">{ils.format(gap)}</span>
      </h2>
      <p className="mt-0.5 text-sm text-ink-soft">
        סל לדוגמה ב{city}, לפי המחירים האחרונים שפרסמו <span className="num">{branches}</span> סניפים שמוכרים את כולו.
      </p>

      <ul className="mt-3 flex flex-wrap gap-1.5">
        {products.map((p) => (
          <li key={p.id} title={p.name}>
            <ProductImage
              barcode={p.barcode}
              name={p.name}
              manufacturer={p.manufacturer}
              unitOfMeasure={p.unit_of_measure}
              isWeighted={p.is_weighted}
              size="sm"
              className="ring-1 ring-line"
            />
            <span className="sr-only">{p.name}</span>
          </li>
        ))}
      </ul>

      <dl className="mt-4 space-y-2.5">
        <Row
          label="בסניף הכי זול"
          detail={`${chainName(cheapest.chain_id, cheapest.chain_name)}, ${storeLabel(cheapest)}`}
          total={cheapest.total}
          share={cheapest.total / dearest}
          best
        />
        <Row label="בסניף הכי יקר" total={dearest} share={1} />
      </dl>

      <button
        type="button"
        onClick={() => onTry(example)}
        className="mt-4 w-full rounded-[10px] bg-ink px-4 py-2.5 text-sm font-semibold text-white transition-colors hover:bg-ink-soft sm:w-auto"
      >
        השוואת הסל הזה
      </button>
    </section>
  )
}

function Row({ label, detail, total, share, best = false }) {
  return (
    <div>
      <div className="flex items-end justify-between gap-3">
        <dt className="min-w-0 text-sm">
          <span className="font-semibold">{label}</span>
          {detail && <span className="block break-words text-xs text-ink-soft">{detail}</span>}
        </dt>
        <dd className="shrink-0">
          <Price value={total} className="font-price text-[1.7rem] font-bold" agorotClassName="text-[0.45em] ms-[0.06em]" />
        </dd>
      </div>
      <div className="mt-1 h-2 rounded-full bg-wash" aria-hidden="true">
        <div className={`h-full rounded-full ${best ? 'bg-tag' : 'bg-ink/35'}`} style={{ width: `${share * 100}%` }} />
      </div>
    </div>
  )
}
