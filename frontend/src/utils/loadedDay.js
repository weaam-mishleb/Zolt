const DAY = new Intl.DateTimeFormat('he-IL', {
  day: 'numeric',
  month: 'numeric',
  year: 'numeric',
  timeZone: 'Asia/Jerusalem',
})

/** The day in Israel a branch's prices were loaded, or null when not known. */
export const loadedDay = (iso) => (iso ? DAY.format(new Date(iso)) : null)
