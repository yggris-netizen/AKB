import { ArrowLeft, Check } from "lucide-react";
import { useEffect, useState } from "react";
import { api, errorText } from "../../lib/api";
import { lessonSteps } from "../../lib/lesson";
import { useT } from "../../lib/prefs";
import { lessonHref, readerHref } from "../../lib/router";
import type { LessonDetail } from "../../lib/types";

// Отметки урока прямо в читалке: прочитать страницу и перейти к следующей странице урока.
export function LessonBar({ lessonId, bookId, page }: { lessonId: string; bookId: string; page: number }) {
  const t = useT();
  const [detail, setDetail] = useState<LessonDetail | null>(null);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.lesson(lessonId, controller.signal).then(setDetail).catch((e) => {
      if ((e as Error).name !== "AbortError") setError(errorText(e));
    });
    return () => controller.abort();
  }, [lessonId]);

  if (!detail) return error ? <p role="alert" className="mt-3 text-sm text-warn">{error}</p> : null;

  const steps = lessonSteps(detail.lesson.readings);
  const read = new Set(detail.state.read);
  const index = steps.findIndex((s) => s.bookId === bookId && s.page === page);
  const step = steps[index];
  const next = steps[index + 1];
  const done = step ? read.has(step.id) : false;
  const total = steps.filter((s) => read.has(s.id)).length;

  async function mark(on: boolean, advance: boolean) {
    if (!step) return;
    setSaving(true);
    setError("");
    try {
      setDetail(await api.saveLesson(lessonId, { pages: { [step.id]: on } }));
      // Пока шло сохранение, читатель мог уйти на другую страницу: тогда не перебиваем.
      if (advance && next && window.location.hash === readerHref(bookId, page, lessonId)) {
        window.location.hash = readerHref(next.bookId, next.page, lessonId);
      }
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line pt-3 text-sm">
      <a className="inline-flex items-center gap-1.5 text-muted hover:text-fg" href={lessonHref(lessonId)}>
        <ArrowLeft className="size-4" aria-hidden />
        {detail.lesson.title}
      </a>
      <span className="text-muted">{t("Прочитано {done} из {total}", { done: total, total: steps.length })}</span>
      {step ? (
        <>
          <button type="button" className="btn btn-primary" disabled={saving || (done && !next)} onClick={() => mark(true, true)}>
            <Check className="size-4" aria-hidden />
            {t(next ? "Прочитано, дальше" : done ? "Прочитано" : "Отметить прочитанной")}
          </button>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={done} disabled={saving} onChange={(e) => mark(e.target.checked, false)} />
            {t("Страница прочитана")}
          </label>
        </>
      ) : (
        <span className="text-muted">{t("Этой страницы нет в уроке.")}</span>
      )}
      {error && <p role="alert" className="w-full text-warn">{error}</p>}
    </div>
  );
}
