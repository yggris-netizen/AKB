import { RefreshCw, Sparkles } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "../../lib/api";
import { usePrefs, useT } from "../../lib/prefs";
import type { Mode, TutorOut } from "../../lib/types";
import { Markdown } from "../Markdown";
import { Segmented } from "../ui/controls";
import { ProviderMeta, Skipped } from "./Provider";
import type { Key } from "../../lib/i18n";

const MODES: { value: Mode; label: Key }[] = [
  { value: "simple", label: "Простыми словами" },
  { value: "formulas_code", label: "Формулы и код" },
  { value: "self_check", label: "Проверка понимания" },
];

export function ExplainTab({ bookId, page }: { bookId: string; page: number }) {
  const t = useT();
  const { prefs } = usePrefs();
  const [mode, setMode] = useState<Mode>(prefs.default_mode);
  const style = prefs.default_style;
  const [result, setResult] = useState<TutorOut | null>(null);
  const [lookup, setLookup] = useState(true);
  const [running, setRunning] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [error, setError] = useState("");
  const abort = useRef<AbortController | null>(null);

  // Смена страницы, режима или стиля только ищет сохранённый разбор; модель не вызывается.
  useEffect(() => {
    const controller = new AbortController();
    setResult(null);
    setError("");
    setLookup(true);
    api
      .cachedExplanation(bookId, page, mode, style, prefs.ui_language, controller.signal)
      .then(setResult)
      .catch((e) => {
        if ((e as Error).name !== "AbortError") setError(errorText(e));
      })
      .finally(() => setLookup(false));
    return () => controller.abort();
  }, [bookId, page, mode, style, prefs.ui_language]);

  useEffect(() => {
    return () => {
      abort.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (!running) return;
    setSeconds(0);
    const id = window.setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => window.clearInterval(id);
  }, [running]);

  const run = useCallback(
    async (force: boolean) => {
      const controller = new AbortController();
      abort.current = controller;
      setRunning(true);
      setError("");
      try {
        setResult(
          await api.explain(
            { book_id: bookId, page_num: page, mode, force_refresh: force, style_hint: style, local_only: prefs.local_only, language: prefs.ui_language },
            controller.signal,
          ),
        );
      } catch (e) {
        if ((e as Error).name !== "AbortError") setError(errorText(e));
      } finally {
        setRunning(false);
      }
    },
    [bookId, page, mode, style, prefs.local_only, prefs.ui_language],
  );

  return (
    <div className="grid gap-4">
      <Segmented label={t("Режим объяснения")} value={mode} options={MODES.map((m) => ({ ...m, label: t(m.label) }))} onChange={setMode} />

      {error && (
        <div role="alert" className="rounded-lg border border-line bg-surface p-3 text-sm">
          <p className="font-medium">{t("Разбор не получен")}</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}

      {running && (
        <div className="flex items-center gap-3 text-sm text-muted" role="status">
          <span className="size-2 animate-pulse rounded-full bg-accent" aria-hidden />
          {t("Идёт запрос к модели, {seconds} с", { seconds })}
          <button type="button" className="btn btn-quiet" onClick={() => abort.current?.abort()}>
            {t("Отмена")}
          </button>
        </div>
      )}

      {result && !running && (
        <article className="grid gap-3">
          <Markdown>{result.content}</Markdown>
          <ProviderMeta result={result} />
          <Skipped items={result.skipped} />
          <div>
            <button type="button" className="btn" onClick={() => run(true)}>
              <RefreshCw className="size-4" aria-hidden />
              {t("Обновить разбор")}
            </button>
          </div>
          <p className="text-xs text-muted">{t("Ответ модели может быть неверным: сверяйте с книгой.")}</p>
        </article>
      )}

      {!result && !running && !lookup && (
        <div className="grid justify-items-start gap-3">
          <p className="max-w-prose text-sm text-muted">
            {t("Разбор этой страницы в выбранном режиме ещё не запрашивали. Модель вызывается только по кнопке.")}
            {prefs.local_only && ` ${t("Будет использована только локальная модель.")}`}
          </p>
          <button type="button" className="btn btn-primary" onClick={() => run(false)}>
            <Sparkles className="size-4" aria-hidden />
            {t("Объяснить страницу")}
          </button>
        </div>
      )}
    </div>
  );
}
