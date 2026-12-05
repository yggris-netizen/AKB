import * as Tabs from "@radix-ui/react-tabs";
import { ArrowLeft, Copy } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { LessonProgress } from "../components/LessonProgress";
import { Segmented } from "../components/ui/controls";
import { VoiceInput } from "../components/VoiceInput";
import { api, errorText } from "../lib/api";
import { firstUnread, pageId, pagesOf } from "../lib/lesson";
import { readerHref } from "../lib/router";
import type { Grade, LessonDetail, LessonProgress as Progress, Question, Reading } from "../lib/types";
import { useLessonSaver, type SaveStatus } from "../lib/useLessonSaver";
import { useT } from "../lib/prefs";
import type { Key } from "../lib/i18n";

const TRIGGER =
  "border-b-2 border-transparent px-3 py-2 text-sm text-muted hover:text-fg data-[state=active]:border-accent data-[state=active]:text-fg";

const GRADES: { value: Grade; label: Key }[] = [
  { value: "верно", label: "Верно" },
  { value: "частично", label: "Частично" },
  { value: "неверно", label: "Неверно" },
];

const STATUS_TEXT: Record<SaveStatus, Key> = {
  saved: "Всё сохранено",
  dirty: "Есть несохранённые изменения",
  saving: "Сохраняется…",
  error: "Не сохранено",
};

function ReadingBlock({ lessonId, reading, read, onToggle }: { lessonId: string; reading: Reading; read: Set<string>; onToggle: (changes: Record<string, boolean>) => void }) {
  const t = useT();
  const pages = pagesOf(reading);
  const start = firstUnread(reading, read);
  const done = pages.filter((n) => read.has(pageId(reading, n))).length;
  const extra = reading.kind !== "основное";
  return (
    <section className="border-t border-line py-4 first:border-t-0" aria-label={t("{book}, страницы {from}–{to}", { book: reading.book_name, from: reading.page_from, to: reading.page_to })}>
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h3 className="font-serif text-lg font-semibold">
          {t("{book}, с. {from}–{to}", { book: reading.book_name, from: reading.page_from, to: reading.page_to })}
          {extra && <span className="ml-2 text-sm font-normal text-muted">{t("дополнительно")}</span>}
        </h3>
        <p className="text-sm text-muted">{t("Прочитано {done} из {total}", { done, total: pages.length })}</p>
      </div>
      <ul className="mt-3 flex flex-wrap gap-1.5">
        {pages.map((n) => {
          const on = read.has(pageId(reading, n));
          return (
            <li key={n}>
              <button
                type="button"
                aria-pressed={on}
                aria-label={t(on ? "Страница {page}, прочитана" : "Страница {page}", { page: n })}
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
          <a className="btn" href={readerHref(reading.book_id, start, lessonId)}>{t("Открыть в читалке, с. {page}", { page: start })}</a>
        ) : (
          <span className="btn cursor-not-allowed opacity-60" title={t("Книги нет в базе")}>{t("Книги нет в базе")}</span>
        )}
        <button
          type="button"
          className="btn btn-quiet"
          onClick={() => onToggle(Object.fromEntries(pages.map((n) => [pageId(reading, n), done !== pages.length])))}
        >
          {done === pages.length ? t("Снять все отметки") : t("Отметить все прочитанными")}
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
  voiceInstalled: boolean | null;
  onVoice: (text: string) => void;
}) {
  const t = useT();
  const { question: q } = props;
  const answered = props.answer.trim() !== "";
  return (
    <li className="border-t border-line py-5 first:border-t-0">
      <p className="font-serif text-lg font-semibold">{q.index + 1}. {q.text}</p>
      <label htmlFor={`answer-${q.index}`} className="mt-3 block text-sm text-muted">
        {t("Сначала ответьте своими словами и без книги, затем откройте эталон.")}
      </label>
      <textarea
        id={`answer-${q.index}`}
        className="field mt-1.5"
        rows={5}
        value={props.answer}
        onChange={(e) => props.onAnswer(e.target.value)}
        onBlur={props.onBlur}
        placeholder={t("Ваш ответ")}
      />
      <VoiceInput installed={props.voiceInstalled} onText={props.onVoice} />
      {answered ? (
        <details className="mt-3 max-w-prose">
          <summary className="cursor-pointer text-sm">{t("Эталон и самооценка")}</summary>
          <div className="mt-2 grid gap-2 text-sm">
            <p className="whitespace-pre-line">{q.reference || t("Эталона пока нет: сверьтесь с книгой.")}</p>
            {q.pages && <p className="text-muted">{t("Где в книге: {pages}", { pages: q.pages })}</p>}
            {q.note && <p className="text-muted">{q.note}</p>}
            <div className="mt-1 flex flex-wrap items-center gap-3">
              <span className="text-sm">{t("Мой ответ:")}</span>
              <Segmented
                label={t("Самооценка ответа")}
                value={(props.grade ?? "") as Grade}
                options={GRADES.map((g) => ({ ...g, label: t(g.label) }))}
                onChange={(g) => props.onGrade(g)}
              />
              {props.grade && (
                <button type="button" className="btn btn-quiet" onClick={() => props.onGrade(null)}>{t("Снять оценку")}</button>
              )}
            </div>
          </div>
        </details>
      ) : (
        <p className="mt-3 text-sm text-muted">{t("Эталон откроется после вашего ответа.")}</p>
      )}
    </li>
  );
}

function ReportTab() {
  const t = useT();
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
      setError(t("Не удалось скопировать: выделите текст и скопируйте вручную."));
    }
  }

  return (
    <div className="grid max-w-3xl gap-3 py-4">
      <p className="text-sm text-muted">{t("Отчёт по всем урокам, где что-то отмечено. Его можно вставить в чат для недельного разбора.")}</p>
      <div className="flex flex-wrap gap-2">
        <button type="button" className="btn btn-primary" onClick={build}>{t("Сформировать отчёт")}</button>
        {text && (
          <button type="button" className="btn" onClick={copy}>
            <Copy className="size-4" aria-hidden />
            {copied ? t("Скопировано") : t("Скопировать")}
          </button>
        )}
      </div>
      {error && <p role="alert" className="text-sm text-warn">{error}</p>}
      {text && <textarea readOnly aria-label={t("Отчёт об обучении")} className="field" rows={16} value={text} />}
    </div>
  );
}

