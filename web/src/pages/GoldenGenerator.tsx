import { useEffect, useState } from "react";
import { api, errorText } from "../lib/api";
import type { T } from "../lib/i18n";
import { serverText } from "../lib/i18n";
import { useT } from "../lib/prefs";
import { readerHref } from "../lib/router";
import type { GoldenCandidate, GoldenGenerated, GoldenUsage } from "../lib/types";

const LEVELS = ["beginner", "intermediate", "advanced"] as const;

function levelText(level: string, t: T): string {
  return level === "beginner" ? t("Начинающий") : level === "intermediate" ? t("Средний") : t("Продвинутый");
}

function checkText(item: GoldenCandidate, t: T): string {
  switch (item.check) {
    case "confirmed": return t("Подтверждено каталогом");
    case "weak": return t("Совпало только название");
    case "not_found": return t("Не найдено в каталогах, возможно выдумка");
    default: return t("Проверка недоступна");
  }
}

function Candidate({ item, picked, onToggle }: { item: GoldenCandidate; picked: boolean; onToggle: () => void }) {
  const t = useT();
  const sure = item.check === "confirmed";
  return (
    <li className="border-t border-line py-3 first:border-t-0">
      <label className="flex cursor-pointer items-start gap-2">
        <input type="checkbox" className="mt-1 size-4 accent-[var(--accent)]" checked={picked} onChange={onToggle} />
        <span className="min-w-0">
          <span className="block font-medium">{item.title}</span>
          <span className="block text-xs text-muted">
            {[item.authors, item.year ? String(item.year) : ""].filter(Boolean).join(" · ")}
          </span>
        </span>
      </label>
      <p className={`mt-1 ml-6 text-xs ${sure ? "text-muted" : "font-medium"}`}>
        {sure ? "" : `${t("Внимание")}: `}
        {checkText(item, t)}
        {item.source && ` (${item.source})`}
        {item.source_url && (
          <>
            {" · "}
            <a className="underline" href={item.source_url} target="_blank" rel="noreferrer">{t("Запись в каталоге")}</a>
          </>
        )}
      </p>
      {item.check_note && !sure && <p className="ml-6 text-xs text-muted">{serverText(item.check_note)}</p>}
      {item.found_title && item.check === "weak" && (
        <p className="ml-6 text-xs text-muted">{t("В каталоге: {title}", { title: item.found_title })}</p>
      )}
      {item.why && <p className="mt-1 ml-6 text-xs">{item.why}</p>}
      {item.in_base && item.book_id && (
        <p className="mt-1 ml-6 text-xs">
          {t("Есть в базе: {title}", { title: item.base_title ?? item.title })}
          {" · "}
          <a className="underline" href={readerHref(item.book_id, 1)}>{t("Открыть книгу")}</a>
        </p>
      )}
    </li>
  );
}

