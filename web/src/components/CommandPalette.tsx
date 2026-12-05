import * as Dialog from "@radix-ui/react-dialog";
import { CornerDownLeft, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { usePrefs, useT } from "../lib/prefs";
import { readerHref, searchHref } from "../lib/router";
import { useSearch } from "../lib/useSearch";

export function CommandPalette({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const t = useT();
  const { prefs } = usePrefs();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const { data, loading, error } = useSearch(query, { language: null, bookId: null, hideToc: prefs.hide_toc_in_search, topK: 8 }, 250);
  const hits = data?.hits ?? [];

  useEffect(() => setActive(0), [data]);
  useEffect(() => {
    if (!open) setQuery("");
  }, [open]);

  function openHit(index: number) {
    const hit = hits[index];
    if (!hit) return;
    window.location.hash = readerHref(hit.book_id, hit.page_num);
    onOpenChange(false);
  }

  function onKeyDown(e: React.KeyboardEvent) {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(i + 1, Math.max(hits.length - 1, 0)));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(i - 1, 0));
    } else if (e.key === "Enter") {
      e.preventDefault();
      if (e.shiftKey && query.trim()) {
        window.location.hash = searchHref(query.trim());
        onOpenChange(false);
      } else openHit(active);
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="scrim fixed inset-0 z-40 bg-black/50" />
        <Dialog.Content aria-describedby={undefined} className="fixed top-[12vh] left-1/2 z-50 flex max-h-[70vh] w-[min(40rem,calc(100vw-2rem))] -translate-x-1/2 flex-col overflow-hidden rounded-xl border border-line bg-surface shadow-2xl">
          <Dialog.Title className="sr-only">{t("Быстрый поиск по книгам")}</Dialog.Title>
          <div className="flex items-center gap-3 border-b border-line px-4">
            <Search className="size-4 shrink-0 text-muted" aria-hidden />
            <input
              autoFocus
              role="combobox"
              aria-expanded={hits.length > 0}
              aria-controls="palette-list"
              aria-activedescendant={hits.length ? `palette-${active}` : undefined}
              className="h-12 w-full bg-transparent text-base outline-none focus-visible:outline-none placeholder:text-muted"
              placeholder={t("Найти в книгах")}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={onKeyDown}
            />
          </div>
          <div className="min-h-0 flex-1 overflow-y-auto">
            {error && <p role="alert" className="p-4 text-sm text-muted">{error}</p>}
            {!error && !query.trim() && <p className="p-4 text-sm text-muted">{t("Введите слово или фразу. Поиск идёт по всем книгам.")}</p>}
            {!error && query.trim() && !loading && hits.length === 0 && <p className="p-4 text-sm text-muted">{t("Ничего не найдено.")}</p>}
            <ul id="palette-list" role="listbox" aria-label={t("Результаты")}>
              {hits.map((hit, i) => (
                <li key={`${hit.book_id}:${hit.page_num}`} id={`palette-${i}`} role="option" aria-selected={i === active}>
                  <button
                    type="button"
                    tabIndex={-1}
                    onMouseMove={() => setActive(i)}
                    onClick={() => openHit(i)}
                    className={`block w-full px-4 py-2.5 text-left ${i === active ? "bg-raised" : ""}`}
                  >
                    <span className="flex items-baseline justify-between gap-3">
                      <span className="line-clamp-1 font-serif text-sm font-semibold">{hit.book_title}</span>
                      <span className="shrink-0 text-xs text-muted">{t("стр. {page}", { page: hit.page_num })}</span>
                    </span>
                    {hit.chapter_title && <span className="line-clamp-1 text-xs text-muted">{hit.chapter_title}</span>}
                    <span className="mt-0.5 line-clamp-2 text-[0.8125rem] text-muted">{hit.snippet}</span>
                  </button>
                </li>
              ))}
            </ul>
          </div>
          <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-4 py-2 text-xs text-muted">
            <span className="flex items-center gap-1">
              <CornerDownLeft className="size-3.5" aria-hidden /> {t("открыть страницу")}
            </span>
            <span>{t("↑ ↓ выбрать · Shift+Enter все результаты · Esc закрыть")}</span>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
