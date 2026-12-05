import type { Lang } from "./i18n";

export function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10;
  const m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return `${n} ${one}`;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return `${n} ${few}`;
  return `${n} ${many}`;
}

export const books = (n: number, lang: Lang) =>
  lang === "en" ? `${n} ${n === 1 ? "book" : "books"}` : plural(n, "книга", "книги", "книг");
export const langName = (code: string) => ({ ru: "Русский", en: "English" })[code] ?? code;
