import { lazy, Suspense } from "react";

// Разбор формул и таблиц нужен только в репетиторе, поэтому грузится отдельным куском.
const Impl = lazy(() => import("./MarkdownImpl"));

export function Markdown({ children }: { children: string }) {
  return (
    <Suspense fallback={<p className="text-sm text-muted">Загрузка…</p>}>
      <Impl>{children}</Impl>
    </Suspense>
  );
}
