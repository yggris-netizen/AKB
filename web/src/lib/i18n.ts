import { EN as BASE } from "./en";
import { EN_GOLDEN } from "./en_golden";
import { EN_PROGRAMS } from "./en_programs";
import { EN_INTAKE } from "./en_intake";
import { EN_UPLOAD } from "./en_upload";

// Ключ — русская строка; en_programs.ts и en_upload.ts дополняют en.ts.
const EN = { ...BASE, ...EN_GOLDEN, ...EN_PROGRAMS, ...EN_UPLOAD, ...EN_INTAKE } as const;

export type Lang = "ru" | "en";
export type Key = keyof typeof EN;
export type Vars = Record<string, unknown>;
export type T = (key: Key, vars?: Vars) => string;

export function translate(lang: Lang, key: Key, vars?: Vars): string {
  const text: string = lang === "en" ? EN[key] : key;
  return text.replace(/\{(\w+)\}/g, (whole, name) => (vars && name in vars ? String(vars[name]) : whole));
}

// Для кода вне компонентов (ошибки API). Язык задаётся вместе с остальными настройками.
let current: Lang = "ru";
export const setLang = (lang: Lang) => {
  current = lang;
};
export const tr: T = (key, vars) => translate(current, key, vars);

// Сообщения сервера приходят по-русски. Незнакомые остаются как есть.
const PATTERNS: [RegExp, string][] = [
  [/^В книге (\d+) страниц, страницы (\d+) нет$/, "The book has $1 pages, there is no page $2"],
  [/^Файл книги не найден: (.*)$/, "Book file not found: $1"],
  [/^PDF не открывается: (.*)$/, "The PDF does not open: $1"],
];

export function serverText(message: string, lang: Lang = current): string {
  if (lang !== "en") return message;
  if (Object.prototype.hasOwnProperty.call(EN, message)) return EN[message as Key];
  const found = PATTERNS.find(([pattern]) => pattern.test(message));
  return found ? message.replace(found[0], found[1]) : message;
}
