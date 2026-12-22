import { useEffect } from 'react'
import { CONTACT_EMAIL, OWNER_NAME } from '../lib/contact'

// Bump when the wording of any page changes in substance.
const UPDATED = '22 בדצמבר 2026'

function Section({ title, children }) {
  return (
    <section className="mt-8">
      <h2 className="text-xl font-bold">{title}</h2>
      <div className="mt-2 space-y-3 leading-relaxed text-ink-soft">{children}</div>
    </section>
  )
}

function List({ children }) {
  return <ul className="list-disc space-y-1.5 pr-5">{children}</ul>
}

function Email() {
  return (
    <a href={`mailto:${CONTACT_EMAIL}`} dir="ltr" className="font-medium text-ink underline underline-offset-2">
      {CONTACT_EMAIL}
    </a>
  )
}

const strong = 'font-semibold text-ink'

/* Every statement here describes what the code does. A new field on an account,
   a new outside service or an analytics script means this page changes too. */
function Privacy() {
  return (
    <>
      <p className="mt-4 leading-relaxed text-ink-soft">
        אפשר לחפש, להשוות ולבנות סל בלי חשבון ובלי למסור פרטים. חשבון נחוץ רק כדי לשמור סלים.
        אין באתר פרסומות או כלי מעקב, והמידע שלכם לא נמכר.
      </p>

      <Section title="מי אחראי על המידע">
        <p>
          <bdi>{OWNER_NAME}</bdi>, מפעיל האתר. לכל פנייה בנושא פרטיות: <Email />
        </p>
      </Section>

      <Section title="מה נשמר, ולמה">
        <List>
          <li>
            <b className={strong}>כתובת אימייל</b>, כדי לזהות אתכם בכניסה לחשבון.
          </li>
          <li>
            <b className={strong}>סיסמה</b>, בצורה מוצפנת חד־כיוונית. אי אפשר לקרוא ממנה את הסיסמה שבחרתם.
          </li>
          <li>
            <b className={strong}>שם</b>, אם מילאתם אותו או אם התקבל מ־Google או מ־Apple, כדי להציג אותו בתפריט החשבון.
          </li>
          <li>
            <b className={strong}>מזהה חשבון של Google או Apple</b>, אם נכנסתם דרכם. הסיסמה שלכם שם לא מגיעה אלינו.
          </li>
          <li>
            <b className={strong}>הסלים ששמרתם</b>: השם שנתתם להם, המוצרים והכמויות.
          </li>
          <li>
            <b className={strong}>רישומים טכניים</b>: כתובת IP, זמן הפנייה והעמוד או החיפוש שביקשתם. הם נוצרים בשרתים של ספקי האחסון, ומשמשים לתפעול ולאבטחה.
          </li>
        </List>
        <p>
          אין עליכם חובה חוקית למסור את הפרטים. בלי אימייל אי אפשר לפתוח חשבון ולשמור סלים, וכל שאר האתר פתוח לכם.
        </p>
      </Section>

      <Section title="מה נשמר במכשיר שלכם">
        <p>
          הסל הנוכחי ואישור הכניסה לחשבון נשמרים בזיכרון של הדפדפן, כדי שלא ייעלמו כשסוגרים את האתר. אפשר למחוק
          אותם דרך הגדרות הדפדפן. בסריקת ברקוד התמונה מהמצלמה נקראת במכשיר עצמו, ורק מספר הברקוד נשלח לחיפוש.
        </p>
      </Section>

      <Section title="מי עוד מקבל מידע">
        <p>המידע מועבר רק לספקים שמפעילים את האתר, ורק לצורך הפעלתו:</p>
        <List>
          <li>
            <bdi>Vercel</bdi> מגישה את עמודי האתר, <bdi>Render</bdi> מפעילה את השרת, ו־<bdi>TiDB Cloud</bdi> (חברת <bdi>PingCAP</bdi>) מאחסנת את החשבונות והסלים.
          </li>
          <li>
            <bdi>Google</bdi> ו־<bdi>Apple</bdi>, אם בחרתם להיכנס דרכן. מ־<bdi>Google</bdi> נטענים גם הגופנים של האתר וכפתור הכניסה, ולכן היא מקבלת את כתובת ה־IP שלכם.
          </li>
          <li>חלק מתמונות המוצרים נטענות מהאתר של רמי לוי, שמקבל את כתובת ה־IP שלכם כשהן מוצגות.</li>
        </List>
        <p>
          השרתים של הספקים נמצאים מחוץ לישראל. מעבר לכך מידע יימסר רק אם החוק מחייב.
        </p>
      </Section>

      <Section title="כמה זמן המידע נשמר">
        <p>
          החשבון והסלים נשמרים עד שתמחקו אותם. עותקים בגיבויים וברישומים של ספקי האחסון נמחקים אצלם בהמשך, לפי
          לוחות הזמנים שלהם.
        </p>
      </Section>

      <Section title="הזכויות שלכם">
        <List>
          <li>
            <b className={strong}>לעיין</b> במידע שנשמר עליכם, ו<b className={strong}>לתקן</b> מידע שגוי: כתבו אל <Email /> מהכתובת שרשומה בחשבון. נענה בתוך 30 יום.
          </li>
          <li>
            <b className={strong}>למחוק</b>: תפריט החשבון, ואז ״מחיקת החשבון״. החשבון והסלים נמחקים מיד.
          </li>
          <li>אפשר גם לפנות לרשות להגנת הפרטיות במשרד המשפטים.</li>
        </List>
      </Section>

      <Section title="אבטחה">
        <p>
          התקשורת עם האתר מוצפנת, הסיסמאות אינן נשמרות כפי שהן, ומספר ניסיונות הכניסה מוגבל. אין אתר שחסין
          לגמרי, ולכן כדאי לבחור סיסמה שלא משמשת אתכם במקום אחר.
        </p>
      </Section>

      <Section title="שינויים">
        <p>אם המדיניות תשתנה, הנוסח החדש יופיע כאן עם תאריך העדכון.</p>
      </Section>
    </>
  )
}

