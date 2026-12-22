import { useEffect, useState } from 'react'
import { usePageTitle } from '../hooks/usePageTitle'
import { adminLogin, getEtlJobs, getEtlStatus, getSchedulerStatus, runEtl } from '../api'

const TOKEN_KEY = 'zolt.admin.token'

export default function AdminPage() {
  usePageTitle('ניהול')
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) || '')

  if (!token) {
    return <LoginCard onToken={(t) => { sessionStorage.setItem(TOKEN_KEY, t); setToken(t) }} />
  }
  return <Dashboard token={token} onLogout={() => { sessionStorage.removeItem(TOKEN_KEY); setToken('') }} />
}

function Shell({ children }) {
  return (
    <div className="min-h-full bg-gradient-to-b from-slate-50 via-white to-emerald-50/40">
      <header className="border-b border-slate-200/70 bg-white/70 backdrop-blur-xl">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3">
          <a href="/" className="flex items-center gap-3">
            <span className="grid h-9 w-9 place-items-center rounded-2xl bg-gradient-to-br from-emerald-700 to-teal-800 text-lg font-black text-white shadow-lg shadow-emerald-600/25">
              Z
            </span>
            <div className="leading-tight">
              <h1 className="font-black text-slate-800">Zolt · ניהול</h1>
              <p className="text-xs text-slate-600">לוח בקרה</p>
            </div>
          </a>
          <a href="/" className="text-sm text-slate-600 transition hover:text-emerald-800">→ חזרה לאתר</a>
        </div>
      </header>
      <main className="mx-auto max-w-3xl px-4 py-10">{children}</main>
    </div>
  )
}

function LoginCard({ onToken }) {
  const [username, setUsername] = useState('admin')
  const [password, setPassword] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  async function submit(e) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const { access_token } = await adminLogin(username, password)
      onToken(access_token)
    } catch (err) {
      setError(
        err.status === 401
          ? 'שם משתמש או סיסמה שגויים'
          : (err.status === 429 && err.detail) || 'התחברות נכשלה — האם השרת פעיל?',
      )
    } finally {
      setBusy(false)
    }
  }

  return (
    <Shell>
      <div className="animate-in mx-auto max-w-sm rounded-3xl border border-slate-200/70 bg-white p-8 shadow-xl shadow-slate-900/5">
        <div className="mb-6 text-center">
          <div className="text-3xl" aria-hidden="true">🔒</div>
          <h2 className="mt-2 text-xl font-black text-slate-800">כניסת מנהל</h2>
          <p className="text-sm text-slate-600">נדרשת הזדהות כדי להמשיך</p>
        </div>
        <form onSubmit={submit} className="space-y-3">
          <input
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            aria-label="שם משתמש"
            autoComplete="username"
            placeholder="שם משתמש"
            className="w-full rounded-2xl border border-slate-200 px-4 py-2.5 outline-none transition focus:border-emerald-400 focus:ring-4 focus:ring-emerald-100"
          />
          <input
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            aria-label="סיסמה"
            autoComplete="current-password"
            placeholder="סיסמה"
            className="w-full rounded-2xl border border-slate-200 px-4 py-2.5 outline-none transition focus:border-emerald-400 focus:ring-4 focus:ring-emerald-100"
          />
          {error && <p role="alert" className="rounded-xl bg-rose-50 p-2 text-center text-sm text-rose-700">{error}</p>}
          <button
            disabled={busy || !password}
            className="w-full rounded-2xl bg-gradient-to-l from-emerald-800 to-teal-700 py-3 font-bold text-white shadow-lg shadow-emerald-600/25 transition hover:-translate-y-0.5 disabled:translate-y-0 disabled:cursor-not-allowed disabled:from-slate-300 disabled:to-slate-300 disabled:shadow-none"
          >
            {busy ? 'מתחבר…' : 'התחבר'}
          </button>
        </form>
      </div>
    </Shell>
  )
}