export function GoldenGenerator({ onSaved }: { onSaved: (id: string) => void }) {
  const t = useT();
  const [topic, setTopic] = useState("");
  const [level, setLevel] = useState<(typeof LEVELS)[number]>("beginner");
  const [count, setCount] = useState(10);
  const [usage, setUsage] = useState<GoldenUsage | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<GoldenGenerated | null>(null);
  const [picked, setPicked] = useState<Set<string>>(new Set());

  useEffect(() => {
    const abort = new AbortController();
    api.goldenUsage(abort.signal).then(setUsage).catch(() => undefined);
    return () => abort.abort();
  }, []);

  async function generate() {
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const out = await api.generateGolden({ topic: topic.trim(), level, count });
      setResult(out);
      setPicked(new Set(out.entries.filter((e) => e.check === "confirmed" || e.in_base).map((e) => e.id)));
      setUsage((prev) => (prev ? { ...prev, left: out.cloud_left, used: prev.limit - out.cloud_left } : prev));
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  async function save() {
    if (!result) return;
    setBusy(true);
    setError("");
    try {
      const saved = await api.saveGoldenDraft({
        topic: result.topic,
        level: result.level,
        provider: result.provider,
        entries: result.entries.filter((e) => picked.has(e.id)),
      });
      setResult(null);
      setTopic("");
      onSaved(saved.id);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }

  const unsure = result ? result.entries.filter((e) => picked.has(e.id) && e.check !== "confirmed").length : 0;
  const s = result?.summary;

  return (
    <aside aria-label={t("Составить список по теме")} className="rounded-lg border border-line bg-surface p-4">
      <h2 className="font-serif text-lg font-semibold">{t("Составить список по теме")}</h2>
      <p className="mt-1 text-xs text-muted">
        {t("Модель предлагает книги, каждая сверяется с каталогами Open Library и Crossref и с вашей базой. Выдуманное помечается, сохраняется только то, что вы отметите.")}
      </p>
      <form
        className="mt-3 space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (topic.trim().length >= 3 && !busy) void generate();
        }}
      >
        <label className="block text-sm">
          <span className="text-muted">{t("Тема обучающей программы")}</span>
          <input
            className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2"
            value={topic}
            maxLength={200}
            placeholder={t("например: системный анализ")}
            onChange={(e) => setTopic(e.target.value)}
          />
        </label>
        <div className="flex gap-3">
          <label className="block flex-1 text-sm">
            <span className="text-muted">{t("Уровень")}</span>
            <select className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2" value={level} onChange={(e) => setLevel(e.target.value as (typeof LEVELS)[number])}>
              {LEVELS.map((l) => <option key={l} value={l}>{levelText(l, t)}</option>)}
            </select>
          </label>
          <label className="block w-24 text-sm">
            <span className="text-muted">{t("Книг")}</span>
            <input type="number" min={5} max={20} className="mt-1 w-full rounded-lg border border-line bg-bg px-3 py-2" value={count} onChange={(e) => setCount(Math.min(20, Math.max(5, Number(e.target.value) || 10)))} />
          </label>
        </div>
        <button type="submit" className="btn btn-primary" disabled={busy || topic.trim().length < 3}>
          {busy && !result ? t("Составляется и проверяется…") : t("Составить и проверить")}
        </button>
        {usage && (
          <p className="text-xs text-muted">
            {usage.left > 0
              ? t("Облачных запросов сегодня осталось: {left} из {limit}. Когда лимит кончится, список составит локальная модель.", { left: usage.left, limit: usage.limit })
              : t("Дневной лимит облачных запросов исчерпан: список составит локальная модель, она чаще ошибается.")}
          </p>
        )}
      </form>

      {error && (
        <p role="alert" className="mt-3 rounded-lg border border-line p-3 text-sm">
          {serverText(error)}
        </p>
      )}

      {result && s && (
        <div className="mt-4">
          <p className="text-sm font-medium">
            {t("Модель: {provider} ({where})", { provider: result.provider, where: result.cloud ? t("облако") : t("локально") })}
          </p>
          <p className="mt-1 text-xs text-muted">
            {t("Подтверждено: {a}. Только название: {b}. Не найдено: {c}. Проверка недоступна: {d}. Есть в базе: {e}.", {
              a: s.confirmed, b: s.weak, c: s.not_found, d: s.unchecked, e: s.in_base,
            })}
          </p>
          {result.dropped > 0 && <p className="text-xs text-muted">{t("Отброшено как неполные или повторы: {n}.", { n: result.dropped })}</p>}
          {result.entries.length === 0 && <p className="mt-2 text-sm text-muted">{t("Модель не предложила ни одной годной книги.")}</p>}
          <ul className="mt-2">
            {result.entries.map((item) => (
              <Candidate
                key={item.id}
                item={item}
                picked={picked.has(item.id)}
                onToggle={() =>
                  setPicked((prev) => {
                    const next = new Set(prev);
                    if (next.has(item.id)) next.delete(item.id);
                    else next.add(item.id);
                    return next;
                  })
                }
              />
            ))}
          </ul>
          {unsure > 0 && <p className="mt-2 text-xs font-medium">{t("Отмечено без подтверждения каталогом: {n}. Проверьте их вручную.", { n: unsure })}</p>}
          <button type="button" className="btn btn-primary mt-3" disabled={busy || picked.size === 0} onClick={() => void save()}>
            {t("Сохранить отмеченные как черновик ({n})", { n: picked.size })}
          </button>
        </div>
      )}
    </aside>
  );
}