function Terms() {
  return (
    <>
      <p className="mt-4 leading-relaxed text-ink-soft">
        Zolt משווה מחירי סלי קניות בין סניפים של רשתות שיווק. השימוש באתר הוא הסכמה לתנאים האלה.
      </p>

      <Section title="המחיר בסניף קובע">
        <List>
          <li>המחירים והמבצעים מגיעים מהקבצים שהרשתות מפרסמות לפי חוק, ומתעדכנים בדרך כלל פעם ביום, בלילה.</li>
          <li>בקבצים יכולות להיות טעויות, ומחיר יכול להשתנות אחרי העדכון. המחיר שמחייב הוא זה שבסניף.</li>
          <li>למבצעים יכולים להיות תנאים: חברות במועדון, כמות, סכום קנייה או תאריך. בדקו אותם בסניף.</li>
          <li>מוצר שמופיע באתר לא בהכרח נמצא על המדף.</li>
          <li>כשמוצר דומה מוצג כתחליף, ודאו שהוא מתאים לכם, ובמיוחד רכיבים, אלרגנים וכשרות.</li>
        </List>
      </Section>

      <Section title="מה Zolt לא עושה">
        <p>
          Zolt לא מוכר מוצרים, לא גובה תשלום ולא מייצג אף רשת. הקנייה היא ביניכם לבין החנות, והיא האחראית למחיר,
          למוצר ולשירות.
        </p>
      </Section>

      <Section title="החשבון שלכם">
        <p>
          מסרו אימייל ששייך לכם, ושמרו על הסיסמה. אפשר למחוק את החשבון בכל רגע מתפריט החשבון. מה נשמר בו כתוב
          ב<a href="/privacy" className="font-medium text-ink underline underline-offset-2">מדיניות הפרטיות</a>.
        </p>
      </Section>

      <Section title="שימוש הוגן">
        <p>
          אסור לנסות לפרוץ לאתר או לחשבונות של אחרים, להעמיס עליו בכוונה, או להשתמש בו לפעילות לא חוקית. חשבון
          שמשמש לכך עלול להיחסם.
        </p>
      </Section>

      <Section title="שמות, לוגואים ותמונות">
        <p>
          שמות הרשתות והמוצרים, הלוגואים והתמונות שייכים לבעליהם, ומופיעים כדי לזהות אותם. הופעתם לא מעידה על קשר
          או על המלצה. אם אתם בעלי הזכויות ויש לכם הערה, כתבו אל <Email /> ונטפל בה.
        </p>
      </Section>

      <Section title="אחריות">
        <p>
          האתר ניתן בחינם וכמות שהוא. הוא יכול להשתנות, להיות לא זמין או להיסגר. ככל שהחוק מתיר, מפעיל האתר אינו
          אחראי לנזק שנגרם מהסתמכות על מחיר, מבצע או השוואה שהופיעו בו. אין בתנאים האלה כדי לגרוע מזכויות שהחוק
          נותן לכם ואי אפשר לוותר עליהן.
        </p>
      </Section>

      <Section title="כללי">
        <p>
          על התנאים חל הדין הישראלי. אם הם ישתנו, הנוסח החדש יופיע כאן עם תאריך העדכון. את האתר מפעיל{' '}
          <bdi>{OWNER_NAME}</bdi>, ואפשר לפנות אל <Email />
        </p>
      </Section>
    </>
  )
}

