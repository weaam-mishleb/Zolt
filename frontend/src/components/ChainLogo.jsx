import { useState } from 'react'

/**
 * The chain's mark: a small coloured square with its initials, in the chain's
 * own colour where we know it.
 *
 * A chain with a real logo file in `public/chains/` (listed in LOGO_FILES) shows
 * that instead, with the mark as the fallback if it fails to load.
 *
 * The frame is landscape (3:2) rather than square: half the logos are
 * wordmarks ("רמי לוי שיווק השקמה", "King Store") that would shrink to an
 * unreadable strip inside a square. `size` is the frame's height.
 */

// chain_id → { mark, bg, fg? }. Brand colours only where the chain's own
// signage makes them unambiguous; everyone else gets a quiet colour from FALLBACK.
const CHAINS = {
  '7290027600007': { mark: 'ש', bg: '#E30613' }, // שופרסל
  '7290644700005': { mark: 'Y', bg: '#FFD200', fg: '#16213E' }, // yellow
  '7290055700007': { mark: 'C', bg: '#1E4FA1' }, // קרפור
  '7290058197699': { mark: 'גפ' }, // גוד פארם
  '7290492000005': { mark: 'דא', bg: '#2E9B57' }, // דור אלון
  '7290058156016': { mark: 'סס' }, // סופר ספיר
  '7290058140886': { mark: 'רל', bg: '#1F5FAD' }, // רמי לוי
  '7290058160839': { mark: 'נח' }, // נתיב החסד
  '7290058108879': { mark: 'קס' }, // קינג סטור
  '7290058159628': { mark: 'מ' }, // מעיין 2000
  '7290661400001': { mark: 'מה' }, // מחסני השוק
  '7290000000003': { mark: 'סמ' }, // סיטי מרקט
  '7290058173198': { mark: 'זב' }, // זול ובגדול
  '7290696200003': { mark: 'V', bg: '#EE7D31' }, // ויקטורי
  '7290873255550': { mark: 'טט' }, // טיב טעם
  '7290058148776': { mark: 'שה' }, // שוק העיר
  '7290803800003': { mark: 'י' }, // יוחננוף
  '7290058134977': { mark: 'שב' }, // שפע ברכת השם
  '7290058249350': { mark: 'W', bg: '#009DE0' }, // וולט מרקט
  '7290785400000': { mark: 'קט' }, // קשת טעמים
  '7290058177776': { mark: 'סי' }, // סופר יודה
  '7290103152017': { mark: 'אע', bg: '#1E5AA8' }, // אושר עד
  '7290875100001': { mark: 'ב' }, // ברקת
  '7290700100008': { mark: 'חח' }, // חצי חינם
  '7290639000004': { mark: 'S', bg: '#B5261E' }, // סטופמרקט
  '7290526500006': { mark: 'סד' }, // סאלח דבאח
  '7291059100008': { mark: 'פ' }, // פוליצר
  '7290058289400': { mark: 'מי' }, // משנת יוסף
  '5144744100002': { mark: 'מי' }, // משנת יוסף (second id)
  '7290455000004': { mark: 'חכ' }, // ח. כהן
}

// Real logo files, served from public/chains/. Sources: the chain's own site
// (its icon or header logo) or the logo on its Hebrew Wikipedia page. Chains
// missing here publish nothing usable at this size, so they keep the mark.
const LOGO_FILES = {
  '7290027600007': '/chains/shufersal.png',
  '7290058140886': '/chains/rami-levy.png',
  '7290055700007': '/chains/carrefour.png',
  '7290644700005': '/chains/yellow.png',
  '7290696200003': '/chains/victory.svg',
  '7290103152017': '/chains/osher-ad.png',
  '7290803800003': '/chains/yochananof.png',
  '7290700100008': '/chains/hatzi-hinam.png',
  '7290058197699': '/chains/good-pharm.png',
  '7290492000005': '/chains/dor-alon.png',
  '7290058156016': '/chains/super-sapir.png',
  '7290058108879': '/chains/king-store.png',
  '7290058159628': '/chains/maayan-2000.png',
  '7290661400001': '/chains/mahsanei-hashuk.png',
  '7290058173198': '/chains/zol-vebegadol.png',
  '7290058249350': '/chains/wolt.jpg',
  '7290785400000': '/chains/keshet-teamim.png',
  '7290639000004': '/chains/stop-market.png',
}

// Muted, distinct, all readable with white text — and none of them the tag
// yellow, the save green or the alert red, which already mean something here.
const FALLBACK = ['#3F4966', '#5B4B8A', '#2F6F73', '#8A5A2B', '#6B7A2A', '#7A3E5E', '#2D5D8A', '#4E6B4F']

function hash(s) {
  let h = 0
  for (let i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) | 0
  return Math.abs(h)
}

function initials(name = '') {
  const words = name.replace(/[^\p{L}\p{N}\s]/gu, ' ').split(/\s+/).filter(Boolean)
  return words.slice(0, 2).map((w) => w[0]).join('') || '?'
}

export default function ChainLogo({ chainId, name, size = 32, className = '' }) {
  const [broken, setBroken] = useState(false)
  const known = CHAINS[chainId] || {}
  const file = LOGO_FILES[chainId]
  const box = { width: Math.round(size * 1.5), height: size, borderRadius: Math.round(size * 0.24) }

  if (file && !broken) {
    return (
      <img
        src={file}
        alt=""
        aria-hidden="true"
        onError={() => setBroken(true)}
        style={box}
        className={`shrink-0 bg-white object-contain p-[2px] ring-1 ring-line ${className}`}
      />
    )
  }

  const mark = known.mark || initials(name)
  const bg = known.bg || FALLBACK[hash(chainId || name || '') % FALLBACK.length]
  return (
    <span
      aria-hidden="true"
      style={{
        ...box,
        background: bg,
        color: known.fg || '#fff',
        // Two letters need a smaller size than one to sit inside the square.
        fontSize: Math.round(size * (mark.length > 1 ? 0.4 : 0.52)),
      }}
      className={`grid shrink-0 place-items-center font-bold leading-none shadow-[inset_0_0_0_1px_rgba(0,0,0,0.08)] ${className}`}
    >
      {mark}
    </span>
  )
}
