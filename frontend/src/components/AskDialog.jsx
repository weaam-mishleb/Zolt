import { useCallback, useId, useLayoutEffect, useRef, useState } from 'react'

/**
 * Zolt's own version of `window.confirm` and `window.prompt`.
 *
 * `ask()` opens the window and resolves when the shopper answers: to the typed
 * text (trimmed) when `input` is given, else to `true`; to `null` if they
 * back out. Render `dialog` once, anywhere.
 *
 *   const { ask, dialog } = useAsk()
 *   if (await ask({ title: 'לרוקן את הסל?', confirm: 'ריקון', danger: true })) …
 */
export function useAsk() {
  const [question, setQuestion] = useState(null)

  const ask = useCallback(
    (options) => new Promise((resolve) => setQuestion({ ...options, resolve })),
    [],
  )

  const dialog = question && (
    <AskDialog
      {...question}
      onAnswer={(answer) => {
        question.resolve(answer)
        setQuestion(null)
      }}
    />
  )
  return { ask, dialog }
}

function AskDialog({ title, detail, confirm, input, danger = false, onAnswer }) {
  const ref = useRef(null)
  const inputRef = useRef(null)
  const cancelRef = useRef(null)
  const [value, setValue] = useState(input?.value ?? '')
  const id = useId()

  // The browser's own modal: it keeps the keyboard inside, gives focus back
  // afterwards, and sits above the mobile basket sheet without a z-index.
  // A layout effect, because focus only goes back if `close` runs before React
  // takes the element off the page.
  useLayoutEffect(() => {
    const el = ref.current
    el.showModal()
    inputRef.current?.select()
    if (danger) cancelRef.current.focus() // a stray Enter must not delete anything
    return () => el.close()
  }, [danger])

  return (
    <dialog
      ref={ref}
      aria-labelledby={`${id}-title`}
      aria-describedby={detail ? `${id}-detail` : undefined}
      onCancel={(e) => {
        e.preventDefault()
        onAnswer(null)
      }}
      // Escape answers this window only; the sheet or menu behind it listens
      // for the same key on the document.
      onKeyDown={(e) => e.key === 'Escape' && e.stopPropagation()}
      onClick={(e) => e.target === ref.current && onAnswer(null)}
      className="animate-in m-auto w-[calc(100%-2rem)] max-w-sm rounded-[18px] bg-white p-0 text-ink shadow-2xl backdrop:bg-ink/40"
    >
      <form
        onSubmit={(e) => {
          e.preventDefault()
          onAnswer(input ? value.trim() : true)
        }}
        className="p-6"
      >
        <h2 id={`${id}-title`} className="text-xl font-bold leading-snug">
          {title}
        </h2>
        {detail && (
          <p id={`${id}-detail`} className="mt-1.5 text-sm text-ink-soft">
            {detail}
          </p>
        )}
        {input && (
          <input
            ref={inputRef}
            type="text"
            value={value}
            onChange={(e) => setValue(e.target.value)}
            aria-labelledby={`${id}-title`}
            maxLength={input.maxLength}
            autoComplete="off"
            enterKeyHint="done"
            className="mt-4 w-full rounded-[12px] border border-line bg-white px-4 py-3 text-base text-ink outline-none transition focus:border-ink focus:ring-4 focus:ring-ink/10"
          />
        )}
        <div className="mt-5 flex gap-2.5">
          <button
            type="submit"
            disabled={Boolean(input) && !value.trim()}
            className={`flex-1 rounded-[12px] py-3 font-semibold text-white transition-colors disabled:cursor-not-allowed disabled:opacity-50 ${
              danger ? 'bg-alert hover:bg-alert/90' : 'bg-ink hover:bg-ink-soft'
            }`}
          >
            {confirm}
          </button>
          <button
            ref={cancelRef}
            type="button"
            onClick={() => onAnswer(null)}
            className="flex-1 rounded-[12px] border border-line py-3 font-semibold text-ink transition-colors hover:bg-wash"
          >
            ביטול
          </button>
        </div>
      </form>
    </dialog>
  )
}
