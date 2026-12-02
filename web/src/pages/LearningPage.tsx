import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api";
import { LessonProgress } from "../components/LessonProgress";
import { lessonHref, readerHref } from "../lib/router";
import type { Lesson, Overview } from "../lib/types";

function LessonRow({ lesson }: { lesson: Lesson }) {
  const p = lesson.progress;
  return (
    <li className="border-t border-line py-5 first:border-t-0">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-serif text-lg font-semibold">
          <a href={lessonHref(lesson.id)} className="hover:underline">{lesson.title}</a>
        </h3>
        <p className="text-sm text-muted">{lesson.hours > 0 ? `${lesson.hours} ч` : "без часов"}</p>
      </div>

      {p ? (
        <div className="mt-2">
          <LessonProgress progress={p} />
        </div>
      ) : (
        <p className="mt-1 text-sm text-muted">Пока не начат.</p>
      )}

      <ul className="mt-3 flex flex-wrap gap-2">
        <li>
          <a className="btn btn-primary" href={lessonHref(lesson.id)}>{p ? "Продолжить урок" : "Начать урок"}</a>
        </li>
        {lesson.readings.map((r) => {
          const label = `${r.book_name}, с. ${r.page_from}–${r.page_to}${r.kind === "основное" ? "" : " (дополнительно)"}`;
          return (
            <li key={`${r.book_code}${r.page_from}`}>
              {r.book_id ? (
                <a className="btn" href={readerHref(r.book_id, r.page_from)}>{label}</a>
              ) : (
                <span className="btn cursor-not-allowed opacity-60" title="Книги нет в базе">{label}</span>
              )}
            </li>
          );
        })}
      </ul>
      {lesson.practice && (
        <details className="mt-3 max-w-prose text-sm">
          <summary className="cursor-pointer text-muted">Практика</summary>
          <p className="mt-1">{lesson.practice}</p>
        </details>
      )}
    </li>
  );
}

export function LearningPage() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.overview(controller.signal).then(setData).catch((e) => {
      if ((e as Error).name !== "AbortError") setError(errorText(e));
    });
    return () => controller.abort();
  }, []);

  const groups = new Map<string, Lesson[]>();
  data?.lessons.forEach((l) => groups.set(l.group, [...(groups.get(l.group) ?? []), l]));

  return (
    <div className="mx-auto w-full max-w-4xl px-5 pb-16 sm:px-8">
      <h1 className="pt-8 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">Программа обучения</h1>
      <p className="mt-2 mb-6 max-w-prose text-sm text-muted">
        Откройте урок: там отметки страниц, ответы, самооценка, практика и часы. Прогресс общий со страницей обучения (learn.cmd); голосовые ответы пока только там.
      </p>
      {error && (
        <div role="alert" className="max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">Программа не загрузилась</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}
      {data && !data.has_program && <p className="max-w-md text-muted">Файл программы learning/program.json не найден.</p>}
      {[...groups].map(([group, lessons]) => (
        <section key={group} className="mb-8">
          <h2 className="mb-1 font-serif text-xl font-semibold">{group}</h2>
          <ul>{lessons.map((l) => <LessonRow key={l.id} lesson={l} />)}</ul>
        </section>
      ))}
    </div>
  );
}
