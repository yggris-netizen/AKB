import * as Tabs from "@radix-ui/react-tabs";
import { ArrowLeft, Copy } from "lucide-react";
import { useEffect, useState } from "react";
import { LessonProgress } from "../components/LessonProgress";
import { Segmented } from "../components/ui/controls";
import { api, errorText } from "../lib/api";
import { readerHref } from "../lib/router";
import type { Grade, LessonDetail, LessonProgress as Progress, Question, Reading } from "../lib/types";
import { useLessonSaver, type SaveStatus } from "../lib/useLessonSaver";

const TRIGGER =
  "border-b-2 border-transparent px-3 py-2 text-sm text-muted hover:text-fg data-[state=active]:border-accent data-[state=active]:text-fg";

const GRADES: { value: Grade; label: string }[] = [
  { value: "верно", label: "Верно" },
  { value: "частично", label: "Частично" },
  { value: "неверно", label: "Неверно" },
];

const STATUS_TEXT: Record<SaveStatus, string> = {
  saved: "Всё сохранено",
  dirty: "Есть несохранённые изменения",
  saving: "Сохраняется…",
  error: "Не сохранено",
};

const pageId = (reading: Reading, n: number) => `${reading.book_code}:${n}`;
const range = (reading: Reading) =>
  Array.from({ length: reading.page_to - reading.page_from + 1 }, (_, i) => reading.page_from + i);

