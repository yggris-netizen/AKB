import type { LessonProgress as Progress } from "../lib/types";
import { serverText } from "../lib/i18n";
import { usePrefs, useT } from "../lib/prefs";

export function verdictClass(v: string): string {
  if (v.startsWith("пройдено")) return "text-accent";
  if (v.startsWith("повторить")) return "text-warn";
  return "text-muted";
}

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function LessonProgress({ progress }: { progress: Progress }) {
  const t = useT();
  const lang = usePrefs().prefs.ui_language;
  const percent = progress.pages ? Math.round((100 * progress.read) / progress.pages) : 0;
  return (
    <div className="max-w-xl">
      <div
        role="progressbar"
        aria-label={t("Прочитано страниц")}
        aria-valuemin={0}
        aria-valuemax={progress.pages}
        aria-valuenow={progress.read}
        className="h-1.5 overflow-hidden rounded-full bg-line"
      >
        <div className="h-full bg-accent" style={{ width: `${percent}%` }} />
      </div>
      <p className="mt-1.5 text-sm text-muted">
        {t("Страниц: {read} из {pages}. Вопросов оценено: {graded} из {questions}, самооценка {score}%. Часов: {hours}.", { ...progress })}{" "}
        <span className={verdictClass(progress.verdict)}>{capitalize(serverText(progress.verdict, lang))}.</span>
      </p>
    </div>
  );
}
