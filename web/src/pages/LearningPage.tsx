import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api";
import { LessonProgress } from "../components/LessonProgress";
import { lessonHref, readerHref } from "../lib/router";
import type { Lesson, Overview, ProgramInfo, Programs } from "../lib/types";
import type { T } from "../lib/i18n";
import { useT } from "../lib/prefs";

function LessonRow({ lesson }: { lesson: Lesson }) {
  const t = useT();
  const p = lesson.progress;
  return (
    <li className="border-t border-line py-5 first:border-t-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-serif text-lg font-semibold">
          <a href={lessonHref(lesson.id)} className="hover:underline">{lesson.title}</a>
        </h3>
        <p className="text-sm text-muted">{lesson.hours > 0 ? t("{hours} ч", { hours: lesson.hours }) : t("без часов")}</p>
      </div>

      {p ? (
        <div className="mt-2">
          <LessonProgress progress={p} />
        </div>
      ) : (
        <p className="mt-1 text-sm text-muted">{t("Пока не начат.")}</p>
      )}

      <ul className="mt-3 flex flex-wrap gap-2">
        <li>
          <a className="btn btn-primary" href={lessonHref(lesson.id)}>{p ? t("Продолжить урок") : t("Начать урок")}</a>
        </li>
        {lesson.readings.map((r) => {
          const label = t("{book}, с. {from}–{to}", { book: r.book_name, from: r.page_from, to: r.page_to }) + (r.kind === "основное" ? "" : t(" (дополнительно)"));
          return (
            <li key={`${r.book_code}${r.page_from}`}>
              {r.book_id ? (
                <a className="btn" href={readerHref(r.book_id, r.page_from, lesson.id)}>{label}</a>
              ) : (
                <span className="btn cursor-not-allowed opacity-60" title={t("Книги нет в базе")}>{label}</span>
              )}
            </li>
          );
        })}
      </ul>
      {lesson.practice && (
        <details className="mt-3 max-w-prose text-sm">
          <summary className="cursor-pointer text-muted">{t("Практика")}</summary>
          <p className="mt-1">{lesson.practice}</p>
        </details>
      )}
    </li>
  );
}

function programLabel(program: ProgramInfo, t: T): string {
  if (!program.available) return t("{title} — нет файла", { title: program.title });
  if (program.status === "draft") return t("{title} — черновик", { title: program.title });
  if (program.status === "archived") return t("{title} — архив", { title: program.title });
  return program.title;
}

// Виден, только когда программ больше одной. Выбор запоминается на сервере (активная программа).
function ProgramSwitcher({ programs, busy, onPick }: { programs: Programs; busy: boolean; onPick: (id: string) => void }) {
  const t = useT();
  if (programs.items.length < 2) return null;
  return (
    <div className="mb-6 flex flex-wrap items-center gap-2 text-sm">
      <label htmlFor="program-select" className="text-muted">{t("Программа")}</label>
      <select
        id="program-select"
        className="rounded-lg border border-line bg-surface px-3 py-2"
        value={programs.active}
        disabled={busy}
        onChange={(e) => onPick(e.target.value)}
      >
        {programs.items.map((p) => (
          <option key={p.id} value={p.id} disabled={!p.available}>{programLabel(p, t)}</option>
        ))}
      </select>
    </div>
  );
}

export function LearningPage() {
  const t = useT();
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [programs, setPrograms] = useState<Programs | null>(null);
  const [switching, setSwitching] = useState(false);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api.programs(controller.signal).then(setPrograms).catch(() => {
      /* без списка программ страница работает с активной */
    });
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    api.overview(controller.signal).then(setData).catch((e) => {
      if ((e as Error).name !== "AbortError") setError(errorText(e));
    });
    return () => controller.abort();
  }, [reload]);

  const pick = async (id: string) => {
    setSwitching(true);
    setError("");
    try {
      setPrograms(await api.activateProgram(id));
      setData(null);
      setReload((n) => n + 1);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setSwitching(false);
    }
  };

  const groups = new Map<string, Lesson[]>();
  data?.lessons.forEach((l) => groups.set(l.group, [...(groups.get(l.group) ?? []), l]));

  return (
    <div className="page page-narrow pb-16">
      <h1 className="pt-8 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{t("Программа обучения")}</h1>
      <p className="mt-2 mb-6 max-w-prose text-sm text-muted">
        {t("Откройте урок: там отметки страниц, ответы, самооценка, практика и часы.")}
      </p>
      {programs && <ProgramSwitcher programs={programs} busy={switching} onPick={(id) => void pick(id)} />}
      {error && (
        <div role="alert" className="max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">{t("Программа не загрузилась")}</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}
      {data && !data.has_program && <p className="max-w-md text-muted">{t("Файл программы learning/program.json не найден.")}</p>}
      {[...groups].map(([group, lessons]) => (
        <section key={group} className="mb-8">
          <h2 className="mb-1 font-serif text-xl font-semibold">{group}</h2>
          <ul>{lessons.map((l) => <LessonRow key={l.id} lesson={l} />)}</ul>
        </section>
      ))}
    </div>
  );
}
