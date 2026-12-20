import { useState } from "react";
import { api, errorText } from "../lib/api";
import { serverText } from "../lib/i18n";
import { useT } from "../lib/prefs";
import type { GoldenList, ProgramPreview } from "../lib/types";

const LEVELS = ["beginner", "intermediate", "advanced"] as const;

export function ProgramBuilder({ data }: { data: GoldenList }) {
  const t = useT();
  const bookIds = Array.from(new Set(data.entries.filter((e) => e.status === "in_base" && e.book_id).map((e) => e.book_id as string)));
  const [lessons, setLessons] = useState(6);
  const [level, setLevel] = useState<(typeof LEVELS)[number]>("beginner");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<ProgramPreview | null>(null);
  const [programId, setProgramId] = useState(data.id);
  const [title, setTitle] = useState(data.title.replace(/:\s*рекомендованные книги\s*$/i, ""));
  const [savedId, setSavedId] = useState<string | null>(null);

  async function build() {
    setBusy(true);
    setError("");
    setPreview(null);
    setSavedId(null);
    try {
      setPreview(await api.previewProgram({ topic: title.trim() || data.title, level, lessons, book_ids: bookIds }));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!preview) return;
    setBusy(true);
    setError("");
    try {
      const saved = await api.saveProgram({ program_id: programId.trim(), title: title.trim(), program: preview.program });
      setSavedId(saved.id);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function open() {
    if (!savedId) return;
    setBusy(true);
    try {
      await api.activateProgram(savedId);
      window.location.hash = "#/learning";
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="mt-10 rounded-lg border border-line bg-surface p-4" aria-label={t("Собрать программу из книг базы")}>
      <h2 className="font-serif text-xl font-semibold">{t("Собрать программу из книг базы")}</h2>
      <p className="mt-1 max-w-prose text-sm text-muted">
        {t("Модель предлагает уроки по оглавлениям книг, страницы берутся из оглавлений и локального поиска. Результат: черновик, вопросы без эталонных ответов.")}
      </p>
      {bookIds.length === 0 ? (
        <p className="mt-3 text-sm text-muted">{t("В базе нет книг из этого списка. Добавьте их на вкладке «Добавить книги».")}</p>
      ) : (
        <>
          <p className="mt-2 text-sm text-muted">{t("Книг из списка в базе: {n}.", { n: bookIds.length })}</p>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <label className="block text-sm">
              <span className="text-muted">{t("Название программы")}</span>
              <input className="mt-1 block w-64 rounded-lg border border-line bg-bg px-3 py-2" value={title} maxLength={120} onChange={(e) => setTitle(e.target.value)} />
            </label>
            <label className="block text-sm">
              <span className="text-muted">{t("Уровень")}</span>
              <select className="mt-1 block rounded-lg border border-line bg-bg px-3 py-2" value={level} onChange={(e) => setLevel(e.target.value as (typeof LEVELS)[number])}>
                <option value="beginner">{t("Начинающий")}</option>
                <option value="intermediate">{t("Средний")}</option>
                <option value="advanced">{t("Продвинутый")}</option>
              </select>
            </label>
            <label className="block text-sm">
              <span className="text-muted">{t("Уроков")}</span>
              <input type="number" min={3} max={12} className="mt-1 block w-20 rounded-lg border border-line bg-bg px-3 py-2" value={lessons} onChange={(e) => setLessons(Math.min(12, Math.max(3, Number(e.target.value) || 6)))} />
            </label>
            <button type="button" className="btn btn-primary" disabled={busy || title.trim().length < 3} onClick={() => void build()}>
              {busy && !preview ? t("Собирается…") : t("Собрать черновик")}
            </button>
          </div>
        </>
      )}

      {error && <p role="alert" className="mt-3 rounded-lg border border-line p-3 text-sm">{serverText(error)}</p>}

      {preview && (
        <div className="mt-5">
          <p className="text-sm font-medium">
            {t("Модель: {provider} ({where})", { provider: preview.provider, where: preview.cloud ? t("облако") : t("локально") })}
            {" · "}
            {t("Уроков: {lessons}, чтений: {readings}, найдено поиском: {from_search}.", preview.summary)}
          </p>
          {preview.warnings.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-xs text-muted">
              {preview.warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
          <ol className="mt-3">
            {preview.program.lessons.map((lesson) => (
              <li key={lesson.id} className="border-t border-line py-3 first:border-t-0">
                <p className="font-medium">{lesson.group}. {lesson.title} <span className="text-sm font-normal text-muted">({lesson.hours} ч)</span></p>
                <ul className="mt-1 text-sm text-muted">
                  {lesson.readings.map((r) => (
                    <li key={`${r.book}-${r.from}-${r.to}`}>
                      {preview.program.books[r.book]?.[1] ?? r.book}, {t("с. {from}–{to}", { from: r.from, to: r.to })}
                      {r.kind === "основное" ? "" : ` (${t("дополнительно")})`}
                    </li>
                  ))}
                </ul>
                {lesson.practice && <p className="mt-1 text-sm">{t("Практика: {text}", { text: lesson.practice })}</p>}
              </li>
            ))}
          </ol>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <label className="block text-sm">
              <span className="text-muted">{t("Идентификатор программы")}</span>
              <input className="mt-1 block w-56 rounded-lg border border-line bg-bg px-3 py-2" value={programId} maxLength={40} onChange={(e) => setProgramId(e.target.value)} />
            </label>
            <button type="button" className="btn btn-primary" disabled={busy || savedId !== null || programId.trim().length === 0} onClick={() => void save()}>
              {t("Сохранить как программу (черновик)")}
            </button>
            {savedId && (
              <button type="button" className="btn" disabled={busy} onClick={() => void open()}>
                {t("Открыть в программе обучения")}
              </button>
            )}
          </div>
          {savedId && <p role="status" className="mt-2 text-sm">{t("Программа сохранена: {id}.", { id: savedId })}</p>}
        </div>
      )}
    </section>
  );
}