function ReadingBlock({ reading, read, onToggle }: { reading: Reading; read: Set<string>; onToggle: (changes: Record<string, boolean>) => void }) {
  const pages = range(reading);
  const done = pages.filter((n) => read.has(pageId(reading, n))).length;
  const extra = reading.kind !== "основное";
  return (
    <section className="border-t border-line py-4 first:border-t-0" aria-label={`${reading.book_name}, страницы ${reading.page_from}–${reading.page_to}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-serif text-lg font-semibold">
          {reading.book_name}, с. {reading.page_from}–{reading.page_to}
          {extra && <span className="ml-2 text-sm font-normal text-muted">дополнительно</span>}
        </h3>
        <p className="text-sm text-muted">Прочитано {done} из {pages.length}</p>
      </div>
      <ul className="mt-3 flex flex-wrap gap-1.5">
        {pages.map((n) => {
          const on = read.has(pageId(reading, n));
          return (
            <li key={n}>
              <button
                type="button"
                aria-pressed={on}
                aria-label={`Страница ${n}${on ? ", прочитана" : ""}`}
                className={`btn min-w-11 ${on ? "btn-primary" : ""}`}
                onClick={() => onToggle({ [pageId(reading, n)]: !on })}
              >
                {n}
              </button>
            </li>
          );
        })}
      </ul>
      <div className="mt-3 flex flex-wrap gap-2">
        {reading.book_id ? (
          <a className="btn" href={readerHref(reading.book_id, reading.page_from)}>Открыть в читалке, с. {reading.page_from}</a>
        ) : (
          <span className="btn cursor-not-allowed opacity-60" title="Книги нет в базе">Книги нет в базе</span>
        )}
        <button
          type="button"
          className="btn btn-quiet"
          onClick={() => onToggle(Object.fromEntries(pages.map((n) => [pageId(reading, n), done !== pages.length])))}
        >
          {done === pages.length ? "Снять все отметки" : "Отметить все прочитанными"}
        </button>
      </div>
    </section>
  );
}

function QuestionBlock(props: {
  question: Question;
  answer: string;
  grade: Grade | undefined;
  onAnswer: (text: string) => void;
  onBlur: () => void;
  onGrade: (grade: Grade | null) => void;
}) {
  const { question: q } = props;
  const answered = props.answer.trim() !== "";
  return (
    <li className="border-t border-line py-5 first:border-t-0">
      <p className="font-serif text-lg font-semibold">{q.index + 1}. {q.text}</p>
      <label htmlFor={`answer-${q.index}`} className="mt-3 block text-sm text-muted">
        Сначала ответьте своими словами и без книги, затем откройте эталон.
      </label>
      <textarea
        id={`answer-${q.index}`}
        className="field mt-1.5"
        rows={5}
        value={props.answer}
        onChange={(e) => props.onAnswer(e.target.value)}
        onBlur={props.onBlur}
        placeholder="Ваш ответ"
      />
      {answered ? (
        <details className="mt-3 max-w-prose">
          <summary className="cursor-pointer text-sm">Эталон и самооценка</summary>
          <div className="mt-2 grid gap-2 text-sm">
            <p className="whitespace-pre-line">{q.reference || "Эталона пока нет: сверьтесь с книгой."}</p>
            {q.pages && <p className="text-muted">Где в книге: {q.pages}</p>}
            {q.note && <p className="text-muted">{q.note}</p>}
            <div className="mt-1 flex flex-wrap items-center gap-3">
              <span className="text-sm">Мой ответ:</span>
              <Segmented
                label="Самооценка ответа"
                value={(props.grade ?? "") as Grade}
                options={GRADES}
                onChange={(g) => props.onGrade(g)}
              />
              {props.grade && (
                <button type="button" className="btn btn-quiet" onClick={() => props.onGrade(null)}>Снять оценку</button>
              )}
            </div>
          </div>
        </details>
      ) : (
        <p className="mt-3 text-sm text-muted">Эталон откроется после вашего ответа.</p>
      )}
    </li>
  );
}

function ReportTab() {
  const [text, setText] = useState("");
  const [error, setError] = useState("");
  const [copied, setCopied] = useState(false);

  async function build() {
    setError("");
    setCopied(false);
    try {
      setText((await api.report()).text);
    } catch (e) {
      setError(errorText(e));
    }
  }

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      setError("Не удалось скопировать: выделите текст и скопируйте вручную.");
    }
  }

  return (
    <div className="grid max-w-3xl gap-3 py-4">
      <p className="text-sm text-muted">Отчёт по всем урокам, где что-то отмечено. Его можно вставить в чат для недельного разбора.</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn btn-primary" onClick={build}>Сформировать отчёт</button>
        {text && (
          <button type="button" className="btn" onClick={copy}>
            <Copy className="size-4" aria-hidden />
            {copied ? "Скопировано" : "Скопировать"}
          </button>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-warn">{error}</p>}
      {text && <textarea readOnly aria-label="Отчёт об обучении" className="field" rows={16} value={text} />}
    </div>
  );
}

function LessonView({ initial }: { initial: LessonDetail }) {
  const { lesson, questions } = initial;
  const [progress, setProgress] = useState<Progress | null>(initial.lesson.progress);
  const [read, setRead] = useState(() => new Set(initial.state.read));
  const [answers, setAnswers] = useState<Record<string, string>>(initial.state.answers);
  const [grades, setGrades] = useState<Record<string, Grade>>(initial.state.grades);
  const [practiceDone, setPracticeDone] = useState(initial.state.practice_done);
  const [hours, setHours] = useState(String(initial.state.hours));
  const [notes, setNotes] = useState(initial.state.notes);
  const saver = useLessonSaver(lesson.id, (d) => setProgress(d.lesson.progress));

  function togglePages(changes: Record<string, boolean>) {
    setRead((old) => {
      const next = new Set(old);
      for (const [id, on] of Object.entries(changes)) (on ? next.add(id) : next.delete(id));
      return next;
    });
    saver.queue({ pages: changes });
  }

  function setGrade(index: number, grade: Grade | null) {
    setGrades((old) => {
      const next = { ...old };
      if (grade) next[String(index)] = grade;
      else delete next[String(index)];
      return next;
    });
    saver.queue({ grades: { [String(index)]: grade } });
  }

  return (
    <div className="mx-auto w-full max-w-4xl px-5 pb-16 sm:px-8">
      <a href="#/learning" className="mt-6 inline-flex items-center gap-1.5 text-sm text-muted hover:text-fg">
        <ArrowLeft className="size-4" aria-hidden />
        Программа обучения
      </a>
      <h1 className="pt-3 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{lesson.title}</h1>
      <p className="mt-1 text-sm text-muted">{lesson.group}{lesson.hours > 0 ? `, по плану ${lesson.hours} ч` : ""}</p>
      {progress && <div className="mt-3"><LessonProgress progress={progress} /></div>}
      <p className="mt-2 text-xs text-muted" aria-live="polite">
        {STATUS_TEXT[saver.status]}
        {saver.status === "error" && (
          <>
            . {saver.error}{" "}
            <button type="button" className="underline" onClick={() => void saver.flush()}>Повторить</button>
          </>
        )}
      </p>

      <Tabs.Root defaultValue="read" className="mt-4">
        <Tabs.List className="mb-2 flex flex-wrap gap-1 border-b border-line" aria-label="Разделы урока">
          <Tabs.Trigger value="read" className={TRIGGER}>Чтение</Tabs.Trigger>
          <Tabs.Trigger value="check" className={TRIGGER}>Проверить себя</Tabs.Trigger>
          <Tabs.Trigger value="practice" className={TRIGGER}>Практика и часы</Tabs.Trigger>
          <Tabs.Trigger value="report" className={TRIGGER}>Отчёт</Tabs.Trigger>
        </Tabs.List>

        <Tabs.Content value="read">
          {lesson.readings.length === 0 && <p className="py-4 text-muted">В этом уроке нет чтения.</p>}
          {lesson.readings.map((r) => (
            <ReadingBlock key={`${r.book_code}${r.page_from}`} reading={r} read={read} onToggle={togglePages} />
          ))}
        </Tabs.Content>

        <Tabs.Content value="check">
          {questions.length === 0 && <p className="py-4 text-muted">В этом уроке нет вопросов.</p>}
          <ol>
            {questions.map((q) => (
              <QuestionBlock
                key={q.index}
                question={q}
                answer={answers[String(q.index)] ?? ""}
                grade={grades[String(q.index)]}
                onAnswer={(text) => {
                  setAnswers((old) => ({ ...old, [String(q.index)]: text }));
                  saver.queue({ answers: { [String(q.index)]: text } }, 1200);
                }}
                onBlur={() => void saver.flush()}
                onGrade={(g) => setGrade(q.index, g)}
              />
            ))}
          </ol>
        </Tabs.Content>

        <Tabs.Content value="practice">
          <div className="grid max-w-2xl gap-5 py-4">
            {lesson.practice ? (
              <>
                <p className="whitespace-pre-line">{lesson.practice}</p>
                <label className="flex items-center gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={practiceDone}
                    onChange={(e) => {
                      setPracticeDone(e.target.checked);
                      saver.queue({ practice_done: e.target.checked });
                    }}
                  />
                  Практика выполнена
                </label>
              </>
            ) : (
              <p className="text-muted">Практики в этом уроке нет.</p>
            )}
            <div>
              <label htmlFor="hours" className="block text-sm">Потрачено часов на урок</label>
              <input
                id="hours"
                className="field mt-1.5 max-w-40"
                type="number"
                min={0}
                max={100}
                step={0.5}
                value={hours}
                onChange={(e) => {
                  setHours(e.target.value);
                  const value = Number(e.target.value);
                  if (e.target.value !== "" && Number.isFinite(value) && value >= 0 && value <= 100) {
                    saver.queue({ hours: value }, 800);
                  }
                }}
                onBlur={() => void saver.flush()}
              />
            </div>
            <div>
              <label htmlFor="notes" className="block text-sm">Что было непонятно</label>
              <textarea
                id="notes"
                className="field mt-1.5"
                rows={5}
                value={notes}
                onChange={(e) => {
                  setNotes(e.target.value);
                  saver.queue({ notes: e.target.value }, 1200);
                }}
                onBlur={() => void saver.flush()}
              />
            </div>
          </div>
        </Tabs.Content>

        <Tabs.Content value="report">
          <ReportTab />
        </Tabs.Content>
      </Tabs.Root>
    </div>
  );
}

export function LessonPage({ lessonId }: { lessonId: string }) {
  const [detail, setDetail] = useState<LessonDetail | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.lesson(lessonId, controller.signal).then(setDetail).catch((e) => {
      if ((e as Error).name !== "AbortError") setError(errorText(e));
    });
    return () => controller.abort();
  }, [lessonId]);

  if (error) {
    return (
      <div className="mx-auto w-full max-w-4xl px-5 pt-8 sm:px-8">
        <div role="alert" className="max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">Урок не загрузился</p>
          <p className="mt-1 text-muted">{error}</p>
          <a className="btn mt-3" href="#/learning">К программе обучения</a>
        </div>
      </div>
    );
  }
  if (!detail) return <p className="mx-auto w-full max-w-4xl px-5 pt-8 text-muted sm:px-8">Загрузка…</p>;
  return <LessonView initial={detail} />;
}
