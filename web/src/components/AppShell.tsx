import { BookOpen, Bookmark, GraduationCap, Library, Search, SlidersHorizontal } from "lucide-react";
import type { ReactNode } from "react";
import { lastReaderHref } from "../lib/router";
import { usePrefs, useT } from "../lib/prefs";

const SOON = "Пока недоступно";

export function AppShell(props: { children: ReactNode; onOpenSettings: () => void; active: string; onOpenPalette: () => void }) {
  const t = useT();
  const { prefs, update } = usePrefs();
  // Подпись на языке, на который переключаем.
  const other = prefs.ui_language === "ru"
    ? ({ code: "en", label: "EN", title: "Switch to English" } as const)
    : ({ code: "ru", label: "RU", title: "Переключить на русский" } as const);
  const tabs = [
    { id: "library", label: "Библиотека", icon: Library, href: "#/" },
    { id: "reader", label: "Читалка", icon: BookOpen, href: lastReaderHref() ?? undefined },
    { id: "search", label: "Поиск", icon: Search, href: "#/search" },
    { id: "bookmarks", label: "Закладки и заметки", icon: Bookmark, href: "#/bookmarks" },
    { id: "learning", label: "Программа обучения", icon: GraduationCap, href: "#/learning" },
  ] as const;

  return (
    <div className="flex min-h-dvh flex-col">
      <header className="sticky top-0 z-30 border-b border-line bg-bg/90 backdrop-blur">
        <div className="mx-auto flex h-14 w-full max-w-[96rem] items-center gap-6 px-5 sm:px-8">
          <a href="#/" className="font-serif text-xl font-bold tracking-tight">
            AKB
          </a>
          <nav aria-label={t("Разделы")} className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto">
            {tabs.map((tab) => {
              const Icon = tab.icon;
              const current = tab.id === props.active;
              const base = "inline-flex shrink-0 items-center gap-2 rounded-md px-3 py-1.5 text-sm";
              return "href" in tab && tab.href ? (
                <a key={tab.id} href={tab.href} aria-current={current ? "page" : undefined} className={`${base} ${current ? "bg-raised text-fg" : "text-muted hover:text-fg"}`}>
                  <Icon className="size-4" aria-hidden />
                  {t(tab.label)}
                </a>
              ) : (
                <span key={tab.id} aria-disabled="true" title={t(tab.id === "reader" ? "Откройте книгу в библиотеке" : SOON)} className={`${base} cursor-not-allowed text-muted/60`}>
                  <Icon className="size-4" aria-hidden />
                  {t(tab.label)}
                </span>
              );
            })}
          </nav>
          <button type="button" className="btn btn-quiet hidden sm:inline-flex" onClick={props.onOpenPalette} aria-label={t("Быстрый поиск, Ctrl+K")}>
            <Search className="size-4" aria-hidden />
            <kbd className="font-sans text-xs">Ctrl+K</kbd>
          </button>
          <button type="button" className="btn btn-quiet" lang={other.code} aria-label={other.title} title={other.title} onClick={() => update({ ui_language: other.code })}>
            {other.label}
          </button>
          <button type="button" className="btn btn-quiet btn-icon" aria-label={t("Настройки")} onClick={props.onOpenSettings}>
            <SlidersHorizontal className="size-[1.1rem]" />
          </button>
        </div>
      </header>
      <main className="flex-1">{props.children}</main>
    </div>
  );
}
