import { Bookmark, NotebookPen, TriangleAlert } from "lucide-react";
import { readerHref } from "../lib/router";
import type { Book } from "../lib/types";
import { CoverImage } from "./CoverImage";
import { useT } from "../lib/prefs";

export function BookCard({ book }: { book: Book }) {
  const t = useT();
  const facts = [book.year, book.language.toUpperCase()].filter(Boolean).join(", ");
  return (
    <article className="group">
      <a href={readerHref(book.book_id)} className="block rounded-[6px]" aria-label={t("Открыть в читалке: {title}", { title: book.title })}>
        <div className="cover">
          <CoverImage bookId={book.book_id} title={book.title} />
          <span className="btn btn-primary absolute inset-x-2 bottom-2 px-2 whitespace-nowrap translate-y-1 opacity-0 transition group-focus-within:translate-y-0 group-focus-within:opacity-100 group-hover:translate-y-0 group-hover:opacity-100 [@media(hover:none)]:translate-y-0 [@media(hover:none)]:opacity-100">
            {t("Открыть в читалке")}
          </span>
        </div>
      </a>
      <h3 className="mt-3 line-clamp-2 font-serif text-[0.95rem] leading-snug font-semibold" title={book.title}>
        {book.title}
      </h3>
      <p className="mt-0.5 line-clamp-1 text-[0.8125rem] text-muted" title={book.authors}>
        {book.authors || t("Автор не указан")}
      </p>
      <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-xs text-muted">
        <span>{facts}</span>
        {book.has_defects && (
          <span className="inline-flex items-center gap-1 text-warn">
            <TriangleAlert className="size-3.5" aria-hidden />
            {t("Текст с дефектами")}
          </span>
        )}
        {book.bookmarks > 0 && (
          <span className="inline-flex items-center gap-1" title={t("Закладки")}>
            <Bookmark className="size-3.5" aria-hidden />
            {book.bookmarks}
          </span>
        )}
        {book.notes > 0 && (
          <span className="inline-flex items-center gap-1" title={t("Заметки")}>
            <NotebookPen className="size-3.5" aria-hidden />
            {book.notes}
          </span>
        )}
      </p>
    </article>
  );
}