function LessonView({ initial }: { initial: LessonDetail }) {
  const t = useT();
  const { lesson, questions } = initial;
  const [progress, setProgress] = useState<Progress | null>(initial.lesson.progress);
  const [read, setRead] = useState(() => new Set(initial.state.read));
  const [answers, setAnswers] = useState<Record<string, string>>(initial.state.answers);
  const [grades, setGrades] = useState<Record<string, Grade>>(initial.state.grades);
  const [practiceDone, setPracticeDone] = useState(initial.state.practice_done);
  const [hours, setHours] = useState(String(initial.state.hours));
  const [notes, setNotes] = useState(initial.state.notes);
  const saver = useLessonSaver(lesson.id, (d) => setProgress(d.lesson.progress));
  // Распознанный текст приходит позже: дописывать нужно к тому, что в поле сейчас.
  const latestAnswers = useRef(answers);
  latestAnswers.current = answers;
  const [voiceInstalled, setVoiceInstalled] = useState<boolean | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.voiceStatus(controller.signal).then((s) => setVoiceInstalled(s.installed)).catch(() => {});
    return () => controller.abort();
  }, []);

  function setAnswer(index: number, text: string, delay: number) {
    const next = { ...latestAnswers.current, [String(index)]: text };
    latestAnswers.current = next;
    setAnswers(next);
    saver.queue({ answers: { [String(index)]: text } }, delay);
  }

  function appendAnswer(index: number, spoken: string) {
    const old = (latestAnswers.current[String(index)] ?? "").trimEnd();
    setAnswer(index, old ? `${old} ${spoken}` : spoken, 0);
  }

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
        {t("Программа обучения")}
      </a>
      <h1 className="pt-3 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{lesson.title}</h1>
      <p className="mt-1 text-sm text-muted">{lesson.hours > 0 ? t("{group}, по плану {hours} ч", { group: lesson.group, hours: lesson.hours }) : lesson.group}</p>
      {progress && <div className="mt-3"><LessonProgress progress={progress} /></div>}
      <p className="mt-2 text-xs text-muted" aria-live="polite">
        {t(STATUS_TEXT[saver.status])}
        {saver.status === "error" && (
          <>
            . {saver.error}{" "}
            <button type="button" className="underline" onClick={() => void saver.flush()}>{t("Повторить")}</button>
          </>
        )}
      </p>

      <Tabs.Root defaultValue="read" className="mt-4">
        <Tabs.List className="mb-2 flex flex-wrap gap-1 border-b border-line" aria-label={t("Разделы урока")}>
          <Tabs.Trigger value="read" className={TRIGGER}>{t("Чтение")}</Tabs.Trigger>
          <Tabs.Trigger value="check" className={TRIGGER}>{t("Проверить себя")}</Tabs.Trigger>
          <Tabs.Trigger value="practice" className={TRIGGER}>{t("Практика и часы")}</Tabs.Trigger>
          <Tabs.Trigger value="report" className={TRIGGER}>{t("Отчёт")}</Tabs.Trigger>
        </Tabs.List>

        <Tabs.Content value="read">
          {lesson.readings.length === 0 && <p className="py-4 text-muted">{t("В этом уроке нет чтения.")}</p>}
          {lesson.readings.map((r) => (
            <ReadingBlock key={`${r.book_code}${r.page_from}`} lessonId={lesson.id} reading={r} read={read} onToggle={togglePages} />
          ))}
        </Tabs.Content>

        <Tabs.Content value="check">
          {questions.length === 0 && <p className="py-4 text-muted">{t("В этом уроке нет вопросов.")}</p>}
          <ol>
            {questions.map((q) => (
              <QuestionBlock
                key={q.index}
                question={q}
                answer={answers[String(q.index)] ?? ""}
                grade={grades[String(q.index)]}
                onAnswer={(text) => setAnswer(q.index, text, 1200)}
                voiceInstalled={voiceInstalled}
                onVoice={(text) => appendAnswer(q.index, text)}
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
                  {t("Практика выполнена")}
                </label>
              </>
            ) : (
              <p className="text-muted">{t("Практики в этом уроке нет.")}</p>
            )}
            <div>
              <label htmlFor="hours" className="block text-sm">{t("Потрачено часов на урок")}</label>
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
              <label htmlFor="notes" className="block text-sm">{t("Что было непонятно")}</label>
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
  const t = useT();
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
          <p className="font-medium">{t("Урок не загрузился")}</p>
          <p className="mt-1 text-muted">{error}</p>
          <a className="btn mt-3" href="#/learning">{t("К программе обучения")}</a>
        </div>
      </div>
    );
  }
  if (!detail) return <p className="mx-auto w-full max-w-4xl px-5 pt-8 text-muted sm:px-8">{t("Загрузка…")}</p>;
  return <LessonView initial={detail} />;
}
