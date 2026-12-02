import { useCallback, useEffect, useRef, useState } from "react";
import { api, errorText } from "./api";
import type { LessonChanges, LessonDetail } from "./types";

export type SaveStatus = "saved" | "dirty" | "saving" | "error";

export function mergeChanges(a: LessonChanges, b: LessonChanges): LessonChanges {
  const out: LessonChanges = { ...a, ...b };
  for (const key of ["pages", "answers", "grades"] as const) {
    if (a[key] || b[key]) (out as Record<string, unknown>)[key] = { ...a[key], ...b[key] };
  }
  return out;
}

const isEmpty = (c: LessonChanges) => Object.keys(c).length === 0;

// Изменения урока копятся и уходят одним запросом; запросы идут по очереди.
// Не сохранённое при уходе со страницы отправляется в фоне.
export function useLessonSaver(lessonId: string, onSaved: (detail: LessonDetail) => void) {
  const pending = useRef<LessonChanges>({});
  const timer = useRef<number | undefined>(undefined);
  const busy = useRef(false);
  const onSavedRef = useRef(onSaved);
  onSavedRef.current = onSaved;
  const [status, setStatus] = useState<SaveStatus>("saved");
  const [error, setError] = useState("");

  const flush = useCallback(async () => {
    window.clearTimeout(timer.current);
    if (busy.current || isEmpty(pending.current)) return;
    const changes = pending.current;
    pending.current = {};
    busy.current = true;
    setStatus("saving");
    let ok = false;
    try {
      onSavedRef.current(await api.saveLesson(lessonId, changes));
      setError("");
      ok = true;
    } catch (e) {
      pending.current = mergeChanges(changes, pending.current);
      setStatus("error");
      setError(errorText(e));
    } finally {
      busy.current = false;
    }
    if (ok) {
      if (isEmpty(pending.current)) setStatus("saved");
      else void flush();
    }
  }, [lessonId]);

  const queue = useCallback(
    (changes: LessonChanges, delay = 0) => {
      pending.current = mergeChanges(pending.current, changes);
      setStatus("dirty");
      window.clearTimeout(timer.current);
      if (delay > 0) timer.current = window.setTimeout(() => void flush(), delay);
      else void flush();
    },
    [flush],
  );

  const latestFlush = useRef(flush);
  latestFlush.current = flush;
  useEffect(() => {
    return () => {
      void latestFlush.current();
    };
  }, []);

  return { queue, flush, status, error };
}
