import { useState } from 'react'
import { ChevronDown, ChevronLeft } from 'lucide-react'
import { chainName } from '../utils/chainName.js'
import { storeLabel } from '../utils/storeLabel.js'
import { loadedDay } from '../utils/loadedDay.js'
import ChainLogo from './ChainLogo.jsx'
import Price from './Price.jsx'

const FIRST = 10

/**
 * Every branch in the city, in its true place.
 *
 * The place comes from the server, which ranks all of them; counting the rows on
 * screen once called the 35th branch "sixth". Branches that lack a product are a
 * list of their own, because a partial total beside full ones looks like a bargain.
 */
export default function StoreRanking({ rows, winnerStoreId, onSelect, loadingId }) {
  const complete = rows.filter((s) => s.is_complete)
  const partial = rows.filter((s) => !s.is_complete)
  // Most branches share the day of the last load; one that does not says so itself.
  const latest = rows.map((s) => s.prices_loaded_at).filter(Boolean).sort().at(-1)
  const day = loadedDay(latest)
  const shared = { winnerStoreId, onSelect, loadingId, day }

  return (
    <div className="space-y-6">
      {complete.length > 0 && (
        <Branches
          {...shared}
          id="ranking-title"
          title="דירוג הסניפים בעיר"
          rows={complete}
          first={FIRST}
          more={`הצגת כל ${complete.length} הסניפים`}
        >
          {complete.length === 1
            ? 'סניף אחד מוכר את כל הסל.'
            : `${complete.length} סניפים מוכרים את כל הסל, מהזול ליקר.`}
          {day && ` המחירים נטענו לאתר ב־${day}.`}
        </Branches>
      )}
      {partial.length > 0 && (
        <Branches
          {...shared}
          id="partial-title"
          title="סניפים עם סל חלקי"
          rows={partial}
          first={complete.length ? 3 : FIRST}
          more={`הצגת כל ${partial.length} הסניפים`}
        >
          {partial.length === 1 ? 'בסניף אחד חסר חלק מהסל.' : `ב־${partial.length} סניפים חסר חלק מהסל.`} הסכום
          הוא רק של מה שנמכר שם, ולכן הם לא בדירוג.
          {!complete.length && day && ` המחירים נטענו לאתר ב־${day}.`}
        </Branches>
      )}
    </div>
  )
}

function Branches({ id, title, rows, first, more, children, winnerStoreId, onSelect, loadingId, day }) {
  const [all, setAll] = useState(false)
  const folds = rows.length > first + 2        // a button is not worth one or two rows
  const shown = all || !folds ? rows : rows.slice(0, first)
  const max = Math.max(...rows.map((s) => s.total || 0), 1)

  return (
    <section aria-labelledby={id}>
      <h3 id={id} className="text-sm font-semibold text-ink-soft">
        {title}
      </h3>
      <p className="mb-2 mt-0.5 text-[0.8125rem] text-mute">{children}</p>
      <div className="overflow-hidden rounded-[var(--radius-card)] border border-line bg-white">
        <ol id={`${id}-list`}>
          {shown.map((s) => (
            <Branch
              key={s.store_id}
              s={s}
              isWinner={s.store_id === winnerStoreId}
              share={s.total / max}
              loading={s.store_id === loadingId}
              otherDay={loadedDay(s.prices_loaded_at) !== day ? loadedDay(s.prices_loaded_at) : null}
              onSelect={onSelect}
            />
          ))}
        </ol>
        {folds && (
          <button
            type="button"
            aria-expanded={all}
            aria-controls={`${id}-list`}
            onClick={() => setAll((v) => !v)}
            className="flex w-full items-center justify-center gap-1.5 bg-wash/60 px-4 py-3 text-sm font-semibold text-ink transition-colors hover:bg-wash"
          >
            {all ? 'הצגת פחות סניפים' : more}
            <ChevronDown size={16} aria-hidden="true" className={`transition-transform ${all ? 'rotate-180' : ''}`} />
          </button>
        )}
      </div>
    </section>
  )
}

function Branch({ s, isWinner, share, loading, otherDay, onSelect }) {
  const complete = s.is_complete
  const notes = [
    s.similar_count > 0 && (s.similar_count === 1 ? 'כולל מוצר דומה אחד' : `כולל ${s.similar_count} מוצרים דומים`),
    otherDay && `מחירים מ־${otherDay}`,
    loading && 'טוען את המחירים…',
  ].filter(Boolean)

  return (
    <li className="border-b border-line">
      <button
        type="button"
        onClick={() => onSelect?.(s.store_id)}
        className="group grid w-full grid-cols-[2rem_1fr_auto_1rem] items-center gap-x-3 px-3 py-3 text-right transition-colors hover:bg-wash sm:px-4"
      >
        <span
          className={`num grid h-7 min-w-7 place-items-center rounded-full text-sm font-bold ${
            isWinner ? 'bg-tag text-ink' : complete ? 'bg-wash text-ink-soft' : 'bg-alert-soft text-alert'
          }`}
        >
          <span className="sr-only">{complete ? 'מקום ' : 'סכום חלקי'}</span>
          {complete ? s.rank : <span aria-hidden="true">!</span>}
        </span>

        <span className="flex min-w-0 items-start gap-2.5">
          <ChainLogo chainId={s.chain_id} name={chainName(s.chain_id, s.chain_name)} size={32} className="mt-0.5" />
          <span className="min-w-0 flex-1">
            <span className="block break-words font-semibold leading-tight">{chainName(s.chain_id, s.chain_name)}</span>
            <span className="block break-words text-[0.8125rem] text-mute">
              {storeLabel(s)}
              {s.address ? `, ${s.address}` : ''}
            </span>
            {notes.length > 0 && <span className="block text-xs text-ink-soft">{notes.join(', ')}</span>}
            <span className="mt-1.5 flex items-center gap-2">
              <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-wash">
                <span
                  className={`block h-full rounded-full ${
                    isWinner ? 'bg-ink' : complete ? 'bg-ink/35' : 'bg-alert/40'
                  }`}
                  style={{ width: `${Math.max(6, share * 100)}%` }}
                />
              </span>
              {!complete ? (
                <span className="shrink-0 text-xs font-semibold text-alert">
                  {s.missing_count === 1 ? 'חסר מוצר' : `חסרים ${s.missing_count}`}
                </span>
              ) : s.pct_above_cheapest > 0 ? (
                <span dir="ltr" className="num shrink-0 text-xs font-semibold text-alert">
                  +{s.pct_above_cheapest}%
                  <span className="sr-only" dir="rtl"> יותר מהזול</span>
                </span>
              ) : null}
            </span>
          </span>
        </span>

        <Price
          value={s.total}
          className={`text-lg font-bold ${complete ? '' : 'text-mute'}`}
          agorotClassName="text-[0.6em]"
        />
        <ChevronLeft
          size={16}
          aria-hidden="true"
          className="text-mute transition-transform group-hover:-translate-x-0.5"
        />
      </button>
    </li>
  )
}
