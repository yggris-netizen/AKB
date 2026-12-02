import { useEffect, useState } from "react";
import { api, errorText } from "./api";
import type { SearchOut } from "./types";

export interface SearchOptions {
  language: string | null;
  bookId: string | null;
  hideToc: boolean;
  topK: number;
}

// Поиск идёт сам, через паузу после ввода; устаревший запрос отменяется.
export function useSearch(query: string, options: SearchOptions, delay = 300) {
  const [data, setData] = useState<SearchOut | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const { language, bookId, hideToc, topK } = options;

  useEffect(() => {
    const text = query.trim();
    if (!text) {
      setData(null);
      setError("");
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    const id = window.setTimeout(() => {
      api
        .search({ query: text, language, book_id: bookId, exclude_toc_and_index: hideToc, top_k: topK }, controller.signal)
        .then((out) => {
          setData(out);
          setError("");
        })
        .catch((e) => {
          if ((e as Error).name !== "AbortError") setError(errorText(e));
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false);
        });
    }, delay);
    return () => {
      window.clearTimeout(id);
      controller.abort();
    };
  }, [query, language, bookId, hideToc, topK, delay]);

  return { data, loading, error };
}
