import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/prefs";

// Первая обложка строится из PDF, поэтому запросы идут по три, а не все сразу.
const LIMIT = 3;
let active = 0;
const waiting: (() => void)[] = [];
const urls = new Map<string, string>();

function acquire(): Promise<void> {
  if (active < LIMIT) {
    active += 1;
    return Promise.resolve();
  }
  return new Promise((resolve) => waiting.push(() => { active += 1; resolve(); }));
}

function release(): void {
  active -= 1;
  waiting.shift()?.();
}

export function CoverImage({ bookId, title }: { bookId: string; title: string }) {
  const t = useT();
  const box = useRef<HTMLDivElement>(null);
  const [src, setSrc] = useState<string | null>(urls.get(bookId) ?? null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (src || !box.current) return;
    const controller = new AbortController();
    const observer = new IntersectionObserver(
      (entries) => {
        if (!entries[0].isIntersecting) return;
        observer.disconnect();
        acquire().then(async () => {
          try {
            const blob = await api.coverBlob(bookId, controller.signal);
            const url = URL.createObjectURL(blob);
            urls.set(bookId, url);
            setSrc(url);
          } catch (error) {
            if ((error as Error).name !== "AbortError") setFailed(true);
          } finally {
            release();
          }
        });
      },
      { rootMargin: "300px" },
    );
    observer.observe(box.current);
    return () => {
      observer.disconnect();
      controller.abort();
    };
  }, [bookId, src]);

  return (
    <div ref={box} className="size-full">
      {src ? (
        <img src={src} alt={t("Обложка: {title}", { title })} loading="lazy" />
      ) : (
        <div className="flex size-full items-end p-4 pl-5">
          <span className="line-clamp-4 font-serif text-sm leading-snug text-muted">
            {failed ? title : ""}
          </span>
        </div>
      )}
    </div>
  );
}