function Accessibility() {
  return (
    <>
      <p className="mt-4 leading-relaxed text-ink-soft">
        אנחנו רוצים שכל אחת ואחד יוכלו להשוות מחירים ב־Zolt, גם עם מוגבלות. כאן כתוב מה נעשה, מה עוד לא, ואיך
        לדווח על בעיה.
      </p>

      <Section title="מה נעשה באתר">
        <List>
          <li>אפשר להגיע לחיפוש, לסל, להשוואה ולחשבון במקלדת בלבד, והמיקום של המקלדת מסומן.</li>
          <li>בתחילת כל עמוד יש קישור ״דילוג לתוכן״.</li>
          <li>בחלון הכניסה ובחלונות האישור המקלדת נשארת בתוך החלון, וחוזרת למקומה כשהוא נסגר.</li>
          <li>לשדות, לכפתורים ולתמונות יש שמות שקורא מסך יכול להקריא, והכותרות מסודרות לפי סדר.</li>
          <li>הטקסט בצבעים עם ניגודיות מספקת לקריאה, ואפשר להגדיל את התצוגה בדפדפן.</li>
        </List>
      </Section>

      <Section title="מה עוד לא">
        <List>
          <li>האתר עוד לא נבדק על ידי מומחה נגישות, ולא נבדק במלואו עם קורא מסך. ייתכן שיש בו חלקים שאינם נגישים.</li>
          <li>סריקת ברקוד דורשת מצלמה. במקומה אפשר להקליד את שם המוצר או את מספר הברקוד בתיבת החיפוש.</li>
          <li>שמות המוצרים מגיעים מהרשתות, ולפעמים הם מקוצרים וקשים להבנה.</li>
        </List>
      </Section>

      <Section title="נתקלתם בבעיה?">
        <p>
          כתבו אל <bdi>{OWNER_NAME}</bdi>: <Email />
        </p>
        <p>כדאי לציין באיזה עמוד זה קרה, מה ניסיתם לעשות, ובאיזה דפדפן או טכנולוגיה מסייעת אתם משתמשים.</p>
      </Section>
    </>
  )
}

export const LEGAL_PAGES = {
  privacy: { title: 'מדיניות פרטיות', Body: Privacy },
  terms: { title: 'תנאי שימוש', Body: Terms },
  accessibility: { title: 'הצהרת נגישות', Body: Accessibility },
}

export default function LegalPage({ page }) {
  const { title, Body } = LEGAL_PAGES[page]

  useEffect(() => {
    const before = document.title
    document.title = `${title} · Zolt`
    return () => {
      document.title = before
    }
  }, [title])

  return (
    <article className="mx-auto w-full max-w-6xl flex-1 px-4 pb-12 pt-8">
      <div className="max-w-[68ch]">
        <h1 className="text-[2.25rem] font-light leading-[1.1] tracking-[-0.02em] sm:text-[3rem]">{title}</h1>
        <p className="mt-2 text-sm text-mute">עודכן: {UPDATED}</p>
        <Body />
      </div>
    </article>
  )
}
