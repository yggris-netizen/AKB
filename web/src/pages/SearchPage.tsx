import { Scale, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Markdown } from "../components/Markdown";
import { ProviderMeta, Skipped } from "../components/reader/Provider";
import { Segmented } from "../components/ui/controls";
import { api, errorText } from "../lib/api";
import { usePrefs, useT } from "../lib/prefs";
import { readerHref } from "../lib/router";
import type { Book, SearchHit, TutorOut } from "../lib/types";
import { useSearch } from "../lib/useSearch";

const key = (h: SearchHit) => `${h.book_id}:${h.page_num}`;
const MAX_PICK = 3;

export function SearchPage({ initialQuery }: { initialQuery: string }) {
  const t = useT();
  const { prefs } = usePrefs();
  const [query, setQuery] = useState(initialQuery);
  const [language, setLanguage] = useState("");
  const [bookId, setBookId] = useState("");
  const [hideToc, setHideToc] = useState(prefs.hide_toc_in_search);
  const [books, setBooks] = useState<Book[]>([]);
  const [picked, setPicked] = useState<SearchHit[]>([]);
  const [comparison, setComparison] = useState<TutorOut | null>(null);
  const [comparing, setComparing] = useState(false);
  const [compareError, setCompareError] = useState("");

  useEffect(() => setQuery(initialQuery), [initialQuery]);
  useEffect(() => {
    api.books({ q: "", language: "", excludeDefects: false, limit: 500 }).then((r) => setBooks(r.items)).catch(() => setBooks([]));
  }, []);

  const { data, loading, error } = useSearch(query, { language: language || null, bookId: bookId || null, hideToc, topK: 20 });
  const hits = data?.hits ?? [];
  const pickedKeys = useMemo(() => new Set(picked.map(key)), [picked]);

  function toggle(hit: SearchHit) {
    setComparison(null);
    setPicked((list) => (list.some((h) => key(h) === key(hit)) ? list.filter((h) => key(h) !== key(hit)) : list.length < MAX_PICK ? [...list, hit] : list));
  }

  async function compare() {
    setComparing(true);
    setCompareError("");
    try {
      setComparison(await api.compare({ query, items: picked.map((h) => ({ book_id: h.book_id, page_num: h.page_num })), local_only: prefs.local_only, language: prefs.ui_language }));
    } catch (e) {
      setCompareError(errorText(e));
    } finally {
      setComparing(false);
    }
  }

  return (
    <div className="mx-auto w-full max-w-[84rem] px-5 pb-16 sm:px-8">
      <h1 className="pt-8 pb-5 font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{t("Поиск по книгам")}</h1>

      <form role="search" className="mb-6 flex flex-wrap items-center gap-3" onSubmit={(e) => e.preventDefault()}>
        <label className="relative min-w-[16rem] flex-1 sm:max-w-xl">
          <span className="sr-only">{t("Запрос")}</span>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" aria-hidden />
          <input autoFocus className="field pl-9" type="search" placeholder={t("Например: градиентный спуск")} value={query} onChange={(e) => setQuery(e.target.value)} />
        </label>
        <Segmented label={t("Язык")} value={language} onChange={setLanguage} options={[{ value: "", label: t("Все") }, { value: "ru", label: t("Русский") }, { value: "en", label: "English" }]} />
        <label className="sr-only" htmlFor="book-filter">{t("Книга")}</label>
        <select id="book-filter" className="field w-auto max-w-[16rem]" value={bookId} onChange={(e) => setBookId(e.target.value)}>
          <option value="">{t("Все книги")}</option>
          {books.map((b) => (
            <option key={b.book_id} value={b.book_id}>{b.title}</option>
          ))}
        </select>
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={hideToc} onChange={(e) => setHideToc(e.target.checked)} />
          {t("Скрыть оглавления и указатели")}
        </label>
      </form>

      {data && !data.vector_used && (
        <p role="status" className="mb-4 max-w-2xl text-sm text-warn">{t("Поиск идёт только по словам: смысловой поиск недоступен (проверьте, запущена ли Ollama).")}</p>
      )}
      {error && (
        <div role="alert" className="mb-4 max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">{t("Поиск не выполнен")}</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}

      <div className="grid gap-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,26rem)]">
        <section aria-label={t("Результаты поиска")} aria-busy={loading}>
          {!query.trim() && <p className="max-w-md text-muted">{t("Введите запрос. Быстрый поиск из любого места: Ctrl+K.")}</p>}
          {query.trim() && data && hits.length === 0 && !loading && !error && <p className="max-w-md text-muted">{t("Ничего не найдено. Попробуйте другие слова или уберите фильтры.")}</p>}
          {data && hits.length > 0 && (
            <p className="mb-3 text-sm text-muted">
              {t("Найдено: {count}", { count: hits.length })}
              {data.hidden > 0 && t(". Скрыто оглавлений и указателей: {count}", { count: data.hidden })}
            </p>
          )}
          <ul className={`grid gap-1 transition-opacity ${loading ? "opacity-60" : ""}`}>
            {hits.map((hit) => {
              const on = pickedKeys.has(key(hit));
              return (
                <li key={key(hit)} className={`grid grid-cols-[auto_minmax(0,1fr)] gap-3 border-t border-line py-4 first:border-t-0 ${on ? "bg-raised/50" : ""}`}>
                  <input
                    type="checkbox"
                    className="mt-1.5 size-4 accent-[var(--accent)]"
                    checked={on}
                    disabled={!on && picked.length >= MAX_PICK}
                    aria-label={t("Выбрать для сравнения: {title}, страница {page}", { title: hit.book_title, page: hit.page_num })}
                    onChange={() => toggle(hit)}
                  />
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-baseline gap-x-3">
                      <span className="font-serif font-semibold">{hit.book_title}</span>
                      <span className="text-sm text-muted">{hit.author}</span>
                    </p>
                    <p className="text-sm text-muted">
                      {t("Страница {page}", { page: hit.page_num })}
                      {hit.chapter_title && `. ${hit.chapter_title}`}
                      {hit.is_toc_or_index && t(". Похоже на оглавление или указатель")}
                    </p>
                    <p className="mt-1.5 max-w-prose text-[0.9375rem] leading-relaxed">{hit.snippet}</p>
                    <a className="btn mt-2" href={readerHref(hit.book_id, hit.page_num)}>{t("Открыть на странице")}</a>
                  </div>
                </li>
              );
            })}
          </ul>
        </section>

        <aside aria-label={t("Сравнение источников")} className="lg:sticky lg:top-20 lg:self-start">
          <h2 className="mb-2 font-serif text-lg font-semibold">{t("Сравнение источников")}</h2>
          {picked.length === 0 ? (
            <p className="text-sm text-muted">{t("Отметьте 2–3 найденных фрагмента, лучше из разных книг, и репетитор сравнит, как они объясняют тему.")}</p>
          ) : (
            <>
              <ul className="mb-3 grid gap-1 text-sm">
                {picked.map((h) => (
                  <li key={key(h)} className="flex justify-between gap-3">
                    <span className="line-clamp-1">{h.book_title}</span>
                    <span className="shrink-0 text-muted">{t("стр. {page}", { page: h.page_num })}</span>
                  </li>
                ))}
              </ul>
              <button type="button" className="btn btn-primary" disabled={picked.length < 2 || comparing} onClick={compare}>
                <Scale className="size-4" aria-hidden />
                {comparing ? t("Сравниваем…") : t("Сравнить выбранные ({count})", { count: picked.length })}
              </button>
              {picked.length < 2 && <p className="mt-2 text-xs text-muted">{t("Нужно не меньше двух фрагментов.")}</p>}
              {prefs.local_only && <p className="mt-2 text-xs text-muted">{t("Будет использована только локальная модель.")}</p>}
            </>
          )}
          {compareError && (
            <div role="alert" className="mt-4 rounded-lg border border-line bg-surface p-3 text-sm">
              <p className="font-medium">{t("Сравнение не получено")}</p>
              <p className="mt-1 text-muted">{compareError}</p>
            </div>
          )}
          {comparison && (
            <div className="mt-4 grid gap-3">
              <Markdown>{comparison.content}</Markdown>
              <ProviderMeta result={comparison} />
              <Skipped items={comparison.skipped} />
              <p className="text-xs text-muted">{t("Сравнение нигде не сохраняется. Ответ модели может быть неверным: сверяйте с книгой.")}</p>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
