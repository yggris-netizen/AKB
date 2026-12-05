import type { TutorOut } from "../../lib/types";
import { usePrefs, useT } from "../../lib/prefs";

export function ProviderMeta({ result }: { result: Pick<TutorOut, "cached" | "provider" | "model_name"> }) {
  const t = useT();
  const { prefs } = usePrefs();
  if (!prefs.show_provider) return null;
  return (
    <p className="flex flex-wrap items-center gap-2 text-xs text-muted">
      {result.cached && <span className="rounded-full bg-raised px-2 py-0.5 text-fg">{t("Кэш")}</span>}
      <span>
        {result.provider} · {result.model_name}
      </span>
    </p>
  );
}

export function Skipped({ items }: { items: string[] }) {
  const t = useT();
  if (items.length === 0) return null;
  return (
    <details className="text-xs text-muted">
      <summary className="cursor-pointer">{t("Модели, которые не ответили: {count}", { count: items.length })}</summary>
      <ul className="mt-1 list-disc pl-5">
        {items.map((s) => (
          <li key={s}>{s}</li>
        ))}
      </ul>
    </details>
  );
}
