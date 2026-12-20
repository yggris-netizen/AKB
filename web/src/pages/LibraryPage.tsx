import { Search } from "lucide-react";
import { useEffect, useState } from "react";
import { BookCard } from "../components/BookCard";
import { Segmented } from "../components/ui/controls";
import { api, errorText } from "../lib/api";
import { books as booksWord } from "../lib/format";
import type { BookList } from "../lib/types";
import { usePrefs, useT } from "../lib/prefs";

const PAGE = 48;

function useDebounced<T>(value: T, ms: number): T {
  const [out, setOut] = useState(value);
  useEffect(() => {
    const id = window.setTimeout(() => setOut(value), ms);
    return () => window.clearTimeout(id);
  }, [value, ms]);
  return out;
}

export function LibraryPage() {
  const t = useT();
  const lang = usePrefs().prefs.ui_language;
  const [q, setQ] = useState("");
  const [language, setLanguage] = useState("");
  const [excludeDefects, setExcludeDefects] = useState(false);
  const [limit, setLimit] = useState(PAGE);
  const [data, setData] = useState<BookList | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const query = useDebounced(q, 250);

  useEffect(() => {
    setLimit(PAGE);
  }, [query, language, excludeDefects]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    api
      .books({ q: query, language, excludeDefects, limit }, controller.signal)
      .then((result) => {
        setData(result);
        setError("");
      })
      .catch((e) => {
        if ((e as Error).name !== "AbortError") setError(errorText(e));
      })
      .finally(() => setLoading(false));
    return () => controller.abort();
  }, [query, language, excludeDefects, limit]);

  return (
    <div className="page pb-16">
      <section className="relative pt-14 pb-8">
        <div aria-hidden className="hero-orb" />
        <p className="eyebrow">{t("Каталог")}</p>
        <h1 className="hero-title mt-3">{t("Библиотека")}</h1>
        <p className="mt-4 max-w-2xl text-[1.0625rem] leading-relaxed text-muted">{t("Книги по ИИ и машинному обучению: читайте, ищите и учитесь по программе.")}</p>
        {data && (
          <p className="mt-6 flex items-baseline gap-2">
            <span className="num text-3xl text-accent">{data.total}</span>
            <span className="text-sm text-muted">{booksWord(data.total, lang).replace(/^\d+\s*/, "")}</span>
          </p>
        )}
      </section>

      <form role="search" className="panel glass sticky top-[4.5rem] z-20 mb-10 flex flex-wrap items-center gap-3 p-3" onSubmit={(e) => e.preventDefault()}>
        <label className="relative min-w-[14rem] flex-1 sm:max-w-md">
          <span className="sr-only">{t("Поиск по названию, автору или номеру")}</span>
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-muted" aria-hidden />
          <input className="field pl-9" type="search" placeholder={t("Название или автор")} value={q} onChange={(e) => setQ(e.target.value)} />
        </label>
        <Segmented
          label={t("Язык книги")}
          value={language}
          onChange={setLanguage}
          options={[
            { value: "", label: t("Все") },
            { value: "ru", label: t("Русский") },
            { value: "en", label: "English" },
          ]}
        />
        <label className="flex cursor-pointer items-center gap-2 text-sm">
          <input type="checkbox" className="size-4 accent-[var(--accent)]" checked={excludeDefects} onChange={(e) => setExcludeDefects(e.target.checked)} />
          {t("Без дефектов текста")}
        </label>
      </form>

      {error && (
        <div role="alert" className="max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">{t("Каталог не загрузился")}</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}

      {data && data.items.length === 0 && !error && (
        <p className="max-w-md text-muted">
          {t("Ничего не найдено. Измените запрос или уберите фильтры.")}
        </p>
      )}

      {data && data.items.length > 0 && (
        <div className={`grid grid-cols-2 gap-x-6 gap-y-10 transition-opacity sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 ${loading ? "opacity-70" : ""}`}>
          {data.items.map((book) => (
            <BookCard key={book.book_id} book={book} />
          ))}
        </div>
      )}

      {data && data.total > data.items.length && (
        <div className="mt-12 flex justify-center">
          <button type="button" className="btn" onClick={() => setLimit(limit + PAGE)}>
            {t("Показать ещё ({count})", { count: data.total - data.items.length })}
          </button>
        </div>
      )}
    </div>
  );
}
