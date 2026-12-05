import type { Reading } from "./types";

export interface LessonStep {
  id: string; // отметка в progress.json: "код книги:страница"
  bookId: string;
  page: number;
}

export const pageId = (reading: Reading, n: number) => `${reading.book_code}:${n}`;

export const pagesOf = (reading: Reading) =>
  Array.from({ length: reading.page_to - reading.page_from + 1 }, (_, i) => reading.page_from + i);

// Все страницы урока по порядку; книги, которых нет в базе, пропускаются.
export function lessonSteps(readings: Reading[]): LessonStep[] {
  return readings.flatMap((r) =>
    r.book_id ? pagesOf(r).map((page) => ({ id: pageId(r, page), bookId: r.book_id as string, page })) : [],
  );
}

export const firstUnread = (reading: Reading, read: Set<string>) =>
  pagesOf(reading).find((n) => !read.has(pageId(reading, n))) ?? reading.page_from;
