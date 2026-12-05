import { lazy, Suspense } from "react";
import { useT } from "../lib/prefs";

// Разбор формул и таблиц нужен только в репетиторе, поэтому грузится отдельным куском.
const Impl = lazy(() => import("./MarkdownImpl"));

export function Markdown({ children }: { children: string }) {
  const t = useT();
  return (
    <Suspense fallback={<p className="text-sm text-muted">{t("Загрузка…")}</p>}>
      <Impl>{children}</Impl>
    </Suspense>
  );
}
