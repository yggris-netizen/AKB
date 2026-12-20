import { useEffect, useState } from "react";

export type Route =
  | { name: "library" }
  | { name: "reader"; bookId: string; page: number; lessonId: string | null }
  | { name: "search"; q: string }
  | { name: "bookmarks" }
  | { name: "learning" }
  | { name: "upload" }
  | { name: "golden"; id: string | null }
  | { name: "lesson"; id: string };

export function parse(hash: string): Route {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?");
  const parts = path.split("/").filter(Boolean);
  if (parts[0] === "search") return { name: "search", q: new URLSearchParams(query).get("q") ?? "" };
  if (parts[0] === "bookmarks") return { name: "bookmarks" };
  // #/intake — прежний адрес «Приёма PDF»: теперь это шаг 2 той же страницы.
  if (parts[0] === "upload" || parts[0] === "intake") return { name: "upload" };
  if (parts[0] === "golden") return { name: "golden", id: parts[1] ? decodeURIComponent(parts[1]) : null };
  if (parts[0] === "learning" && parts[1]) return { name: "lesson", id: decodeURIComponent(parts[1]) };
  if (parts[0] === "learning") return { name: "learning" };
  if (parts[0] === "reader" && parts[1]) {
    const page = Number(parts[2]);
    return {
      name: "reader",
      bookId: decodeURIComponent(parts[1]),
      page: Number.isInteger(page) && page >= 1 ? page : 1,
      lessonId: new URLSearchParams(query).get("lesson"),
    };
  }
  return { name: "library" };
}

export const searchHref = (q = "") => (q ? `#/search?q=${encodeURIComponent(q)}` : "#/search");

export const goldenHref = (id: string) => `#/golden/${encodeURIComponent(id)}`;

export const lessonHref = (id: string) => `#/learning/${encodeURIComponent(id)}`;

// lessonId: страница открыта из урока, читалка показывает отметки этого урока.
export const readerHref = (bookId: string, page = 1, lessonId: string | null = null) =>
  `#/reader/${encodeURIComponent(bookId)}/${page}${lessonId ? `?lesson=${encodeURIComponent(lessonId)}` : ""}`;

export function useRoute(): Route {
  const [route, setRoute] = useState<Route>(() => parse(window.location.hash));
  useEffect(() => {
    const onChange = () => setRoute(parse(window.location.hash));
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

const LAST = "akb_last_reader";

export function rememberReader(bookId: string, page: number): void {
  try {
    localStorage.setItem(LAST, JSON.stringify({ bookId, page }));
  } catch {
    /* не страшно */
  }
}

export function lastReaderHref(): string | null {
  try {
    const raw = localStorage.getItem(LAST);
    if (!raw) return null;
    const { bookId, page } = JSON.parse(raw);
    return typeof bookId === "string" ? readerHref(bookId, Number(page) || 1) : null;
  } catch {
    return null;
  }
}
