import type { ReactNode } from "react";
import { SlidersHorizontal } from "lucide-react";
import { lastReaderHref } from "../lib/router";
import { usePrefs, useT } from "../lib/prefs";

const SOON = "Пока недоступно";

export function AppShell(props: { children: ReactNode; onOpenSettings: () => void; active: string }) {
  const t = useT();
  const { prefs, update } = usePrefs();
  // Подпись на языке, на который переключаем.
  const other = prefs.ui_language === "ru"
    ? ({ code: "en", label: "EN", title: "Switch to English" } as const)
    : ({ code: "ru", label: "RU", title: "Переключить на русский" } as const);
  const tabs = [
    { id: "library", label: "Библиотека", href: "#/" },
    { id: "reader", label: "Читалка", href: lastReaderHref() ?? undefined },
    { id: "search", label: "Поиск", href: "#/search" },
    { id: "bookmarks", label: "Закладки и заметки", href: "#/bookmarks" },
    { id: "learning", label: "Программа обучения", href: "#/learning" },
    { id: "golden", label: "Рекомендации", href: "#/golden" },
    { id: "upload", label: "Добавить книги", href: "#/upload" },
  ] as const;

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-30 border-b border-line bg-bg/75 backdrop-blur-xl">
        <div className="page flex h-16 items-center gap-6">
          <a href="#/" className="flex shrink-0 items-center gap-2 font-mono text-[0.95rem] font-medium tracking-[0.08em]" aria-label="AKB">
            <span aria-hidden className="inline-block size-2.5 bg-accent" />
            AKB
          </a>
          <nav aria-label={t("Разделы")} className="flex min-w-0 flex-1 flex-wrap items-center gap-0.5">
            {tabs.map((tab) => {
              const current = tab.id === props.active;
              const base = "inline-flex shrink-0 items-center whitespace-nowrap rounded-lg border px-2.5 py-1.5 text-[0.8125rem]";
              return "href" in tab && tab.href ? (
                <a key={tab.id} href={tab.href} aria-current={current ? "page" : undefined} className={`${base} ${current ? "border-line bg-raised text-fg" : "border-transparent text-muted hover:text-fg"}`}>
                  {current && <span aria-hidden className="mr-2 size-1.5 rounded-full bg-accent shadow-[0_0_8px_var(--accent)]" />}
                  {t(tab.label)}
                </a>
              ) : (
                <span key={tab.id} aria-disabled="true" title={t(tab.id === "reader" ? "Откройте книгу в библиотеке" : SOON)} className={`${base} cursor-not-allowed border-transparent text-muted/60`}>
                  {t(tab.label)}
                </span>
              );
            })}
          </nav>
          <button type="button" className="btn btn-quiet shrink-0" lang={other.code} aria-label={other.title} title={other.title} onClick={() => update({ ui_language: other.code })}>
            {other.label}
          </button>
          <button type="button" className="btn btn-quiet btn-icon shrink-0" aria-label={t("Настройки")} onClick={props.onOpenSettings}>
            <SlidersHorizontal className="size-[1.1rem]" />
          </button>
        </div>
      </header>
      <main className="flex-1">{props.children}</main>
    </div>
  );
}