function Dashboard({ token, onLogout }) {
  const [sched, setSched] = useState(null)
  const [etl, setEtl] = useState(null)
  const [jobs, setJobs] = useState([])
  const [full, setFull] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const loadStatus = () => {
    getSchedulerStatus(token).then(setSched).catch(() => {})
    getEtlStatus(token).then(setEtl).catch((e) => e.status === 401 && onLogout())
    getEtlJobs(token).then((r) => setJobs(r.jobs || [])).catch(() => {})
  }

  useEffect(loadStatus, []) // eslint-disable-line react-hooks/exhaustive-deps

  // poll while an ETL run is in progress; refresh the history when it ends
  useEffect(() => {
    if (!etl?.running) {
      getEtlJobs(token).then((r) => setJobs(r.jobs || [])).catch(() => {})
      return
    }
    const id = setInterval(() => getEtlStatus(token).then(setEtl).catch(() => {}), 3000)
    return () => clearInterval(id)
  }, [etl?.running, token])

  async function handleRun() {
    setMsg('')
    setErr('')
    try {
      const r = await runEtl(token, full)
      setMsg(r.mode === 'github' ? 'הריצה שוגרה ל-GitHub Actions ☁️' : r.message || 'ה-ETL הופעל ברקע')
      setTimeout(loadStatus, 800)
    } catch (e) {
      setErr(
        e.status === 409 ? 'ETL כבר רץ כעת'
        : e.status === 502 ? 'שיגור ה-Workflow נכשל — בדקו את הגדרות GH_PAT / GH_REPO'
        : 'ההפעלה נכשלה'
      )
    }
  }

  const running = etl?.running
  const pct = typeof etl?.progress === 'number' ? etl.progress : null
  const statusMeta = {
    queued:  { label: 'ממתין ל-Runner של GitHub…', color: 'text-amber-800' },
    running: { label: 'רץ כעת',                    color: 'text-amber-800' },
    success: { label: 'הסתיים בהצלחה',             color: 'text-emerald-800' },
    failed:  { label: 'נכשל',                      color: 'text-rose-700' },
    stale:   { label: 'הריצה נתקעה (אין עדכון)',   color: 'text-rose-700' },
  }[etl?.status] || { label: '—', color: 'text-slate-600' }

  return (
    <Shell>
      <div className="mb-6 flex items-center justify-between">
        <h2 className="text-2xl font-black text-slate-800">לוח בקרה</h2>
        <button onClick={onLogout} className="text-sm text-slate-600 transition hover:text-rose-700">
          התנתק
        </button>
      </div>

      <div className="grid gap-5 sm:grid-cols-2">
        {/* Manual ETL */}
        <div className="animate-in rounded-3xl border border-slate-200/70 bg-white p-6 shadow-xl shadow-slate-900/5">
          <h3 className="flex items-center gap-2 text-lg font-bold text-slate-800">⚙️ הרצת ETL ידנית</h3>
          <p className="mt-1 text-sm text-slate-600">
            משגר את תהליך הטעינה ל-GitHub Actions ומעדכן את בסיס הנתונים בענן
            (בסביבת פיתוח — רץ מקומית).
          </p>

          <label className="mt-4 flex items-center gap-2 text-sm text-slate-600">
            <input
              type="checkbox"
              checked={full}
              onChange={(e) => setFull(e.target.checked)}
              className="h-4 w-4 rounded accent-emerald-600"
            />
            קטלוג מלא (איטי יותר, נתונים מלאים)
          </label>

          <button
            onClick={handleRun}
            disabled={running}
            className="mt-4 w-full rounded-2xl bg-gradient-to-l from-emerald-800 to-teal-700 py-3 font-bold text-white shadow-lg shadow-emerald-600/25 transition hover:-translate-y-0.5 disabled:translate-y-0 disabled:cursor-not-allowed disabled:from-slate-300 disabled:to-slate-300 disabled:shadow-none"
          >
            {running ? (pct !== null && etl.status === 'running' ? `ה-ETL רץ… ${pct}%` : 'ה-ETL רץ…') : 'הרץ ETL עכשיו'}
          </button>

          {msg && <p role="status" className="mt-3 rounded-xl bg-emerald-50 p-2 text-center text-sm text-emerald-800">{msg}</p>}
          {err && <p role="alert" className="mt-3 rounded-xl bg-rose-50 p-2 text-center text-sm text-rose-700">{err}</p>}

          {etl && (etl.status !== 'idle' || running) && (
            <div className="mt-4 rounded-2xl bg-slate-50 p-3 text-xs text-slate-600">
              <div className="flex items-center justify-between">
                <span>
                  סטטוס: <span className={`font-semibold ${statusMeta.color}`}>{statusMeta.label}</span>
                </span>
                {pct !== null && running && <span className="font-bold text-slate-600">{pct}%</span>}
              </div>

              {etl.phase && running && <div className="mt-1 text-slate-600">{etl.phase}</div>}

              {pct !== null && (running || etl.status === 'success') && (
                <div className="mt-2 h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
                  <div
                    className={`h-full rounded-full transition-all duration-700 ease-out ${
                      etl.status === 'queued'
                        ? 'animate-pulse bg-amber-400'
                        : etl.status === 'success'
                          ? 'bg-emerald-500'
                          : 'bg-gradient-to-l from-emerald-500 to-teal-400'
                    }`}
                    style={{ width: `${etl.status === 'queued' ? 4 : Math.max(pct, 2)}%` }}
                  />
                </div>
              )}

              {etl.detail && (etl.status === 'failed' || etl.status === 'stale') && (
                <div className="mt-1 text-rose-700">שגיאה: {etl.detail}</div>
              )}
              {etl.detail && etl.status === 'success' && (
                <div className="mt-1 text-emerald-800">{etl.detail}</div>
              )}
            </div>
          )}
        </div>

        {/* Scheduler status */}
        <div className="animate-in rounded-3xl border border-slate-200/70 bg-white p-6 shadow-xl shadow-slate-900/5">
          <h3 className="flex items-center gap-2 text-lg font-bold text-slate-800">⏰ מתזמן אוטומטי</h3>
          <p className="mt-1 text-sm text-slate-600">הורדה מ-Kaggle והרצת ETL מתוזמנת.</p>
          {sched ? (
            <dl className="mt-4 space-y-2 text-sm">
              <Row label="פעיל" value={sched.running ? 'כן ✅' : 'לא'} />
              <Row label="תזמון" value={sched.schedule} />
              <Row label="דאטהסט" value={sched.dataset} />
              <Row
                label="הרצה הבאה"
                value={sched.jobs?.[0]?.next_run_time?.replace('T', ' ').slice(0, 16) || '—'}
              />
            </dl>
          ) : (
            <p className="mt-4 text-sm text-slate-600">טוען…</p>
          )}
        </div>
      </div>

      {/* ETL run history (FR-5.4) */}
      {jobs.length > 0 && (
        <div className="animate-in mt-5 rounded-3xl border border-slate-200/70 bg-white p-6 shadow-xl shadow-slate-900/5">
          <h3 className="flex items-center gap-2 text-lg font-bold text-slate-800">🗂️ היסטוריית ריצות ETL</h3>
          <ul className="mt-4 space-y-2 text-sm">
            {jobs.map((j) => (
              <li key={j.id} className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-2">
                <div className="flex items-center gap-2">
                  <span
                    className={`rounded-full px-2 py-0.5 text-[0.6875rem] font-bold text-white ${
                      j.status === 'success' ? 'bg-emerald-700'
                      : j.status === 'failed' ? 'bg-rose-700'
                      : 'bg-amber-700'
                    }`}
                  >
                    {j.status === 'success' ? 'הצליח' : j.status === 'failed' ? 'נכשל' : `${j.progress}%`}
                  </span>
                  <span className="font-medium text-slate-700">ריצה #{j.id}</span>
                  <span className="text-xs text-slate-600">
                    {j.source === 'github' ? 'GitHub Actions' : j.source} · {j.is_full ? 'קטלוג מלא' : 'snapshot'}
                  </span>
                </div>
                <div className="text-xs text-slate-600">
                  {j.started_at ? j.started_at.replace('T', ' ').slice(0, 16) : '—'}
                  {j.detail && <span className="mr-2 text-slate-600"> · {j.detail}</span>}
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}
    </Shell>
  )
}

function Row({ label, value }) {
  return (
    <div className="flex items-center justify-between gap-2 border-b border-slate-100 pb-1.5">
      <dt className="text-slate-600">{label}</dt>
      <dd className="font-medium text-slate-700">{value}</dd>
    </div>
  )
}
