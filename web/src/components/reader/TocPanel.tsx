import { useEffect, useRef } from "react";
import { readerHref } from "../../lib/router";
import type { TocItem } from "../../lib/types";
import { useT } from "../../lib/prefs";

export function TocPanel({ bookId, items, page, lessonId }: { bookId: string; items: TocItem[]; page: number; lessonId: string | null }) {
  const t = useT();
  let current = -1;
  items.forEach((item, i) => {
    if (item.page <= page) current = i;
  });
  const active = useRef<HTMLAnchorElement>(null);
  useEffect(() => {
    active.current?.scrollIntoView({ block: "nearest" });
  }, [current]);

  return (
    <aside aria-label={t("Оглавление")} className="border-b border-line px-4 py-4 lg:border-r lg:border-b-0">
      <h2 className="mb-3 font-serif text-base font-semibold">{t("Оглавление")}</h2>
      {items.length === 0 ? (
        <p className="text-sm text-muted">{t("В PDF нет закладок с оглавлением.")}</p>
      ) : (
        <ul className="max-h-60 overflow-y-auto text-sm lg:max-h-none lg:overflow-visible">
          {items.map((item, i) => (
            <li key={`${i}-${item.page}`} style={{ paddingLeft: `${Math.min(item.level - 1, 4) * 0.75}rem` }}>
              <a
                ref={i === current ? active : undefined}
                href={readerHref(bookId, item.page, lessonId)}
                aria-current={i === current ? "location" : undefined}
                className={`flex gap-2 rounded px-2 py-1 leading-snug ${i === current ? "bg-raised text-fg" : "text-muted hover:text-fg"}`}
              >
                <span className="min-w-0 flex-1">{item.title}</span>
                <span className="shrink-0 tabular-nums text-xs opacity-70">{item.page}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </aside>
  );
}
