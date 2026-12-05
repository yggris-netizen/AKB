import { Bookmark, NotebookPen } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { api, errorText } from "../lib/api";
import { readerHref } from "../lib/router";
import type { Marked } from "../lib/types";
import { useT } from "../lib/prefs";

export function BookmarksPage() {
  const t = useT();
  const [items, setItems] = useState<Marked[] | null>(null);
  const [error, setError] = useState("");
  const [bookId, setBookId] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    api.bookmarks(undefined, controller.signal).then(setItems).catch((e) => {
      if ((e as Error).name !== "AbortError") setError(errorText(e));
    });
    return () => controller.abort();
  }, []);

  const books = useMemo(() => {
    const seen = new Map<string, string>();
    items?.forEach((m) => seen.set(m.book_id, m.book_title));
    return [...seen];
  }, [items]);
  const shown = (items ?? []).filter((m) => !bookId || m.book_id === bookId);

  return (
    <div className="mx-auto w-full max-w-4xl px-5 pb-16 sm:px-8">
      <div className="flex flex-wrap items-center justify-between gap-3 pt-8 pb-5">
        <h1 className="font-serif text-[clamp(1.75rem,3vw,2.5rem)] leading-tight font-semibold">{t("Закладки и заметки")}</h1>
        {books.length > 1 && (
          <>
            <label className="sr-only" htmlFor="mark-book">{t("Книга")}</label>
            <select id="mark-book" className="field w-auto max-w-[18rem]" value={bookId} onChange={(e) => setBookId(e.target.value)}>
              <option value="">{t("Все книги")}</option>
              {books.map(([id, title]) => (
                <option key={id} value={id}>{title}</option>
              ))}
            </select>
          </>
        )}
      </div>

      {error && (
        <div role="alert" className="max-w-xl rounded-lg border border-line bg-surface p-4 text-sm">
          <p className="font-medium">{t("Список не загрузился")}</p>
          <p className="mt-1 text-muted">{error}</p>
        </div>
      )}
      {items && items.length === 0 && (
        <p className="max-w-md text-muted">{t("Пока ничего нет. Нажмите «В закладки» или напишите заметку на странице в читалке.")}</p>
      )}
      <ul>
        {shown.map((m) => (
          <li key={`${m.book_id}:${m.page_num}`} className="border-t border-line py-4 first:border-t-0">
            <a href={readerHref(m.book_id, m.page_num)} className="group block">
              <p className="flex flex-wrap items-baseline gap-x-3">
                <span className="font-serif font-semibold group-hover:underline">{m.book_title}</span>
                <span className="text-sm text-muted">{t("страница {page}", { page: m.page_num })}</span>
                {m.bookmarked && <Bookmark className="size-4 self-center text-accent" aria-label={t("В закладках")} />}
                {m.note_md.trim() && <NotebookPen className="size-4 self-center text-muted" aria-label={t("Есть заметка")} />}
              </p>
              {m.note_md.trim() && <p className="mt-1 line-clamp-3 max-w-prose text-[0.9375rem] whitespace-pre-line text-muted">{m.note_md}</p>}
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}
