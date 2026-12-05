import { useEffect, useState } from "react";
import { api, errorText } from "../../lib/api";
import { useT } from "../../lib/prefs";

export function PageScan({ bookId, page, title }: { bookId: string; page: number; title: string }) {
  const t = useT();
  const [src, setSrc] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    const controller = new AbortController();
    let url: string | null = null;
    setSrc(null);
    setError("");
    api
      .pageImage(bookId, page, controller.signal)
      .then((blob) => {
        url = URL.createObjectURL(blob);
        setSrc(url);
      })
      .catch((e) => {
        if ((e as Error).name !== "AbortError") setError(errorText(e));
      });
    return () => {
      controller.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [bookId, page]);

  if (error) return <p role="alert" className="text-sm text-muted">{t("Скан страницы не загрузился.")} {error}</p>;
  if (!src) return <div className="aspect-[3/4] w-full max-w-2xl animate-pulse rounded-md bg-raised" aria-label={t("Страница загружается")} />;
  return <img src={src} alt={t("Страница {page}: {title}", { page, title })} className="block w-full max-w-3xl rounded-md bg-white shadow-[var(--shadow)]" />;
}

export function PageText({ text }: { text: string }) {
  const t = useT();
  if (!text) return <p className="text-muted">{t("На странице нет текста. Переключитесь на скан страницы.")}</p>;
  return <div className="prose-reading whitespace-pre-wrap">{text}</div>;
}
